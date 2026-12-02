#!/usr/bin/env python3
"""Подготовка eval-датасетов ТРИЗ для Этапа 12.

В отличие от перевода, где эталон — пара ``source → reference``,
для ТРИЗ эталон — условие задачи и разобранное решение с методами.
Скрипт берёт кейсы из ``data/import/cases`` (или из указанного JSON),
фильтрует слишком длинные тексты, детерминированно перемешивает
их с балансировкой по отраслям и сохраняет срезы 10/20/50/....

Примеры::

    python scripts/eval/prepare_eval_datasets.py --list
    python scripts/eval/prepare_eval_datasets.py
    python scripts/eval/prepare_eval_datasets.py --sizes 10,20,50 --seed 42
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.data.importers import read_entries  # noqa: E402
from backend.data.solution_cases import prepare_case_entry  # noqa: E402
from backend.data.triz_builtin import (  # noqa: E402
    IMPORT_DIR,
    load_case_entries,
)

DEFAULT_SIZES = [10, 20, 50, 100, 200, 500, 1000]
_WHITESPACE_RE = re.compile(r"\s+")


def parse_sizes(raw: Optional[str]) -> List[int]:
    if not raw:
        return list(DEFAULT_SIZES)
    sizes: List[int] = []
    for part in raw.split(","):
        value = part.strip()
        if not value:
            continue
        size = int(value)
        if size <= 0:
            raise ValueError("dataset sizes must be positive")
        sizes.append(size)
    if not sizes:
        raise ValueError("no dataset sizes provided")
    return sorted(set(sizes))


def _clean(value: Any, limit: int = 12000) -> str:
    if value is None:
        return ""
    return _WHITESPACE_RE.sub(" ", str(value)).strip()[:limit]


def load_cases(
    input_path: Optional[Path],
    builtin: Optional[str],
) -> List[dict]:
    if input_path is not None:
        rows = read_entries(input_path, "cases")
    else:
        rows = load_case_entries(builtin)
    return [row for row in rows if isinstance(row, dict)]


def normalize_cases(
    rows: Iterable[dict],
    max_task_len: int,
    max_reference_len: int,
) -> List[dict]:
    normalized: List[dict] = []
    seen: set[str] = set()
    for row in rows:
        prepared = prepare_case_entry(row)
        if prepared is None:
            continue
        task = prepared["problem_text"]
        reference = prepared["solution_text"]
        if max_task_len and len(task) > max_task_len:
            continue
        if max_reference_len and len(reference) > max_reference_len:
            continue
        if prepared["id"] in seen:
            continue
        seen.add(prepared["id"])
        normalized.append(
            {
                "id": prepared["id"],
                "task": task,
                "reference": reference,
                "methods": [m for m in prepared["methods"].split(",") if m],
                "domain": prepared["industry"],
                "title": prepared["title"],
                "source": prepared["source"] or "",
            }
        )
    return normalized


def round_robin(cases: Sequence[dict], seed: int) -> List[dict]:
    """Детерминированно перемешивает кейсы с балансировкой по домену."""

    groups: Dict[str, List[dict]] = defaultdict(list)
    for case in cases:
        groups[case["domain"]].append(case)

    ordered_domains = sorted(groups)
    for domain in ordered_domains:
        random.Random(f"{seed}:{domain}").shuffle(groups[domain])

    result: List[dict] = []
    index = 0
    while True:
        added = False
        for domain in ordered_domains:
            bucket = groups[domain]
            if index < len(bucket):
                result.append(bucket[index])
                added = True
        if not added:
            break
        index += 1
    return result


def build_payload(items: Sequence[dict], size: int, seed: int) -> dict:
    return {
        "format_version": 1,
        "name": f"triz_{size}",
        "tasks": [item["task"] for item in items],
        "references": [item["reference"] for item in items],
        "ids": [item["id"] for item in items],
        "methods": [item["methods"] for item in items],
        "domains": [item["domain"] for item in items],
        "metadata": {
            "size": len(items),
            "requested_size": size,
            "seed": seed,
            "source": "data/import/cases",
            "description": "TRIZ task + reference solution + recommended methods",
        },
    }


def read_source_metadata() -> dict:
    path = IMPORT_DIR / "sources.json"
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload.get("sources", {})


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def show_available(cases: Sequence[dict]) -> None:
    counts = Counter(case["domain"] for case in cases)
    print(f"Available cases: {len(cases)}")
    for domain, count in sorted(counts.items()):
        print(f"  {domain:<24} {count}")
    print(f"\nDefault sizes: {', '.join(str(size) for size in DEFAULT_SIZES)}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Prepare TRIZ evaluation datasets.")
    parser.add_argument("--list", action="store_true", help="Show available cases.")
    parser.add_argument(
        "--sizes",
        default=None,
        help="Comma-separated dataset sizes (default: 10,20,50,100,200,500,1000).",
    )
    parser.add_argument("--seed", type=int, default=42, help="Shuffle seed.")
    parser.add_argument(
        "--output-dir",
        default="eval_datasets",
        help="Output directory (default: ./eval_datasets).",
    )
    parser.add_argument(
        "--input",
        default=None,
        help="Optional JSON/CSV file with cases instead of built-in data.",
    )
    parser.add_argument(
        "--builtin",
        default=None,
        help="Comma-separated built-in case sets (default: all).",
    )
    parser.add_argument(
        "--max-task-len",
        type=int,
        default=600,
        help="Skip tasks longer than this; 0 = no limit.",
    )
    parser.add_argument(
        "--max-reference-len",
        type=int,
        default=0,
        help="Skip references longer than this; 0 = no limit.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the plan without writing files.",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    sizes = parse_sizes(args.sizes)
    input_path = Path(args.input).resolve() if args.input else None
    output_dir = Path(args.output_dir).resolve()

    rows = load_cases(input_path, args.builtin)
    cases = normalize_cases(rows, args.max_task_len, args.max_reference_len)
    if not cases:
        print("No valid cases found.", file=sys.stderr)
        return 1

    if args.list:
        show_available(cases)
        return 0

    ordered = round_robin(cases, args.seed)
    available = len(ordered)
    datasets: List[dict] = []
    skipped: List[dict] = []

    for size in sizes:
        if size > available:
            skipped.append({"size": size, "reason": f"only {available} cases"})
            continue
        payload = build_payload(ordered[:size], size, args.seed)
        filename = f"triz_{size}.json"
        if not args.dry_run:
            write_json(output_dir / filename, payload)
        datasets.append(
            {
                "size": size,
                "path": filename,
                "count": len(payload["tasks"]),
            }
        )
        print(f"{'Would write' if args.dry_run else 'Wrote'} {filename}: {size} items")

    manifest = {
        "format_version": 1,
        "seed": args.seed,
        "available_cases": available,
        "source": "data/import/cases",
        "domain_counts": dict(sorted(Counter(c["domain"] for c in cases).items())),
        "datasets": datasets,
        "skipped_sizes": skipped,
        "sources": read_source_metadata(),
    }
    if not args.dry_run:
        write_json(output_dir / "manifest.json", manifest)
        print(f"Wrote {output_dir / 'manifest.json'}")

    if not datasets:
        print("No datasets were generated.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

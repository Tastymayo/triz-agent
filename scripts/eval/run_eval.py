#!/usr/bin/env python3
"""Прогон ablation-режимов на eval-датасете ТРИЗ.

Примеры::

    python scripts/eval/run_eval.py --dataset eval_datasets/triz_10.json
    python scripts/eval/run_eval.py --dataset eval_datasets/triz_20.json \
        --modes baseline,full --output eval_results --no-cache
    python scripts/eval/run_eval.py --dataset eval_datasets/triz_10.json --limit 3

Для каждого режима сохраняется ``<output>/<dataset>/<mode>.json``:
решения, метрики token-F1 / char-ngram-F1 и покрытие методами.
LLM вызывается напрямую через пайплайн, без HTTP и без авторизации.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.evaluation import evaluate_solutions  # noqa: E402
from backend.services.pipeline import safe_perform_solution  # noqa: E402
from scripts.eval.mode_labels import MODE_ORDER, ordered_modes  # noqa: E402

logger = logging.getLogger("run_eval")


def load_dataset(path: Path, limit: int | None = None) -> Dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    tasks = payload.get("tasks") or []
    references = payload.get("references") or [""] * len(tasks)
    methods = payload.get("methods") or [[] for _ in tasks]
    ids = payload.get("ids") or [""] * len(tasks)
    if not (len(tasks) == len(references) == len(methods) == len(ids)):
        raise ValueError(
            "dataset arrays have different lengths: "
            f"{len(tasks)}/{len(references)}/{len(methods)}/{len(ids)}"
        )
    if limit:
        tasks = tasks[:limit]
        references = references[:limit]
        methods = methods[:limit]
        ids = ids[:limit]
    return {
        "name": payload.get("name") or path.stem,
        "tasks": tasks,
        "references": references,
        "methods": methods,
        "ids": ids,
    }


def _domain(entry_id: str) -> str:
    return (entry_id or "").split("|", 1)[0] or "unknown"


async def run_mode(
    dataset: Dict[str, Any],
    mode: str,
    engine: str,
    domain: str,
) -> Dict[str, Any]:
    results: List[Dict[str, Any]] = []
    hypotheses: List[str] = []
    methods: List[List[str]] = []
    model_used = None

    total = len(dataset["tasks"])
    for index, task in enumerate(dataset["tasks"], start=1):
        logger.info("[%s] %d/%d", mode, index, total)
        ok, result = await safe_perform_solution(
            task,
            desired_result="",
            engine=engine,
            eval_mode=mode,
            domain=domain,
            project_name=f"eval:{dataset['name']}",
            strict_engine=True,
        )
        solution = result.get("solution") or ""
        recommended = result.get("recommended_methods") or []
        model_used = model_used or result.get("model_used")
        hypotheses.append(solution)
        methods.append(list(recommended))
        results.append(
            {
                "id": dataset["ids"][index - 1],
                "domain": _domain(dataset["ids"][index - 1]),
                "task": task,
                "reference": dataset["references"][index - 1],
                "solution": solution,
                "ok": ok,
                "methods": list(recommended),
                "critic_score": result.get("critic_score"),
                "error": (
                    None if ok else (result.get("critic_reasoning") or "unknown error")
                ),
            }
        )

    metrics = evaluate_solutions(
        hypotheses,
        references=dataset["references"],
        methods=methods,
    )
    metrics["failure_rate"] = round(
        sum(1 for item in results if not item["ok"]) / max(total, 1), 4
    )
    return {
        "dataset": dataset["name"],
        "mode": mode,
        "engine": engine,
        "model_used": model_used,
        "metrics": metrics,
        "results": results,
    }


async def run(args: argparse.Namespace) -> None:
    dataset = load_dataset(Path(args.dataset), limit=args.limit)
    modes = ordered_modes(
        [part.strip() for part in args.modes.split(",") if part.strip()]
    )
    output_dir = Path(args.output) / dataset["name"]
    output_dir.mkdir(parents=True, exist_ok=True)

    logger.info(
        "dataset=%s tasks=%d modes=%s", dataset["name"], len(dataset["tasks"]), modes
    )
    for mode in modes:
        payload = await run_mode(
            dataset,
            mode,
            engine=args.engine,
            domain="evaluation" if args.no_cache else args.domain,
        )
        destination = output_dir / f"{mode}.json"
        destination.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.info(
            "%s -> %s | token_f1=%s char_ngram_f1=%s coverage=%s",
            mode,
            destination,
            payload["metrics"].get("token_f1"),
            payload["metrics"].get("char_ngram_f1"),
            payload["metrics"].get("method_coverage"),
        )


def parse_args(argv: List[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, help="Path to eval_dataset JSON")
    parser.add_argument(
        "--modes",
        default=",".join(MODE_ORDER),
        help="Comma-separated modes (default: all)",
    )
    parser.add_argument(
        "--engine", default="auto", choices=["auto", "ollama", "huggingface"]
    )
    parser.add_argument("--domain", default="general")
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Disable solution cache (uses a non-cacheable domain)",
    )
    parser.add_argument("--limit", type=int, default=None, help="Only first N tasks")
    parser.add_argument("--output", default="eval_results", help="Output directory")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser.parse_args(argv)


def main(argv: List[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        logger.warning("Interrupted")
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Парный bootstrap для сравнения ablation-режимов.

Примеры::

    python scripts/eval/paired_bootstrap.py --results eval_results/triz_10
    python scripts/eval/paired_bootstrap.py --results eval_results/triz_10 \
        --all-pairs --iterations 5000 --seed 42

Сравниваются попарно метрики ``token_f1`` и ``char_ngram_f1``,
посчитанные по каждому примеру. Результат — ``paired_bootstrap.json``
в каталоге результатов.
"""

from __future__ import annotations

import argparse
import itertools
import json
import random
import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.services.evaluation import char_ngram_f1, token_f1  # noqa: E402
from scripts.eval.mode_labels import MODE_ORDER  # noqa: E402

METRICS = ("token_f1", "char_ngram_f1")
DEFAULT_MIN_DIFF = {"token_f1": 0.02, "char_ngram_f1": 0.02}


def load_mode(path: Path) -> Tuple[List[str], Dict[str, float]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    hypotheses = [item.get("solution") or "" for item in payload["results"]]
    references = [item.get("reference") or "" for item in payload["results"]]
    return payload["mode"], {
        "token_f1": [token_f1(h, r) for h, r in zip(hypotheses, references)],
        "char_ngram_f1": [char_ngram_f1(h, r) for h, r in zip(hypotheses, references)],
    }


def bootstrap_ci(
    deltas: Sequence[float], iterations: int, seed: int
) -> Tuple[float, float, float]:
    rng = random.Random(seed)
    n = len(deltas)
    means: List[float] = []
    for _ in range(iterations):
        sample = [deltas[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    low = means[int(0.025 * (iterations - 1))]
    high = means[int(0.975 * (iterations - 1))]
    observed = sum(deltas) / n
    # Двусторонний bootstrap-p: доля выборок по другую сторону от нуля.
    if observed >= 0:
        extreme = sum(1 for value in means if value <= 0) / iterations
    else:
        extreme = sum(1 for value in means if value >= 0) / iterations
    return low, high, min(1.0, 2 * extreme)


def compare(
    mode_a: str,
    values_a: Sequence[float],
    mode_b: str,
    values_b: Sequence[float],
    metric: str,
    iterations: int,
    seed: int,
    min_diff: float,
) -> Dict[str, Any]:
    deltas = [b - a for a, b in zip(values_a, values_b)]
    low, high, p_value = bootstrap_ci(deltas, iterations, seed)
    mean_diff = sum(deltas) / len(deltas)
    wins = sum(1 for delta in deltas if delta > 1e-12)
    losses = sum(1 for delta in deltas if delta < -1e-12)
    significant = p_value < 0.05 and abs(mean_diff) >= min_diff
    return {
        "metric": metric,
        "a": mode_a,
        "b": mode_b,
        "n": len(deltas),
        "mean_diff": round(mean_diff, 6),
        "ci_low": round(low, 6),
        "ci_high": round(high, 6),
        "p_value": round(p_value, 6),
        "wins": wins,
        "losses": losses,
        "ties": len(deltas) - wins - losses,
        "min_diff": min_diff,
        "significant": significant,
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", required=True, help="Directory with <mode>.json")
    parser.add_argument("--baseline", default="baseline")
    parser.add_argument("--all-pairs", action="store_true")
    parser.add_argument("--iterations", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--min-diff", type=float, default=None)
    args = parser.parse_args(argv)

    results_dir = Path(args.results)
    available: Dict[str, Path] = {}
    for mode in MODE_ORDER:
        path = results_dir / f"{mode}.json"
        if path.exists():
            available[mode] = path
    if len(available) < 2:
        parser.error(f"need at least two <mode>.json files in {results_dir}")

    data = {mode: load_mode(path) for mode, path in available.items()}
    names = list(data)
    if args.all_pairs:
        pairs = list(itertools.combinations(names, 2))
    else:
        if args.baseline not in data:
            parser.error(f"baseline '{args.baseline}' not found in {results_dir}")
        pairs = [(args.baseline, mode) for mode in names if mode != args.baseline]

    comparisons: List[Dict[str, Any]] = []
    for mode_a, mode_b in pairs:
        for metric in METRICS:
            comparisons.append(
                compare(
                    mode_a,
                    data[mode_a][1][metric],
                    mode_b,
                    data[mode_b][1][metric],
                    metric,
                    iterations=args.iterations,
                    seed=args.seed,
                    min_diff=(
                        args.min_diff
                        if args.min_diff is not None
                        else DEFAULT_MIN_DIFF[metric]
                    ),
                )
            )

    payload = {
        "results_dir": str(results_dir),
        "iterations": args.iterations,
        "seed": args.seed,
        "pairs": comparisons,
    }
    destination = results_dir / "paired_bootstrap.json"
    destination.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"\nSaved: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

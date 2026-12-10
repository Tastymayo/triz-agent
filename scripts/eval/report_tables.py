#!/usr/bin/env python3
"""Публикационные таблицы по результатам ablation-прогона ТРИЗ.

Читает ``<results>/<mode>.json`` и, если есть, ``paired_bootstrap.json``.
Пишет ``summary.md``, ``summary.tex``, ``by_domain.md`` и
``significance.md`` в тот же каталог.

Пример::

    python scripts/eval/report_tables.py --results eval_results/triz_10
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

try:  # запуск как скрипта: sys.path[0] = scripts/eval
    from mode_labels import MODE_LABELS, MODE_ORDER
except ImportError:  # импорт как scripts.eval.report_tables
    from scripts.eval.mode_labels import MODE_LABELS, MODE_ORDER

METRIC_COLUMNS = [
    ("token_f1", "Token-F1"),
    ("char_ngram_f1", "Char-ngram-F1"),
    ("method_coverage", "Method coverage"),
    ("failure_rate", "Failure rate"),
]


def load_modes(results_dir: Path) -> Dict[str, Dict[str, Any]]:
    modes: Dict[str, Dict[str, Any]] = {}
    for mode in MODE_ORDER:
        path = results_dir / f"{mode}.json"
        if path.exists():
            modes[mode] = json.loads(path.read_text(encoding="utf-8"))
    return modes


def _fmt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def summary_markdown(modes: Dict[str, Dict[str, Any]], dataset: str) -> str:
    header = ["Режим", *[label for _, label in METRIC_COLUMNS]]
    lines = [f"# Результаты: {dataset}", "", "| " + " | ".join(header) + " |"]
    lines.append("|" + "|".join(["---"] * len(header)) + "|")
    for mode, payload in modes.items():
        metrics = payload.get("metrics") or {}
        row = [MODE_LABELS.get(mode, mode)]
        row.extend(_fmt(metrics.get(key)) for key, _ in METRIC_COLUMNS)
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    return "\n".join(lines)


def summary_latex(modes: Dict[str, Dict[str, Any]]) -> str:
    columns = "l" + "r" * len(METRIC_COLUMNS)
    lines = [
        "\\begin{tabular}{" + columns + "}",
        "\\hline",
        "Режим & " + " & ".join(label for _, label in METRIC_COLUMNS) + " \\\\",
        "\\hline",
    ]
    for mode, payload in modes.items():
        metrics = payload.get("metrics") or {}
        cells = [_fmt(metrics.get(key)) for key, _ in METRIC_COLUMNS]
        lines.append(
            MODE_LABELS.get(mode, mode).replace("_", "\\_")
            + " & "
            + " & ".join(cells)
            + " \\\\"
        )
    lines.extend(["\\hline", "\\end{tabular}", ""])
    return "\n".join(lines)


def by_domain(modes: Dict[str, Dict[str, Any]]) -> str:
    domains: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
    for mode, payload in modes.items():
        for item in payload.get("results") or []:
            domains[item.get("domain") or "unknown"][mode].append(
                float(item.get("critic_score") or 0.0)
            )

    header = ["Домен", *[MODE_LABELS.get(mode, mode) for mode in modes]]
    lines = [
        "# Средняя оценка критика по доменам",
        "",
        "| " + " | ".join(header) + " |",
    ]
    lines.append("|" + "|".join(["---"] * len(header)) + "|")
    for domain in sorted(domains):
        row = [domain]
        for mode in modes:
            scores = domains[domain].get(mode) or []
            row.append(f"{sum(scores) / len(scores):.2f}" if scores else "—")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    return "\n".join(lines)


def significance(marker: str) -> str:
    path = Path(marker)
    if not path.exists():
        return "# Значимость\n\n`paired_bootstrap.json` не найден.\n"
    payload = json.loads(path.read_text(encoding="utf-8"))
    lines = [
        "# Парный bootstrap",
        "",
        f"Итераций: {payload.get('iterations')}, seed: {payload.get('seed')}",
        "",
        "| Метрика | A | B | Δ | 95% CI | p | Значимо |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in payload.get("pairs") or []:
        lines.append(
            "| {metric} | {a} | {b} | {mean_diff:+.4f} | "
            "[{ci_low:+.4f}; {ci_high:+.4f}] | {p_value:.4f} | {significant} |".format(
                **row
            )
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", required=True)
    args = parser.parse_args()

    results_dir = Path(args.results)
    modes = load_modes(results_dir)
    if not modes:
        raise SystemExit(f"no <mode>.json found in {results_dir}")
    dataset = next(iter(modes.values())).get("dataset") or results_dir.name

    (results_dir / "summary.md").write_text(
        summary_markdown(modes, dataset), encoding="utf-8"
    )
    (results_dir / "summary.tex").write_text(summary_latex(modes), encoding="utf-8")
    (results_dir / "by_domain.md").write_text(by_domain(modes), encoding="utf-8")
    (results_dir / "significance.md").write_text(
        significance(str(results_dir / "paired_bootstrap.json")), encoding="utf-8"
    )
    print(f"Saved tables to {results_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# tests/unit/test_eval_scripts.py
"""Eval-скрипты: режимы, загрузка датасета, bootstrap и таблицы."""

import json

import pytest

from scripts.eval import paired_bootstrap, report_tables
from scripts.eval.mode_labels import MODE_ORDER, ordered_modes
from scripts.eval.run_eval import load_dataset


def test_ordered_modes_canonical():
    assert ordered_modes(["full", "baseline"]) == ["baseline", "full"]
    assert ordered_modes(None) == MODE_ORDER


def test_ordered_modes_rejects_unknown():
    with pytest.raises(ValueError):
        ordered_modes(["turbo"])


def test_load_dataset(tmp_path):
    path = tmp_path / "ds.json"
    path.write_text(
        json.dumps(
            {
                "name": "tiny",
                "tasks": ["a", "b"],
                "references": ["ra", "rb"],
                "methods": [["ifr"], []],
                "ids": ["energy|1", "force|2"],
            }
        ),
        encoding="utf-8",
    )
    data = load_dataset(path, limit=1)
    assert data["name"] == "tiny"
    assert data["tasks"] == ["a"]
    assert data["ids"] == ["energy|1"]


def test_load_dataset_rejects_mismatch(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(
        json.dumps(
            {
                "tasks": ["a"],
                "references": ["r1", "r2"],
                "methods": [[]],
                "ids": ["energy|1"],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_dataset(path)


def test_bootstrap_ci_is_deterministic_and_positive():
    deltas = [0.2, 0.3, 0.25, 0.15, 0.1]
    first = paired_bootstrap.bootstrap_ci(deltas, iterations=200, seed=7)
    second = paired_bootstrap.bootstrap_ci(deltas, iterations=200, seed=7)
    assert first == second
    low, high, p_value = first
    assert 0.1 <= low <= high <= 0.3
    assert 0.0 <= p_value <= 1.0


def test_compare_counts_wins_and_losses():
    result = paired_bootstrap.compare(
        "baseline",
        [0.1, 0.2, 0.3],
        "full",
        [0.2, 0.3, 0.3],
        "token_f1",
        iterations=100,
        seed=1,
        min_diff=0.05,
    )
    assert result["wins"] == 2
    assert result["losses"] == 0
    assert result["ties"] == 1


def test_compare_is_significant_on_consistent_delta():
    result = paired_bootstrap.compare(
        "baseline",
        [0.1] * 50,
        "full",
        [0.2] * 50,
        "token_f1",
        iterations=200,
        seed=1,
        min_diff=0.05,
    )
    assert result["wins"] == 50
    assert result["mean_diff"] == pytest.approx(0.1)
    assert result["p_value"] == 0.0
    assert result["significant"] is True


def test_report_tables_generates_files(tmp_path):
    for mode in ("baseline", "full"):
        (tmp_path / f"{mode}.json").write_text(
            json.dumps(
                {
                    "dataset": "tiny",
                    "mode": mode,
                    "metrics": {
                        "token_f1": 0.5,
                        "char_ngram_f1": 0.6,
                        "method_coverage": 1.0,
                        "failure_rate": 0.0,
                    },
                    "results": [
                        {
                            "domain": "energy",
                            "critic_score": 7.5 if mode == "full" else 6.5,
                            "solution": "x",
                            "reference": "x",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
    modes = report_tables.load_modes(tmp_path)
    markdown = report_tables.summary_markdown(modes, "tiny")
    assert "Token-F1" in markdown
    assert "Full" in markdown
    assert "\\begin{tabular}" in report_tables.summary_latex(modes)
    assert "energy" in report_tables.by_domain(modes)
    assert "не найден" in report_tables.significance(str(tmp_path / "missing.json"))

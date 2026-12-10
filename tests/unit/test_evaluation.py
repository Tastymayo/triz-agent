# tests/unit/test_evaluation.py
"""Метрики ТРИЗ-решений."""

import pytest

from backend.services.evaluation import (
    char_ngram_f1,
    evaluate_solutions,
    token_f1,
    tokenize,
)


def test_tokenize_supports_cyrillic():
    assert tokenize("ИКР: идеальный  конечный результат!") == [
        "икр",
        "идеальный",
        "конечный",
        "результат",
    ]


def test_token_f1_identical_and_disjoint():
    assert token_f1("насос и рама", "насос и рама") == pytest.approx(1.0)
    assert token_f1("насос", "рама") == 0.0


def test_token_f1_partial_overlap():
    score = token_f1("насос и рама", "насос и фундамент")
    assert 0.0 < score < 1.0


def test_char_ngram_f1_identical():
    assert char_ngram_f1("динамический гаситель", "динамический гаситель") == 1.0


def test_evaluate_without_references():
    result = evaluate_solutions(
        ["решение один", "решение два", "   "],
        methods=[["ifr", "ariz"], ["ifr"], []],
    )
    assert result["total"] == 3
    assert result["non_empty"] == 2
    assert result["method_coverage"] == pytest.approx(2 / 3, abs=1e-4)
    assert result["avg_methods_per_solution"] == 1.0
    assert result["unique_methods"] == ["ariz", "ifr"]
    assert "token_f1" not in result


def test_evaluate_with_references():
    result = evaluate_solutions(
        ["насос и рама", "другое"],
        references=["насос и рама", "совсем другое"],
    )
    assert result["token_f1"] == pytest.approx(0.8333, abs=1e-3)
    assert result["char_ngram_f1"] > 0


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        evaluate_solutions(["a"], references=["b", "c"])
    with pytest.raises(ValueError):
        evaluate_solutions(["a"], methods=[["ifr"], ["ariz"]])

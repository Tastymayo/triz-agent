# backend/services/evaluation.py
"""Лёгкие метрики качества ТРИЗ-решений.

В эталонной методичке ``Evaluator`` считает BLEU/chrF++/BERTScore для
перевода. В ТРИЗ-домене эталон — не дословный перевод, а разобранное
решение, поэтому метрики другие:

- покрытие методами: доля решений, где указан хотя бы один метод ТРИЗ;
- средняя длина решения и среднее число методов;
- если передан эталон (``references``) — token-F1 и char-ngram-F1,
  устойчивые к перефразированию и не требующие внешних моделей.

Модуль чистый и синхронный: его использует Celery-задача
``run_evaluation_async`` и (на этапе 12) скрипты отчётов.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence

_WHITESPACE_RE = re.compile(r"\s+")
_TOKEN_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁё]+")


def _normalize(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", (text or "").strip().lower())


def tokenize(text: str) -> List[str]:
    """Слова в нижнем регистре; кириллица и латиница поддерживаются."""

    return _TOKEN_RE.findall(_normalize(text))


def _counter_f1(hypothesis: Sequence[Any], reference: Sequence[Any]) -> float:
    if not hypothesis or not reference:
        return 0.0
    overlap = sum((Counter(hypothesis) & Counter(reference)).values())
    if overlap == 0:
        return 0.0
    precision = overlap / len(hypothesis)
    recall = overlap / len(reference)
    return 2 * precision * recall / (precision + recall)


def token_f1(hypothesis: str, reference: str) -> float:
    """F1 по мешку слов."""

    return _counter_f1(tokenize(hypothesis), tokenize(reference))


def _char_ngrams(text: str, size: int) -> List[str]:
    normalized = _normalize(text).replace(" ", "")
    if len(normalized) < size:
        return [normalized] if normalized else []
    return [normalized[i : i + size] for i in range(len(normalized) - size + 1)]


def char_ngram_f1(hypothesis: str, reference: str, size: int = 3) -> float:
    """F1 по символьным n-граммам — мягкая замена chrF для русского."""

    return _counter_f1(
        _char_ngrams(hypothesis, size),
        _char_ngrams(reference, size),
    )


def _mean(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def evaluate_solutions(
    hypotheses: Sequence[str],
    references: Optional[Sequence[str]] = None,
    methods: Optional[Sequence[Optional[Sequence[str]]]] = None,
) -> Dict[str, Any]:
    """Считает сводные метрики по списку решений.

    Raises:
        ValueError: длины ``hypotheses``/``references``/``methods``
            не совпадают.
    """

    hypotheses = list(hypotheses)
    if references is not None:
        references = list(references)
        if len(references) != len(hypotheses):
            raise ValueError(
                "hypotheses and references must have the same length: "
                f"{len(hypotheses)} != {len(references)}"
            )
    if methods is not None:
        methods = list(methods)
        if len(methods) != len(hypotheses):
            raise ValueError(
                "hypotheses and methods must have the same length: "
                f"{len(hypotheses)} != {len(methods)}"
            )
        normalized_methods: List[List[str]] = [
            [str(item).strip() for item in (row or []) if str(item).strip()]
            for row in methods
        ]
    else:
        normalized_methods = [[] for _ in hypotheses]

    non_empty = [text for text in hypotheses if (text or "").strip()]
    method_counts = [len(row) for row in normalized_methods]
    covered = sum(1 for count in method_counts if count > 0)
    unique_methods = sorted({method for row in normalized_methods for method in row})

    result: Dict[str, Any] = {
        "total": len(hypotheses),
        "non_empty": len(non_empty),
        "avg_solution_length": round(_mean([len(text) for text in hypotheses]), 2),
        "method_coverage": round(covered / len(hypotheses), 4) if hypotheses else 0.0,
        "avg_methods_per_solution": round(_mean(method_counts), 2),
        "unique_methods": unique_methods,
    }

    if references is not None:
        result["token_f1"] = round(
            _mean(
                [
                    token_f1(hypothesis, reference)
                    for hypothesis, reference in zip(hypotheses, references)
                ]
            ),
            4,
        )
        result["char_ngram_f1"] = round(
            _mean(
                [
                    char_ngram_f1(hypothesis, reference)
                    for hypothesis, reference in zip(hypotheses, references)
                ]
            ),
            4,
        )

    return result

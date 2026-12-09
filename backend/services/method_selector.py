# backend/services/method_selector.py
"""Подбор методов ТРИЗ под условие задачи.

В эталонной методичке шаг «glossary» добавлял в промпт глоссарий
перевода. В ТРИЗ-домене глоссарий — это каталог методов и понятий,
поэтому режимы ``methods``/``rag``/``full`` добавляют в промпт не
словарь терминов, а список применимых методов.

Источники подсказок, по убыванию надёжности:

1. ``forced`` — методы, явно переданные клиентом (``/solve/multi``);
2. методы из найденных RAG-кейсов — они уже сработали на похожих
   задачах;
3. ключевые слова в условии задачи и желаемом результате.
"""

from __future__ import annotations

import re
from typing import Iterable, List, Sequence

from backend.core.constants import TRIZ_METHODS

DEFAULT_METHODS: tuple[str, ...] = ("ifr", "principles_40")
MAX_RECOMMENDED_METHODS = 4

# Пары «регулярное выражение → методы». Порядок важен: первые совпадения
# попадают в промпт раньше.
_KEYWORD_METHODS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        r"противоречи|конфликт|улучш\w*\s+.*ухудш",
        ("contradiction_matrix", "principles_40"),
    ),
    (r"идеальн|икр", ("ifr",)),
    (r"ресурс|отход|бесплатн|побочн", ("resource_analysis",)),
    (r"функци|назначен|полезн\w*\s+действ", ("functional_analysis",)),
    (r"причин|следств|почему", ("cause_effect",)),
    (r"морфолог|комбинац|вариант", ("morphological",)),
    (r"аналог|подоби|перенес", ("focal_objects",)),
    (r"систем|подсистем|надсистем", ("system_operator",)),
    (r"врем|стоимост|размер|габарит", ("size_time_cost",)),
    (r"фантаз|сказк|невероятн", ("fantogram",)),
    (r"человечк|мчм|маленьк", ("little_men",)),
    (r"вепол|поле|взаимодейств", ("su_field",)),
    (r"стандарт", ("standards",)),
    (r"ариз|алгоритм", ("ariz",)),
)

_COMPILED = tuple(
    (re.compile(pattern, re.IGNORECASE), methods)
    for pattern, methods in _KEYWORD_METHODS
)


def _dedupe(values: Iterable[str]) -> List[str]:
    seen: set[str] = set()
    result: List[str] = []
    for value in values:
        if value and value in TRIZ_METHODS and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def methods_from_cases(cases: Sequence[object]) -> List[str]:
    """Собирает методы из RAG-кейсов, сохраняя порядок по частоте."""

    counts: dict[str, int] = {}
    first_seen: dict[str, int] = {}
    position = 0

    for case in cases or ():
        raw = getattr(case, "methods", "") or ""
        if isinstance(raw, (list, tuple)):
            names = [str(item) for item in raw]
        else:
            names = str(raw).split(",")
        for name in names:
            name = name.strip()
            if not name:
                continue
            counts[name] = counts.get(name, 0) + 1
            first_seen.setdefault(name, position)
            position += 1

    ordered = sorted(
        counts,
        key=lambda name: (-counts[name], first_seen[name]),
    )
    return _dedupe(ordered)


def methods_from_keywords(text: str) -> List[str]:
    """Ищет методы по ключевым словам условия задачи."""

    if not text:
        return []

    found: List[str] = []
    for pattern, methods in _COMPILED:
        if pattern.search(text):
            found.extend(methods)
    return _dedupe(found)


def recommend_methods(
    task_text: str,
    desired_result: str = "",
    cases: Sequence[object] = (),
    forced: Sequence[str] | None = None,
    limit: int = MAX_RECOMMENDED_METHODS,
) -> List[str]:
    """Возвращает до ``limit`` методов ТРИЗ для промпта.

    ``forced`` полностью заменяет автоподбор: так ``/solve/multi``
    прогоняет одну задачу разными методами.
    """

    if forced:
        return _dedupe(forced)[:limit]

    text = f"{task_text} {desired_result}".strip()
    candidates = methods_from_cases(cases) + methods_from_keywords(text)
    selected = _dedupe(candidates)[:limit]

    if not selected:
        selected = list(DEFAULT_METHODS)
    return selected

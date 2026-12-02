# backend/data/importers.py
"""Чтение CSV/JSON-файлов для скриптов импорта.

Форматы намеренно простые и допускают русские заголовки:

Глоссарий (CSV)::

    term,definition,category,source
    Дробление,Разделить объект на части,principle,...

Кейсы (CSV)::

    title,problem_text,solution_text,methods,industry,source

JSON может быть списком или объектом с ключом ``entries`` / ``items``.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping

GLOSSARY_ALIASES: Dict[str, str] = {
    "term": "term",
    "термин": "term",
    "name": "term",
    "название": "term",
    "definition": "definition",
    "определение": "definition",
    "description": "definition",
    "описание": "definition",
    "category": "category",
    "категория": "category",
    "source": "source",
    "источник": "source",
}

CASE_ALIASES: Dict[str, str] = {
    "title": "title",
    "название": "title",
    "name": "title",
    "problem_text": "problem_text",
    "problem": "problem_text",
    "задача": "problem_text",
    "условие": "problem_text",
    "solution_text": "solution_text",
    "solution": "solution_text",
    "решение": "solution_text",
    "methods": "methods",
    "method": "methods",
    "методы": "methods",
    "industry": "industry",
    "domain": "industry",
    "отрасль": "industry",
    "домен": "industry",
    "source": "source",
    "источник": "source",
}

_ALIASES = {"glossary": GLOSSARY_ALIASES, "cases": CASE_ALIASES}


def _normalize_header(value: str) -> str:
    return value.replace("\ufeff", "").strip().lower().replace(" ", "_")


def normalize_row(row: Mapping[str, Any], kind: str) -> Dict[str, Any]:
    aliases = _ALIASES[kind]
    normalized: Dict[str, Any] = {}
    for key, value in row.items():
        canonical = aliases.get(_normalize_header(str(key)))
        if canonical and canonical not in normalized:
            normalized[canonical] = value
    return normalized


def read_csv(path: Path, kind: str) -> List[Dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"{path}: CSV has no header")
        rows = [normalize_row(row, kind) for row in reader]
    return rows


def read_json(path: Path, kind: str) -> List[Dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(payload, dict):
        for key in ("entries", "items", "data", "glossary", "cases"):
            if isinstance(payload.get(key), list):
                payload = payload[key]
                break
        else:
            raise ValueError(
                f"{path}: expected a JSON list or an object with 'entries'/'items'"
            )
    if not isinstance(payload, list):
        raise ValueError(f"{path}: expected a JSON list")
    return [normalize_row(row, kind) for row in payload if isinstance(row, dict)]


def read_entries(path: Path, kind: str) -> List[Dict[str, Any]]:
    """Читает CSV или JSON по расширению файла."""

    if kind not in _ALIASES:
        raise ValueError(f"unknown import kind: {kind}")
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return read_csv(path, kind)
    if suffix == ".json":
        return read_json(path, kind)
    raise ValueError(
        f"{path}: unsupported extension {suffix!r}; expected .csv or .json"
    )


def read_many(paths: Iterable[Path], kind: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for path in paths:
        rows.extend(read_entries(path, kind))
    return rows

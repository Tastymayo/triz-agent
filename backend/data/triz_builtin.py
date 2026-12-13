# backend/data/triz_builtin.py
"""Загрузка встроенных наборов знаний ТРИЗ из ``data/import``.

Наборы собираются скриптом ``scripts/import/build_triz_sources.py``
из открытых источников, зафиксированных по commit SHA. Импорт в БД
идёт из этих JSON-файлов, поэтому во время импорта сеть не нужна.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Union

from backend.data.ids import make_case_id, make_term_id

IMPORT_DIR = Path(__file__).resolve().parents[2] / "data" / "import"

GLOSSARY_SETS: Dict[str, str] = {
    "core": "glossary/core_terms.json",
    "principles_40": "glossary/principles_40.json",
    "parameters_39": "glossary/parameters_39.json",
    "standards_67": "glossary/standards_67.json",
    "effects": "glossary/effects.json",
    "physics_mechanics_ru": "glossary/physics_mechanics_ru.json",
    "physics_thermal_optics_ru": "glossary/physics_thermal_optics_ru.json",
    "physics_electro_materials_ru": "glossary/physics_electro_materials_ru.json",
    "physics_laws_ru": "glossary/physics_laws_ru.json",
    "triz_methods_extra": "glossary/triz_methods_extra.json",
}

CASE_SETS: Dict[str, str] = {
    "contradiction_matrix": "cases/contradiction_matrix.json",
    "standards_67": "cases/standards_67.json",
    "effects_reviewed": "cases/effects_reviewed.json",
    "physics_ru": "cases/physics_ru.json",
}

DatasetName = Union[str, Sequence[str]]


def _normalize_names(
    names: Optional[DatasetName], available: Dict[str, str]
) -> List[str]:
    if names is None:
        return list(available)
    if isinstance(names, str):
        requested = [part.strip() for part in names.split(",") if part.strip()]
    else:
        requested = [str(part).strip() for part in names if str(part).strip()]
    unknown = [name for name in requested if name not in available]
    if unknown:
        raise KeyError(
            f"unknown dataset(s): {', '.join(unknown)}; "
            f"available: {', '.join(available)}"
        )
    return requested


def _read_rows(path: Path) -> List[dict]:
    if not path.exists():
        raise FileNotFoundError(
            f"builtin dataset is missing: {path}. "
            "Run `python scripts/import/build_triz_sources.py` first."
        )
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        payload = payload.get("entries") or payload.get("items") or []
    if not isinstance(payload, list):
        raise ValueError(f"expected a JSON list in {path}")
    return [row for row in payload if isinstance(row, dict)]


def load_glossary_entries(names: Optional[DatasetName] = None) -> List[dict]:
    """Возвращает записи глоссария с уже вычисленными id."""

    entries: List[dict] = []
    for name in _normalize_names(names, GLOSSARY_SETS):
        for row in _read_rows(IMPORT_DIR / GLOSSARY_SETS[name]):
            category = str(row.get("category") or "general")
            term = str(row.get("term") or "")
            if not term:
                continue
            enriched = dict(row)
            enriched.setdefault("category", category)
            enriched.setdefault("id", make_term_id(category, term))
            entries.append(enriched)
    return entries


def load_case_entries(names: Optional[DatasetName] = None) -> List[dict]:
    """Возвращает кейсы с уже вычисленными id."""

    entries: List[dict] = []
    for name in _normalize_names(names, CASE_SETS):
        for row in _read_rows(IMPORT_DIR / CASE_SETS[name]):
            industry = str(row.get("industry") or "general")
            title = str(row.get("title") or "")
            if not title:
                continue
            enriched = dict(row)
            enriched.setdefault("industry", industry)
            enriched.setdefault("id", make_case_id(industry, title))
            entries.append(enriched)
    return entries


def list_builtin() -> List[dict]:
    """Краткая сводка по наборам: имя, вид, файл и число записей."""

    summary: List[dict] = []
    for kind, mapping in (("glossary", GLOSSARY_SETS), ("cases", CASE_SETS)):
        for name, relative in mapping.items():
            path = IMPORT_DIR / relative
            try:
                count = len(_read_rows(path))
            except (FileNotFoundError, ValueError):
                count = 0
            summary.append(
                {
                    "name": name,
                    "kind": kind,
                    "path": str(path.relative_to(IMPORT_DIR)),
                    "count": count,
                }
            )
    return summary

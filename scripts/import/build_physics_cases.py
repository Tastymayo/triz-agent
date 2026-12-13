#!/usr/bin/env python3
"""Собирает кейсы «задача → эффект/закон» из русской физической базы.

Исходные записи лежат в ``data/import/glossary/physics_*_ru.json``. Кроме
полей глоссария они содержат редакционные поля ``engineering_problem`` и
``industry``: из них строится условие кейса. Скрипт не ходит в сеть и
перезаписывает ``data/import/cases/physics_ru.json`` детерминированно.

Запуск:

    python scripts/import/build_physics_cases.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
GLOSSARY_DIR = ROOT / "data" / "import" / "glossary"
CASES_DIR = ROOT / "data" / "import" / "cases"

EFFECT_SETS = (
    "physics_mechanics_ru.json",
    "physics_thermal_optics_ru.json",
    "physics_electro_materials_ru.json",
)
LAW_SETS = ("physics_laws_ru.json",)


def _read(path: Path) -> List[Dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError(f"expected a JSON list in {path}")
    return [row for row in payload if isinstance(row, dict)]


def _case(entry: Dict[str, Any], prefix: str, methods: str) -> Dict[str, Any]:
    term = str(entry["term"]).strip()
    problem = str(entry.get("engineering_problem") or "").strip()
    definition = str(entry.get("definition") or "").strip()
    if len(problem) < 10 or len(definition) < 5:
        raise ValueError(f"incomplete entry: {term!r}")
    return {
        "title": f"{prefix}: {term}",
        "problem_text": problem,
        "solution_text": definition,
        "methods": methods,
        "industry": str(entry.get("industry") or "physics"),
        "source": entry.get("source"),
    }


def build() -> List[Dict[str, Any]]:
    cases: List[Dict[str, Any]] = []
    for name in EFFECT_SETS:
        for entry in _read(GLOSSARY_DIR / name):
            cases.append(_case(entry, "Эффект", "effects"))
    for name in LAW_SETS:
        for entry in _read(GLOSSARY_DIR / name):
            cases.append(_case(entry, "Закон", "effects,physics_laws"))
    return cases


def main() -> int:
    cases = build()
    CASES_DIR.mkdir(parents=True, exist_ok=True)
    out = CASES_DIR / "physics_ru.json"
    out.write_text(
        json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Готово: {out.name} — {len(cases)} кейсов")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

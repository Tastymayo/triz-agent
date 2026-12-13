#!/usr/bin/env python3
"""Собирает нормализованную базу знаний ТРИЗ для импорта в БД.

Скрипт скачивает открытые источники, фиксированные по commit SHA,
объединяет их с русскими названиями и определениями из
``data/import/i18n/`` и записывает компактные JSON-файлы в
``data/import/glossary/`` и ``data/import/cases/``.

Запуск (нужен интернет, достаточно один раз):

    python scripts/import/build_triz_sources.py

Повторный запуск пересоздаёт файлы детерминированно: без временных
меток и случайных значений, поэтому diff остаётся стабильным.
"""

from __future__ import annotations

import io
import json
import re
import sys
import tarfile
from pathlib import Path
from typing import Any, Dict, List

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "import"
I18N_DIR = DATA_DIR / "i18n"
GLOSSARY_DIR = DATA_DIR / "glossary"
CASES_DIR = DATA_DIR / "cases"

# ---------------------------------------------------------------------------
# Pinned upstream sources
# ---------------------------------------------------------------------------
TRIZ_REPO = "Antropocosmist/triz-engineering-solver"
TRIZ_SHA = "251084f171508e774507c36140af55096213ad30"
TRIZ_RAW = f"https://raw.githubusercontent.com/{TRIZ_REPO}/{TRIZ_SHA}/resources"

EFFECTS_REPO = "truinorva/open-effects-catalog"
EFFECTS_SHA = "b242bbee6bac1c91abaea06e8525eda3ff7abd3c"
EFFECTS_TARBALL = f"https://codeload.github.com/{EFFECTS_REPO}/tar.gz/{EFFECTS_SHA}"

USER_AGENT = "triz-agent-data-builder/1.0"
HTTP_TIMEOUT = httpx.Timeout(120.0, connect=30.0)


# ---------------------------------------------------------------------------
# Download helpers
# ---------------------------------------------------------------------------
def fetch_text(url: str) -> str:
    response = httpx.get(
        url,
        headers={"User-Agent": USER_AGENT},
        timeout=HTTP_TIMEOUT,
        follow_redirects=True,
    )
    response.raise_for_status()
    return response.text


def fetch_bytes(url: str) -> bytes:
    response = httpx.get(
        url,
        headers={"User-Agent": USER_AGENT},
        timeout=HTTP_TIMEOUT,
        follow_redirects=True,
    )
    response.raise_for_status()
    return response.content


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------
def parse_markdown_table(markdown: str) -> List[List[str]]:
    """Возвращает строки markdown-таблицы без разделителя ``|---|``."""

    rows: List[List[str]] = []
    for line in markdown.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or not stripped.endswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if not cells or set(cells[0]) <= {"-", ":"}:
            continue
        if cells[0].lower() in {"#", "term", "class"}:
            continue
        rows.append(cells)
    return rows


def parse_principles(markdown: str) -> Dict[str, Dict[str, str]]:
    result: Dict[str, Dict[str, str]] = {}
    for cells in parse_markdown_table(markdown):
        if len(cells) < 3 or not cells[0].isdigit():
            continue
        result[cells[0]] = {"name": cells[1], "definition": cells[2]}
    return result


def parse_parameters(markdown: str) -> Dict[str, Dict[str, str]]:
    result: Dict[str, Dict[str, str]] = {}
    for cells in parse_markdown_table(markdown):
        if len(cells) < 3 or not cells[0].isdigit():
            continue
        result[cells[0]] = {"name": cells[1], "definition": cells[2]}
    return result


def parse_standards(markdown: str) -> Dict[str, Dict[str, str]]:
    """Парсит пункты вида ``- **1.1.1 Название.** Описание``."""

    pattern = re.compile(r"^- \*\*(\d+\.\d+\.\d+)\s+(.*?)\*\*\s*(.*)$")
    result: Dict[str, Dict[str, str]] = {}
    for line in markdown.splitlines():
        match = pattern.match(line.strip())
        if not match:
            continue
        standard_id, title, text = match.groups()
        result[standard_id] = {
            "name": title.rstrip(".").strip(),
            "text": text.strip(),
        }
    return result


def parse_effects(tarball: bytes) -> List[Dict[str, Any]]:
    """Читает YAML-файлы эффектов прямо из tar.gz, без распаковки на диск."""

    effects: List[Dict[str, Any]] = []
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as archive:
        for member in archive.getmembers():
            if not member.isfile() or not member.name.endswith(".yaml"):
                continue
            if "/effects/" not in member.name:
                continue
            extracted = archive.extractfile(member)
            if extracted is None:
                continue
            payload = yaml.safe_load(extracted.read().decode("utf-8"))
            if isinstance(payload, dict) and payload.get("id"):
                effects.append(payload)
    effects.sort(key=lambda item: str(item["id"]))
    return effects


# ---------------------------------------------------------------------------
# Domain helpers
# ---------------------------------------------------------------------------
INDUSTRY_BY_PARAMETER: Dict[int, str] = {
    1: "geometry",
    2: "geometry",
    3: "geometry",
    4: "geometry",
    5: "geometry",
    6: "geometry",
    7: "geometry",
    8: "geometry",
    9: "kinematics",
    10: "force",
    11: "force",
    12: "geometry",
    13: "reliability",
    14: "force",
    15: "kinematics",
    16: "kinematics",
    17: "energy",
    18: "environment",
    19: "energy",
    20: "energy",
    21: "kinematics",
    22: "energy",
    23: "substance",
    24: "information",
    25: "time",
    26: "substance",
    27: "reliability",
    28: "information",
    29: "information",
    30: "reliability",
    31: "substance",
    32: "manufacturing",
    33: "manufacturing",
    34: "manufacturing",
    35: "reliability",
    36: "reliability",
    37: "energy",
    38: "manufacturing",
    39: "substance",
}


def parameter_industry(parameter_id: str) -> str:
    try:
        return INDUSTRY_BY_PARAMETER[int(parameter_id)]
    except (KeyError, ValueError):
        return "general"


def _clean(text: str, limit: int = 6000) -> str:
    collapsed = re.sub(r"\s+", " ", text or "").strip()
    return collapsed[:limit].strip()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def _load_i18n(name: str) -> Any:
    path = I18N_DIR / f"{name}_ru.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _count_json_rows(path: Path) -> int:
    """Число записей в статическом наборе (0, если файла ещё нет)."""
    if not path.exists():
        return 0
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        payload = payload.get("entries") or payload.get("items") or []
    return len(payload) if isinstance(payload, list) else 0


# ---------------------------------------------------------------------------
# Dataset builders
# ---------------------------------------------------------------------------
def build_glossary(
    principles_en: Dict[str, Dict[str, str]],
    parameters_en: Dict[str, Dict[str, str]],
    standards_en: Dict[str, Dict[str, str]],
    effects: List[Dict[str, Any]],
) -> List[Dict[str, str]]:
    principles_ru = {item["id"]: item for item in _load_i18n("principles")}
    parameters_ru = {item["id"]: item for item in _load_i18n("parameters")}
    standards_ru = {item["id"]: item for item in _load_i18n("standards")}
    core_terms = _load_i18n("core_terms")

    entries: List[Dict[str, str]] = []

    for term in core_terms:
        entries.append(
            {
                "term": _clean(term["term"], 300),
                "definition": _clean(term["definition"]),
                "category": term["category"],
                "source": "Собственная редакция по классическим работам Г. С. Альтшуллера",
            }
        )

    for principle_id in sorted(principles_en, key=int):
        ru = principles_ru[principle_id]
        entries.append(
            {
                "term": f"{principle_id}. {ru['name']}",
                "definition": _clean(ru["definition"]),
                "category": "principle",
                "source": f"{TRIZ_RAW}/40_principles.md@{TRIZ_SHA}",
            }
        )

    for parameter_id in sorted(parameters_en, key=int):
        ru = parameters_ru[parameter_id]
        entries.append(
            {
                "term": f"{parameter_id}. {ru['name']}",
                "definition": _clean(ru["definition"]),
                "category": "parameter",
                "source": f"{TRIZ_RAW}/39_parameters.md@{TRIZ_SHA}",
            }
        )

    for standard_id in sorted(
        standards_en, key=lambda value: tuple(int(p) for p in value.split("."))
    ):
        ru = standards_ru[standard_id]
        entries.append(
            {
                "term": f"Стандарт {standard_id}. {ru['name']}",
                "definition": _clean(f"{ru['problem']} Решение: {ru['solution']}"),
                "category": "standard",
                "source": f"{TRIZ_RAW}/76_standard_solutions.md@{TRIZ_SHA}",
            }
        )

    for effect in effects:
        text = (effect.get("text") or {}).get("en") or {}
        name = _clean(text.get("name", ""), 300)
        description = _clean(text.get("description", ""))
        if not name or not description:
            continue
        example = _clean(text.get("example", ""))
        definition = description
        if example:
            definition = f"{definition} Пример: {example}"
        review = (effect.get("review") or {}).get("status", "unknown")
        effect_id = effect["id"]
        entries.append(
            {
                "term": name,
                "definition": _clean(definition),
                "category": "effect",
                "source": (
                    f"https://github.com/{EFFECTS_REPO}/blob/{EFFECTS_SHA}"
                    f"/effects/{effect_id}.yaml (review: {review})"
                ),
            }
        )

    return entries


def build_matrix_cases(
    matrix: Dict[str, Any],
    principles_ru: Dict[str, Dict[str, str]],
    parameters_ru: Dict[str, Dict[str, str]],
) -> List[Dict[str, str]]:
    cases: List[Dict[str, str]] = []
    cells = matrix.get("cells") or {}
    for key in sorted(
        cells, key=lambda value: tuple(int(part) for part in value.split(","))
    ):
        improving_id, worsening_id = key.split(",")
        principles = cells[key]
        improving = parameters_ru[improving_id]
        worsening = parameters_ru[worsening_id]
        recommended = "; ".join(
            f"{principle_id}. {principles_ru[str(principle_id)]['name']}"
            for principle_id in principles
        )
        cases.append(
            {
                "title": (
                    f"Противоречие {improving_id}→{worsening_id}: "
                    f"{improving['name']} / {worsening['name']}"
                ),
                "problem_text": (
                    f"Требуется улучшить параметр «{improving['name']}» "
                    f"(№{improving_id}), но это ухудшает параметр "
                    f"«{worsening['name']}» (№{worsening_id})."
                ),
                "solution_text": f"Рекомендуемые приёмы: {recommended}.",
                "methods": "contradiction_matrix,principles_40",
                "industry": parameter_industry(improving_id),
                "source": (
                    f"{TRIZ_RAW}/contradiction_matrix.json@{TRIZ_SHA} " f"(cell {key})"
                ),
            }
        )
    return cases


def build_standard_cases(
    standards_ru: Dict[str, Dict[str, str]],
) -> List[Dict[str, str]]:
    cases: List[Dict[str, str]] = []
    for standard_id in sorted(
        standards_ru, key=lambda value: tuple(int(part) for part in value.split("."))
    ):
        item = standards_ru[standard_id]
        cases.append(
            {
                "title": f"Стандарт {standard_id}. {item['name']}",
                "problem_text": _clean(item["problem"]),
                "solution_text": _clean(item["solution"]),
                "methods": "standards,su_field",
                "industry": "standards",
                "source": f"{TRIZ_RAW}/76_standard_solutions.md@{TRIZ_SHA}",
            }
        )
    return cases


def build_effect_cases(effects: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    cases: List[Dict[str, str]] = []
    for effect in effects:
        review = (effect.get("review") or {}).get("status")
        if review != "geprueft":
            continue
        text = (effect.get("text") or {}).get("en") or {}
        name = _clean(text.get("name", ""), 300)
        description = _clean(text.get("description", ""))
        if not name or not description:
            continue

        functions = [
            str(item).replace("|", " → ")
            for item in (effect.get("functions") or [])
            if item
        ]
        conditions = _clean(text.get("conditions", ""))
        limits = _clean(text.get("limits", ""))
        example = _clean(text.get("example", ""))

        problem_parts = []
        if functions:
            problem_parts.append(
                "Требуется реализовать функцию: " + ", ".join(functions) + "."
            )
        if conditions:
            problem_parts.append(f"Условия: {conditions}")
        if limits:
            problem_parts.append(f"Ограничения: {limits}")
        if not problem_parts:
            problem_parts.append(
                "Требуется подобрать физический эффект под заданную функцию."
            )

        solution = description
        if example:
            solution = f"{solution} Пример применения: {example}"

        domain = (effect.get("domain") or {}).get("en") or "general"
        effect_id = effect["id"]
        cases.append(
            {
                "title": f"Эффект: {name}",
                "problem_text": _clean(" ".join(problem_parts)),
                "solution_text": _clean(solution),
                "methods": "effects",
                "industry": _clean(domain, 80).lower() or "general",
                "source": (
                    f"https://github.com/{EFFECTS_REPO}/blob/{EFFECTS_SHA}"
                    f"/effects/{effect_id}.yaml"
                ),
            }
        )
    return cases


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> int:
    print("Downloading pinned TRIZ sources...")
    principles_md = fetch_text(f"{TRIZ_RAW}/40_principles.md")
    parameters_md = fetch_text(f"{TRIZ_RAW}/39_parameters.md")
    standards_md = fetch_text(f"{TRIZ_RAW}/76_standard_solutions.md")
    matrix = json.loads(fetch_text(f"{TRIZ_RAW}/contradiction_matrix.json"))

    principles_en = parse_principles(principles_md)
    parameters_en = parse_parameters(parameters_md)
    standards_en = parse_standards(standards_md)
    if len(principles_en) != 40:
        raise RuntimeError(f"expected 40 principles, got {len(principles_en)}")
    if len(parameters_en) != 39:
        raise RuntimeError(f"expected 39 parameters, got {len(parameters_en)}")
    if len(standards_en) != 67:
        raise RuntimeError(f"expected 67 standards in source, got {len(standards_en)}")
    if len(matrix.get("cells") or {}) != 1190:
        raise RuntimeError("unexpected contradiction matrix size")

    principles_ru = {item["id"]: item for item in _load_i18n("principles")}
    parameters_ru = {item["id"]: item for item in _load_i18n("parameters")}
    standards_ru = {item["id"]: item for item in _load_i18n("standards")}
    if set(principles_ru) != set(principles_en):
        raise RuntimeError("principles_ru.json does not cover the upstream table")
    if set(parameters_ru) != set(parameters_en):
        raise RuntimeError("parameters_ru.json does not cover the upstream table")
    if set(standards_ru) != set(standards_en):
        raise RuntimeError("standards_ru.json does not cover the upstream table")

    print("Downloading open effects catalog...")
    effects = parse_effects(fetch_bytes(EFFECTS_TARBALL))
    print(f"Parsed {len(effects)} effects")

    glossary = build_glossary(principles_en, parameters_en, standards_en, effects)
    matrix_cases = build_matrix_cases(matrix, principles_ru, parameters_ru)
    standard_cases = build_standard_cases(standards_ru)
    effect_cases = build_effect_cases(effects)

    _write_json(
        GLOSSARY_DIR / "core_terms.json",
        [
            e
            for e in glossary
            if e["category"] not in {"principle", "parameter", "standard", "effect"}
        ],
    )
    _write_json(
        GLOSSARY_DIR / "principles_40.json",
        [e for e in glossary if e["category"] == "principle"],
    )
    _write_json(
        GLOSSARY_DIR / "parameters_39.json",
        [e for e in glossary if e["category"] == "parameter"],
    )
    _write_json(
        GLOSSARY_DIR / "standards_67.json",
        [e for e in glossary if e["category"] == "standard"],
    )
    _write_json(
        GLOSSARY_DIR / "effects.json",
        [e for e in glossary if e["category"] == "effect"],
    )

    _write_json(CASES_DIR / "contradiction_matrix.json", matrix_cases)
    _write_json(CASES_DIR / "standards_67.json", standard_cases)
    _write_json(CASES_DIR / "effects_reviewed.json", effect_cases)

    extra_glossary = {
        "physics_mechanics_ru": GLOSSARY_DIR / "physics_mechanics_ru.json",
        "physics_thermal_optics_ru": GLOSSARY_DIR / "physics_thermal_optics_ru.json",
        "physics_electro_materials_ru": GLOSSARY_DIR
        / "physics_electro_materials_ru.json",
        "physics_laws_ru": GLOSSARY_DIR / "physics_laws_ru.json",
        "triz_methods_extra": GLOSSARY_DIR / "triz_methods_extra.json",
    }
    extra_cases = {"physics_ru": CASES_DIR / "physics_ru.json"}
    extra_glossary_counts = {
        name: _count_json_rows(path) for name, path in extra_glossary.items()
    }
    extra_cases_counts = {
        name: _count_json_rows(path) for name, path in extra_cases.items()
    }
    glossary_total = len(glossary) + sum(extra_glossary_counts.values())
    cases_total = (
        len(matrix_cases)
        + len(standard_cases)
        + len(effect_cases)
        + sum(extra_cases_counts.values())
    )

    sources = {
        "format_version": 1,
        "generated_by": (
            "scripts/import/build_triz_sources.py + "
            "scripts/import/build_physics_cases.py"
        ),
        "sources": {
            "triz-engineering-solver": {
                "repository": f"https://github.com/{TRIZ_REPO}",
                "commit": TRIZ_SHA,
                "license": "MIT",
                "files": [
                    "resources/39_parameters.md",
                    "resources/40_principles.md",
                    "resources/76_standard_solutions.md",
                    "resources/contradiction_matrix.json",
                ],
            },
            "open-effects-catalog": {
                "repository": f"https://github.com/{EFFECTS_REPO}",
                "commit": EFFECTS_SHA,
                "license": "MIT",
                "files": ["effects/*.yaml"],
            },
            "russian-editorial-maps": {
                "path": "data/import/i18n/",
                "license": "собственная редакция проекта",
            },
            "russian-physics-base": {
                "path": "data/import/glossary/physics_*_ru.json",
                "license": "собственная редакция по открытым учебникам физики и ТРИЗ",
                "cases_builder": "scripts/import/build_physics_cases.py",
            },
        },
        "counts": {
            "glossary_entries": glossary_total,
            "cases": cases_total,
            "matrix_cells": len(matrix_cases),
            "standards": len(standard_cases),
            "effects_total": len(effects),
            "effects_reviewed_cases": len(effect_cases),
            "physics_effects_ru": sum(
                extra_glossary_counts[name]
                for name in (
                    "physics_mechanics_ru",
                    "physics_thermal_optics_ru",
                    "physics_electro_materials_ru",
                )
            ),
            "physics_laws_ru": extra_glossary_counts["physics_laws_ru"],
            "triz_methods_extra": extra_glossary_counts["triz_methods_extra"],
            "physics_cases_ru": extra_cases_counts["physics_ru"],
        },
    }
    _write_json(DATA_DIR / "sources.json", sources)

    print(
        "Wrote glossary={glossary}, cases={cases} "
        "(matrix={matrix}, standards={standards}, effects={effects}, "
        "physics_glossary={physics_glossary}, physics_cases={physics_cases})".format(
            glossary=glossary_total,
            cases=cases_total,
            matrix=len(matrix_cases),
            standards=len(standard_cases),
            effects=len(effect_cases),
            physics_glossary=sum(extra_glossary_counts.values()),
            physics_cases=sum(extra_cases_counts.values()),
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise

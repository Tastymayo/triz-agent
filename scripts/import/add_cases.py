#!/usr/bin/env python3
"""Импорт кейсов решений ТРИЗ в таблицу ``solution_cases``.

Примеры::

    python scripts/import/add_cases.py --list
    python scripts/import/add_cases.py
    python scripts/import/add_cases.py --builtin contradiction_matrix
    python scripts/import/add_cases.py --file data/import/cases/standards_67.json
    python scripts/import/add_cases.py --csv my_cases.csv

Без ``--file/--csv/--json`` импортируются все встроенные наборы.
Повторный запуск идемпотентен: существующие id пропускаются.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import List, Optional

# Скрипты импорта не должны печатать каждый SQL-запрос: на Windows
# SQLAlchemy echo падает на кириллице в cp1251-консоли. Для процесса
# импорта echo отключается, приложение продолжает жить со своим DEBUG.
os.environ["DEBUG"] = "false"
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

# Разрешаем запуск как `python scripts/import/add_cases.py` из корня.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.data.importers import read_many  # noqa: E402
from backend.data.schema import create_schema  # noqa: E402
from backend.data.solution_cases import (  # noqa: E402
    prepare_case_entry,
    solution_case_manager,
)
from backend.data.triz_builtin import (
    CASE_SETS,
    list_builtin,
    load_case_entries,
)  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Import TRIZ solution cases into the database."
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="Show built-in case sets and exit.",
    )
    parser.add_argument(
        "--builtin",
        default=None,
        help="Comma-separated built-in sets (default: all).",
    )
    parser.add_argument(
        "--file",
        action="append",
        default=[],
        help="CSV or JSON file; may be repeated.",
    )
    parser.add_argument(
        "--csv",
        action="append",
        default=[],
        help="Alias for --file with a CSV path.",
    )
    parser.add_argument(
        "--json",
        action="append",
        default=[],
        help="Alias for --file with a JSON path.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate entries without writing to the database.",
    )
    return parser


def show_builtin() -> None:
    print("Built-in case sets:")
    for item in list_builtin():
        if item["kind"] != "cases":
            continue
        print(f"  {item['name']:<22} {item['path']:<32} {item['count']} entries")
    print(f"\nAvailable names: {', '.join(CASE_SETS)}")


def collect_rows(args: argparse.Namespace) -> List[dict]:
    paths: List[Path] = []
    for raw in [*args.file, *args.csv, *args.json]:
        path = Path(raw)
        if not path.is_absolute():
            path = (Path.cwd() / path).resolve()
        if not path.exists():
            raise FileNotFoundError(f"file not found: {path}")
        paths.append(path)

    if paths:
        return read_many(paths, "cases")
    return load_case_entries(args.builtin)


async def run(args: argparse.Namespace) -> int:
    rows = collect_rows(args)
    if not rows:
        print("No entries to import.", file=sys.stderr)
        return 1

    if args.dry_run:
        valid = sum(1 for row in rows if prepare_case_entry(row) is not None)
        print(
            f"Dry run: {valid} valid / {len(rows)} total entries, "
            f"{len(rows) - valid} invalid."
        )
        return 0 if valid else 1

    await create_schema()
    stats = await solution_case_manager.add_many(rows)
    print(
        f"Inserted {stats.inserted} / {stats.total} entries, "
        f"skipped {stats.skipped} duplicates, invalid {stats.invalid}."
    )
    return 0 if stats.inserted + stats.skipped > 0 else 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.list:
        show_builtin()
        return 0
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())

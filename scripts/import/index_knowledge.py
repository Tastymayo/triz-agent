#!/usr/bin/env python3
"""Индексация базы знаний ТРИЗ в Qdrant.

Примеры::

    python scripts/import/index_knowledge.py --list
    python scripts/import/index_knowledge.py --dry-run
    python scripts/import/index_knowledge.py
    python scripts/import/index_knowledge.py --no-recreate

По умолчанию коллекция Qdrant пересоздаётся и заполняется заново.
``--no-recreate`` только добавляет отсутствующие точки (идемпотентный
upsert по uuid5), не удаляя коллекцию. Qdrant должен быть запущен:

    docker compose -f infrastructure/docker-compose.yml up -d qdrant
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import List, Optional

# Не печатаем SQL-запросы: на Windows cp1251-консоль падает на кириллице.
os.environ["DEBUG"] = "false"
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.models import KIND_CASE, KIND_TERM  # noqa: E402
from backend.data.knowledge_manager import knowledge_manager  # noqa: E402
from backend.data.schema import create_schema  # noqa: E402
from backend.retrieval.vector_index import get_vector_index  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Index the TRIZ knowledge base into Qdrant."
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="Show database counts and exit.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be indexed without writing vectors.",
    )
    parser.add_argument(
        "--no-recreate",
        action="store_true",
        help="Do not drop the collection; only upsert missing vectors.",
    )
    return parser


async def show_counts() -> None:
    terms = await knowledge_manager.count(KIND_TERM)
    cases = await knowledge_manager.count(KIND_CASE)
    print(f"Database: {terms} terms, {cases} cases ({terms + cases} total)")


async def run(args: argparse.Namespace) -> int:
    await create_schema()
    await show_counts()

    if args.list or args.dry_run:
        return 0

    if args.no_recreate:
        await knowledge_manager.ensure_loaded()
        print("Indexes ensured without recreating the Qdrant collection.")
    else:
        await knowledge_manager.load_all_into_cache()
        print("Qdrant collection recreated and fully indexed.")

    vector_index = get_vector_index()
    vectors = await asyncio.to_thread(vector_index.count)
    print(f"Qdrant: {vectors} vectors in '{vector_index.collection_name}'")

    expected = await knowledge_manager.count()
    if vectors < expected:
        print(
            f"WARNING: expected at least {expected} vectors, got {vectors}. "
            "Is Qdrant running?",
            file=sys.stderr,
        )
        return 1
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())

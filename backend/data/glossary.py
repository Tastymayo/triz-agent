# backend/data/glossary.py
"""Импорт и чтение справочника терминов ТРИЗ.

Менеджер намеренно не зависит от FastAPI: его используют и скрипты
импорта, и будущий retrieval-слой. Единственная зависимость —
фабрика async-сессий SQLAlchemy.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, List, Mapping, Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.data.ids import make_term_id
from backend.db.models import TrizTermDB
from backend.db.session import AsyncSessionLocal

_WHITESPACE_RE = re.compile(r"\s+")


@dataclass
class ImportStats:
    """Результат пакетного импорта."""

    inserted: int = 0
    skipped: int = 0
    invalid: int = 0
    total: int = 0
    errors: List[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "inserted": self.inserted,
            "skipped": self.skipped,
            "invalid": self.invalid,
            "total": self.total,
        }


def _clean(value: Any, limit: int = 6000) -> str:
    if value is None:
        return ""
    return _WHITESPACE_RE.sub(" ", str(value)).strip()[:limit]


def prepare_glossary_entry(entry: Mapping[str, Any]) -> Optional[dict]:
    """Валидирует запись и возвращает kwargs для ``TrizTermDB``.

    ``None`` означает, что запись непригодна и должна попасть в
    счётчик ``invalid``, а не в БД.
    """

    term = _clean(entry.get("term"), 300)
    definition = _clean(entry.get("definition"))
    if len(term) < 2 or len(definition) < 5:
        return None

    category = _clean(entry.get("category"), 80) or "general"
    source = _clean(entry.get("source")) or None
    entry_id = _clean(entry.get("id"), 120) or make_term_id(category, term)

    return {
        "id": entry_id,
        "term": term,
        "definition": definition,
        "category": category,
        "source": source,
    }


def _chunks(values: Sequence[str], size: int) -> Iterable[Sequence[str]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


class GlossaryManager:
    """Пакетная запись терминов с идемпотентностью по детерминированному id."""

    def __init__(
        self,
        session_factory: Callable[[], AsyncSession] = AsyncSessionLocal,
        batch_size: int = 500,
    ) -> None:
        self._session_factory = session_factory
        self._batch_size = batch_size

    async def add_many(self, entries: Iterable[Mapping[str, Any]]) -> ImportStats:
        prepared: List[dict] = []
        seen_ids: set[str] = set()
        stats = ImportStats()

        for raw in entries:
            stats.total += 1
            item = prepare_glossary_entry(raw)
            if item is None:
                stats.invalid += 1
                continue
            if item["id"] in seen_ids:
                stats.skipped += 1
                continue
            seen_ids.add(item["id"])
            prepared.append(item)

        if not prepared:
            return stats

        async with self._session_factory() as session:
            existing: set[str] = set()
            ids = [item["id"] for item in prepared]
            for chunk in _chunks(ids, self._batch_size):
                result = await session.execute(
                    select(TrizTermDB.id).where(TrizTermDB.id.in_(chunk))
                )
                existing.update(result.scalars().all())

            new_items = [item for item in prepared if item["id"] not in existing]
            if new_items:
                session.add_all(TrizTermDB(**item) for item in new_items)
                await session.commit()

        stats.inserted = len(new_items)
        stats.skipped += len(prepared) - len(new_items)
        return stats

    async def count(self) -> int:
        async with self._session_factory() as session:
            result = await session.execute(select(func.count()).select_from(TrizTermDB))
            return int(result.scalar_one())

    async def list_terms(
        self,
        category: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[TrizTermDB]:
        async with self._session_factory() as session:
            query = (
                select(TrizTermDB).order_by(TrizTermDB.term).limit(limit).offset(offset)
            )
            if category:
                query = query.where(TrizTermDB.category == category)
            result = await session.execute(query)
            return list(result.scalars().all())


glossary_manager = GlossaryManager()

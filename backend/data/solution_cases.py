# backend/data/solution_cases.py
"""Импорт и чтение базы разобранных кейсов ТРИЗ.

Кейс — это условие задачи, найденное решение и методы, которые к нему
привели. В отличие от translation memory, здесь нет языковой пары:
естественный ключ — ``industry + title``.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Iterable, List, Mapping, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.data.glossary import ImportStats, _chunks
from backend.data.ids import make_case_id
from backend.db.models import SolutionCaseDB
from backend.db.session import AsyncSessionLocal

_WHITESPACE_RE = re.compile(r"\s+")


def _clean(value: Any, limit: int = 12000) -> str:
    if value is None:
        return ""
    return _WHITESPACE_RE.sub(" ", str(value)).strip()[:limit]


def _join_methods(value: Any) -> str:
    if isinstance(value, (list, tuple, set)):
        items = [str(item).strip() for item in value if str(item).strip()]
        return ",".join(items)
    return _clean(value, 500)


def prepare_case_entry(entry: Mapping[str, Any]) -> Optional[dict]:
    """Валидирует кейс и возвращает kwargs для ``SolutionCaseDB``."""

    title = _clean(entry.get("title"), 500)
    problem_text = _clean(entry.get("problem_text"))
    solution_text = _clean(entry.get("solution_text"))
    if len(title) < 3 or len(problem_text) < 10 or len(solution_text) < 5:
        return None

    industry = _clean(entry.get("industry"), 80) or "general"
    methods = _join_methods(entry.get("methods"))
    source = _clean(entry.get("source")) or None
    entry_id = _clean(entry.get("id"), 120) or make_case_id(industry, title)

    return {
        "id": entry_id,
        "title": title,
        "problem_text": problem_text,
        "solution_text": solution_text,
        "methods": methods,
        "industry": industry,
        "source": source,
    }


class SolutionCaseManager:
    """Пакетная запись кейсов с идемпотентностью по детерминированному id."""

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
            item = prepare_case_entry(raw)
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
                    select(SolutionCaseDB.id).where(SolutionCaseDB.id.in_(chunk))
                )
                existing.update(result.scalars().all())

            new_items = [item for item in prepared if item["id"] not in existing]
            if new_items:
                session.add_all(SolutionCaseDB(**item) for item in new_items)
                await session.commit()

        stats.inserted = len(new_items)
        stats.skipped += len(prepared) - len(new_items)
        return stats

    async def count(self) -> int:
        async with self._session_factory() as session:
            result = await session.execute(
                select(func.count()).select_from(SolutionCaseDB)
            )
            return int(result.scalar_one())

    async def list_cases(
        self,
        industry: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[SolutionCaseDB]:
        async with self._session_factory() as session:
            query = select(SolutionCaseDB).order_by(SolutionCaseDB.title)
            if industry:
                query = query.where(SolutionCaseDB.industry == industry)
            query = query.limit(limit).offset(offset)
            result = await session.execute(query)
            return list(result.scalars().all())


solution_case_manager = SolutionCaseManager()

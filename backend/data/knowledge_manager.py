# backend/data/knowledge_manager.py
"""Менеджер базы знаний ТРИЗ: загрузка, BM25 и синхронизация с Qdrant.

Аналог ``TMManager`` из методички. Отличия предметной области:

- вместо языковой пары записи группируются по виду (``term`` / ``case``);
- вместо одной таблицы TM читаются ``triz_terms`` и ``solution_cases``;
- поиск по умолчанию идёт по кейсам, потому что именно они дают
  контекст для решения новой задачи.

BM25 пересобирается лениво: вставка только помечает вид «грязным»,
а первый поиск пересобирает индекс один раз.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import get_settings
from backend.core.models import (
    KIND_CASE,
    KIND_TERM,
    KnowledgeEntry,
)
from backend.data.ids import make_case_id, make_term_id
from backend.db.models import SolutionCaseDB, TrizTermDB
from backend.db.session import AsyncSessionLocal
from backend.retrieval.bm25_index import BM25Index
from backend.retrieval.vector_index import get_vector_index

logger = logging.getLogger(__name__)

_KIND_TABLE = {
    KIND_TERM: TrizTermDB,
    KIND_CASE: SolutionCaseDB,
}
_ALL_KINDS = (KIND_TERM, KIND_CASE)


def _term_row(row: TrizTermDB) -> KnowledgeEntry:
    return KnowledgeEntry(
        id=row.id,
        kind=KIND_TERM,
        title=row.term,
        text=row.definition,
        industry=row.category or "general",
        source=row.source,
    )


def _case_row(row: SolutionCaseDB) -> KnowledgeEntry:
    return KnowledgeEntry(
        id=row.id,
        kind=KIND_CASE,
        title=row.title,
        text=row.problem_text,
        solution=row.solution_text,
        methods=row.methods,
        industry=row.industry or "general",
        source=row.source,
    )


def _entry_values(entry: KnowledgeEntry, entry_id: str) -> Dict[str, Any]:
    if entry.kind == KIND_TERM:
        return {
            "id": entry_id,
            "term": entry.title,
            "definition": entry.text,
            "category": entry.industry,
            "source": entry.source,
        }
    return {
        "id": entry_id,
        "title": entry.title,
        "problem_text": entry.text,
        "solution_text": entry.solution,
        "methods": entry.methods,
        "industry": entry.industry,
        "source": entry.source,
    }


def _ensure_entry_id(entry: KnowledgeEntry) -> str:
    if entry.id:
        return entry.id
    if entry.kind == KIND_TERM:
        entry.id = make_term_id(entry.industry, entry.title)
    else:
        entry.id = make_case_id(entry.industry, entry.title)
    return entry.id


def _chunks(values: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


class KnowledgeManager:
    """Ядро RAG: in-memory кэш, BM25 и Qdrant."""

    def __init__(
        self,
        session_factory: Callable[[], AsyncSession] = AsyncSessionLocal,
        vector_index_factory: Callable = get_vector_index,
        batch_size: int = 500,
    ) -> None:
        self._session_factory = session_factory
        self._vector_index_factory = vector_index_factory
        self._batch_size = batch_size

        self._cache: List[KnowledgeEntry] = []
        self._bm25_indexes: Dict[str, BM25Index] = {}
        self._bm25_dirty: Set[str] = set()
        self._lock = asyncio.Lock()
        self._loaded = False

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------
    async def _fetch_entries(self, kind: Optional[str] = None) -> List[KnowledgeEntry]:
        async with self._session_factory() as session:
            entries: List[KnowledgeEntry] = []
            if kind in (None, KIND_TERM):
                result = await session.execute(
                    select(TrizTermDB).order_by(TrizTermDB.id)
                )
                entries.extend(_term_row(row) for row in result.scalars().all())
            if kind in (None, KIND_CASE):
                result = await session.execute(
                    select(SolutionCaseDB).order_by(SolutionCaseDB.id)
                )
                entries.extend(_case_row(row) for row in result.scalars().all())
            return entries

    async def _fetch_all_entries(self) -> List[KnowledgeEntry]:
        return await self._fetch_entries()

    async def _build_bm25_for_kind(self, kind: str) -> None:
        kind_entries = [entry for entry in self._cache if entry.kind == kind]
        bm25 = BM25Index()
        await asyncio.to_thread(bm25.initialize, kind_entries)
        self._bm25_indexes[kind] = bm25
        self._bm25_dirty.discard(kind)

    async def _rebuild_bm25_all(self) -> None:
        grouped: Dict[str, List[KnowledgeEntry]] = {}
        for entry in self._cache:
            grouped.setdefault(entry.kind, []).append(entry)

        self._bm25_indexes = {}
        for kind in _ALL_KINDS:
            bm25 = BM25Index()
            await asyncio.to_thread(bm25.initialize, grouped.get(kind, []))
            self._bm25_indexes[kind] = bm25
        self._bm25_dirty.clear()

    async def _ensure_indexes_loaded(self) -> None:
        """Ленивая загрузка в request-path без пересоздания коллекции."""

        await self._rebuild_bm25_all()
        if not self._cache:
            return

        vector_index = self._vector_index_factory()
        existing = await asyncio.to_thread(vector_index.count)
        if existing >= len(self._cache):
            logger.info(
                "Qdrant already contains %d vectors; skipping reindex",
                existing,
            )
            return

        await asyncio.to_thread(vector_index.add_entries, self._cache)
        logger.info("Indexes ensured for %d entries", len(self._cache))

    async def _rebuild_all_indexes(self) -> None:
        """Полная переиндексация; безопасна только в одном процессе."""

        await self._rebuild_bm25_all()
        vector_index = self._vector_index_factory()
        await asyncio.to_thread(vector_index.recreate_collection)
        await asyncio.to_thread(vector_index.add_entries, self._cache)
        logger.info("Rebuilt all indexes for %d entries", len(self._cache))

    async def ensure_loaded(self) -> None:
        if self._loaded:
            return
        async with self._lock:
            if self._loaded:
                return
            self._cache = await self._fetch_all_entries()
            await self._ensure_indexes_loaded()
            self._loaded = True

    async def load_all_into_cache(self) -> None:
        """Полная перезагрузка и переиндексация (CLI / Celery)."""

        async with self._lock:
            self._cache = await self._fetch_all_entries()
            await self._rebuild_all_indexes()
            self._loaded = True

    def invalidate(self) -> None:
        """Сбрасывает кэш (например, после внешнего импорта)."""

        self._cache = []
        self._bm25_indexes = {}
        self._bm25_dirty = set()
        self._loaded = False

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------
    async def add_entry(self, entry: KnowledgeEntry) -> int:
        return await self.add_many([entry])

    async def add_many(self, entries: Iterable[KnowledgeEntry]) -> int:
        entries = list(entries)
        if not entries:
            return 0

        await self.ensure_loaded()

        async with self._session_factory() as session:
            inserted = await self.insert_in_session(entries, session)
            if not inserted:
                logger.debug("add_many: nothing to insert (all duplicates)")
                return 0
            try:
                await session.commit()
            except Exception:
                await session.rollback()
                raise

        await self.index_after_insert(inserted)
        logger.info(
            "add_many: inserted %d entries (skipped %d duplicates)",
            len(inserted),
            len(entries) - len(inserted),
        )
        return len(inserted)

    async def insert_in_session(
        self,
        entries: List[KnowledgeEntry],
        session: AsyncSession,
    ) -> List[KnowledgeEntry]:
        if not entries:
            return []

        unique: Dict[str, KnowledgeEntry] = {}
        for entry in entries:
            unique.setdefault(_ensure_entry_id(entry), entry)

        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for entry_id, entry in unique.items():
            grouped.setdefault(entry.kind, []).append(_entry_values(entry, entry_id))

        inserted_ids: Set[str] = set()
        dialect_name = session.get_bind().dialect.name
        for kind, values in grouped.items():
            table = _KIND_TABLE[kind]
            for chunk in _chunks(values, self._batch_size):
                stmt = self._build_insert_do_nothing_stmt(
                    table, list(chunk), dialect_name
                )
                result = await session.execute(stmt)
                inserted_ids.update(result.scalars().all())

        return [entry for entry_id, entry in unique.items() if entry_id in inserted_ids]

    @staticmethod
    def _build_insert_do_nothing_stmt(
        table,
        values: List[Dict[str, Any]],
        dialect_name: Optional[str] = None,
    ):
        # Диалект берём у сессии, а не у настроек: в тестах сессия может
        # смотреть на SQLite, пока ``DATABASE_URL`` указывает на Postgres.
        dialect = dialect_name or (
            "postgresql"
            if get_settings().ASYNC_DATABASE_URL.startswith("postgresql")
            else "sqlite"
        )
        if dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert as pg_insert

            return (
                pg_insert(table)
                .values(values)
                .on_conflict_do_nothing(index_elements=[table.id])
                .returning(table.id)
            )
        if dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert as sqlite_insert

            return (
                sqlite_insert(table)
                .values(values)
                .on_conflict_do_nothing(index_elements=[table.id])
                .returning(table.id)
            )
        raise RuntimeError(
            f"Unsupported database dialect for knowledge insert: {dialect!r}. "
            "Only postgresql and sqlite are supported."
        )

    async def index_after_insert(self, inserted: List[KnowledgeEntry]) -> None:
        if not inserted:
            return

        async with self._lock:
            self._cache.extend(inserted)
            for entry in inserted:
                self._bm25_dirty.add(entry.kind)
            await asyncio.to_thread(self._vector_index_factory().add_entries, inserted)

    async def delete_entry(self, entry_id: str) -> bool:
        await self.ensure_loaded()

        removed: Optional[KnowledgeEntry] = None
        for index, entry in enumerate(self._cache):
            if entry.id == entry_id:
                removed = entry
                del self._cache[index]
                break

        if removed is None:
            logger.warning("Knowledge entry %s not found", entry_id)
            return False

        table = _KIND_TABLE[removed.kind]
        async with self._session_factory() as session:
            result = await session.execute(delete(table).where(table.id == entry_id))
            try:
                await session.commit()
            except Exception:
                await session.rollback()
                self._cache.append(removed)
                raise

            if (result.rowcount or 0) == 0:
                logger.warning(
                    "Knowledge entry %s was in cache but not in the database",
                    entry_id,
                )

        async with self._lock:
            self._bm25_dirty.add(removed.kind)
            await asyncio.to_thread(
                self._vector_index_factory().delete_by_filter,
                entry_id,
                removed.kind,
            )
        return True

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------
    async def search(
        self,
        query: str,
        kind: Optional[str] = KIND_CASE,
        top_n: int = 5,
    ) -> List[KnowledgeEntry]:
        """BM25-поиск; ``kind=None`` ищет по терминам и кейсам сразу."""

        await self.ensure_loaded()
        if not (query or "").strip() or top_n <= 0:
            return []

        kinds = list(_ALL_KINDS) if kind is None else [kind]
        for item in kinds:
            if item not in self._bm25_indexes:
                continue
            if item in self._bm25_dirty:
                async with self._lock:
                    if item in self._bm25_dirty:
                        await self._build_bm25_for_kind(item)

        loop = asyncio.get_running_loop()
        results: List[KnowledgeEntry] = []
        try:
            for item in kinds:
                bm25 = self._bm25_indexes.get(item)
                if bm25 is None:
                    continue
                results.extend(
                    await loop.run_in_executor(None, bm25.search, query, top_n)
                )
        except Exception as exc:  # noqa: BLE001 - поиск не должен падать
            logger.error("BM25 search error: %s", exc)
            return []

        results.sort(key=lambda entry: entry.score or 0.0, reverse=True)
        return results[:top_n]

    async def count(self, kind: Optional[str] = None) -> int:
        async with self._session_factory() as session:
            tables = (
                [_KIND_TABLE[kind]]
                if kind in _KIND_TABLE
                else [_KIND_TABLE[item] for item in _ALL_KINDS]
            )
            total = 0
            for table in tables:
                result = await session.execute(select(func.count()).select_from(table))
                total += int(result.scalar_one())
            return total

    async def list_all(
        self,
        kind: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
        industry: Optional[str] = None,
    ) -> List[KnowledgeEntry]:
        async with self._session_factory() as session:
            entries: List[KnowledgeEntry] = []
            if kind in (None, KIND_TERM):
                query = (
                    select(TrizTermDB)
                    .order_by(TrizTermDB.term)
                    .offset(offset)
                    .limit(limit)
                )
                if industry:
                    query = query.where(TrizTermDB.category == industry)
                result = await session.execute(query)
                entries.extend(_term_row(row) for row in result.scalars().all())
            if kind in (None, KIND_CASE):
                query = (
                    select(SolutionCaseDB)
                    .order_by(SolutionCaseDB.title)
                    .offset(offset)
                    .limit(limit)
                )
                if industry:
                    query = query.where(SolutionCaseDB.industry == industry)
                result = await session.execute(query)
                entries.extend(_case_row(row) for row in result.scalars().all())
            return entries

    async def search_cases(self, query: str, top_n: int = 5) -> List[KnowledgeEntry]:
        return await self.search(query, kind=KIND_CASE, top_n=top_n)

    async def search_terms(self, query: str, top_n: int = 5) -> List[KnowledgeEntry]:
        return await self.search(query, kind=KIND_TERM, top_n=top_n)


knowledge_manager = KnowledgeManager()

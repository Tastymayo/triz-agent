# tests/unit/test_knowledge_search.py
"""Менеджер базы знаний: импорт, ленивый BM25 и удаление."""

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.core.models import KIND_CASE, KIND_TERM, KnowledgeEntry
from backend.data.knowledge_manager import KnowledgeManager
from backend.db.models import Base


class FakeVectorIndex:
    def __init__(self):
        self.entries = []
        self.deleted = []
        self.recreated = 0
        self.available = True

    def add_entries(self, entries):
        if not self.available:
            return 0
        self.entries.extend(entries)
        return len(entries)

    def delete_by_filter(self, entry_id, kind=None):
        self.deleted.append((entry_id, kind))

    def recreate_collection(self):
        self.recreated += 1
        self.entries = []

    def count(self, kind=None):
        if not self.available:
            return 0
        if kind is None:
            return len(self.entries)
        return sum(1 for entry in self.entries if entry.kind == kind)


@pytest.fixture
async def session_factory(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path.as_posix()}/knowledge.db",
        poolclass=NullPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
def vector_index():
    return FakeVectorIndex()


@pytest.fixture
def manager(session_factory, vector_index):
    return KnowledgeManager(
        session_factory=session_factory,
        vector_index_factory=lambda: vector_index,
    )


CASES = [
    KnowledgeEntry(
        id="case|heat",
        kind=KIND_CASE,
        title="Нагрев корпуса",
        text="Корпус прибора нагревается, вентилятор использовать нельзя.",
        solution="Применить тепловую трубку.",
        methods="principles_40,effects",
        industry="energy",
    ),
    KnowledgeEntry(
        id="case|vibration",
        kind=KIND_CASE,
        title="Вибрация опоры",
        text="Опора вибрирует при работе двигателя.",
        solution="Ввести демпфер.",
        methods="standards,su_field",
        industry="kinematics",
    ),
]

TERMS = [
    KnowledgeEntry(
        id=None,
        kind=KIND_TERM,
        title="Дробление",
        text="Разделить объект на независимые части.",
        industry="principle",
    ),
]


class TestAddAndSearch:
    async def test_add_many_is_idempotent(self, manager):
        first = await manager.add_many(CASES)
        second = await manager.add_many(CASES)

        assert first == 2
        assert second == 0
        assert await manager.count(KIND_CASE) == 2

    async def test_entry_without_id_gets_deterministic_id(self, manager):
        await manager.add_many(TERMS)
        rows = await manager.list_all(KIND_TERM)

        assert rows[0].id is not None
        assert rows[0].id.startswith("principle|")

    async def test_search_finds_case_by_problem(self, manager):
        await manager.add_many(CASES)

        results = await manager.search_cases("нагрев корпуса", top_n=5)

        assert results
        assert results[0].title == "Нагрев корпуса"
        assert results[0].solution == "Применить тепловую трубку."

    async def test_search_terms_and_all_kinds(self, manager):
        await manager.add_many([*CASES, *TERMS])

        terms = await manager.search_terms("дробление")
        everything = await manager.search("объект", kind=None, top_n=10)

        assert terms and terms[0].kind == KIND_TERM
        assert {entry.kind for entry in everything} <= {KIND_CASE, KIND_TERM}

    async def test_empty_query_returns_nothing(self, manager):
        await manager.add_many(CASES)
        assert await manager.search_cases("   ") == []


class TestLazyBm25:
    async def test_insert_marks_dirty_without_rebuild(self, manager):
        await manager.add_many(CASES)

        assert KIND_CASE in manager._bm25_dirty
        assert manager._bm25_indexes[KIND_CASE].size == 0

    async def test_search_rebuilds_dirty_index_once(self, manager):
        await manager.add_many(CASES)

        await manager.search_cases("нагрев")

        assert KIND_CASE not in manager._bm25_dirty
        assert manager._bm25_indexes[KIND_CASE].size == 2

    async def test_add_many_does_not_rebuild_between_items(self, manager):
        await manager.add_many(CASES[:1])
        await manager.add_many(CASES[1:])

        assert manager._bm25_indexes[KIND_CASE].size == 0
        await manager.search_cases("опора")
        assert manager._bm25_indexes[KIND_CASE].size == 2


class TestInsertInSession:
    async def test_duplicates_inside_one_batch(self, manager, session_factory):
        async with session_factory() as session:
            inserted = await manager.insert_in_session(
                [CASES[0], CASES[0]],
                session,
            )
            await session.commit()

        assert len(inserted) == 1
        assert await manager.count(KIND_CASE) == 1

    async def test_existing_row_is_not_returned(self, manager, session_factory):
        await manager.add_many(CASES[:1])

        async with session_factory() as session:
            inserted = await manager.insert_in_session(CASES, session)
            await session.commit()

        assert [entry.id for entry in inserted] == ["case|vibration"]


class TestDelete:
    async def test_delete_removes_from_cache_database_and_qdrant(
        self, manager, vector_index
    ):
        await manager.add_many(CASES)

        assert await manager.delete_entry("case|heat") is True

        assert await manager.count(KIND_CASE) == 1
        assert KIND_CASE in manager._bm25_dirty
        assert vector_index.deleted == [("case|heat", KIND_CASE)]

        results = await manager.search_cases("нагрев")
        assert all(entry.id != "case|heat" for entry in results)

    async def test_delete_unknown_returns_false(self, manager):
        assert await manager.delete_entry("case|missing") is False

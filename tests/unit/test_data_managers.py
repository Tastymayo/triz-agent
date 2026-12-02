# tests/unit/test_data_managers.py
"""Пакетный импорт глоссария и кейсов: идемпотентность и валидация."""

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.data.glossary import GlossaryManager, prepare_glossary_entry
from backend.data.solution_cases import SolutionCaseManager, prepare_case_entry
from backend.db.models import Base


@pytest.fixture
async def session_factory(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path.as_posix()}/data.db",
        poolclass=NullPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


TERMS = [
    {
        "term": "Техническое противоречие",
        "definition": "Улучшение одного параметра ухудшает другой.",
        "category": "contradiction",
        "source": "test",
    },
    {
        "term": "ИКР",
        "definition": "Идеальный конечный результат.",
        "category": "concept",
    },
    {
        "term": "Дробление",
        "definition": "Разделить объект на независимые части.",
        "category": "principle",
    },
]


class TestGlossaryManager:
    async def test_insert_then_skip_duplicates(self, session_factory):
        manager = GlossaryManager(session_factory=session_factory)

        first = await manager.add_many(TERMS)
        assert first.inserted == 3
        assert first.skipped == 0
        assert first.invalid == 0
        assert await manager.count() == 3

        second = await manager.add_many(TERMS)
        assert second.inserted == 0
        assert second.skipped == 3
        assert await manager.count() == 3

    async def test_deduplicates_inside_one_batch(self, session_factory):
        manager = GlossaryManager(session_factory=session_factory)
        rows = [TERMS[0], dict(TERMS[0], term=" техническое   противоречие ")]

        stats = await manager.add_many(rows)

        assert stats.inserted == 1
        assert stats.skipped == 1
        assert await manager.count() == 1

    async def test_counts_invalid_entries(self, session_factory):
        manager = GlossaryManager(session_factory=session_factory)

        stats = await manager.add_many(
            [{"term": "", "definition": "x"}, {"term": "ok", "definition": ""}]
        )

        assert stats.inserted == 0
        assert stats.invalid == 2
        assert await manager.count() == 0

    def test_prepare_uses_deterministic_id(self):
        first = prepare_glossary_entry(TERMS[0])
        second = prepare_glossary_entry(dict(TERMS[0], term="ТЕХНИЧЕСКОЕ ПРОТИВОРЕЧИЕ"))
        assert first["id"] == second["id"]

    async def test_list_terms_filters_by_category(self, session_factory):
        manager = GlossaryManager(session_factory=session_factory)
        await manager.add_many(TERMS)

        rows = await manager.list_terms(category="principle")

        assert [row.term for row in rows] == ["Дробление"]


CASES = [
    {
        "title": "Противоречие 1→3",
        "problem_text": "Требуется улучшить вес, но ухудшается длина.",
        "solution_text": "Рекомендуемые приёмы: 15, 8, 29, 34.",
        "methods": "contradiction_matrix,principles_40",
        "industry": "geometry",
    },
    {
        "title": "Стандарт 1.1.1",
        "problem_text": "Два объекта не взаимодействуют.",
        "solution_text": "Ввести недостающее поле или вещество.",
        "methods": ["standards", "su_field"],
        "industry": "standards",
    },
]


class TestSolutionCaseManager:
    async def test_insert_then_skip_duplicates(self, session_factory):
        manager = SolutionCaseManager(session_factory=session_factory)

        first = await manager.add_many(CASES)
        assert first.inserted == 2
        assert await manager.count() == 2

        second = await manager.add_many(CASES)
        assert second.inserted == 0
        assert second.skipped == 2
        assert await manager.count() == 2

    async def test_methods_list_is_joined(self, session_factory):
        manager = SolutionCaseManager(session_factory=session_factory)
        await manager.add_many(CASES)

        rows = await manager.list_cases(industry="standards")

        assert rows[0].methods == "standards,su_field"

    async def test_invalid_case_is_counted(self, session_factory):
        manager = SolutionCaseManager(session_factory=session_factory)

        stats = await manager.add_many(
            [{"title": "x", "problem_text": "short", "solution_text": "x"}]
        )

        assert stats.inserted == 0
        assert stats.invalid == 1

    def test_prepare_rejects_empty_solution(self):
        row = dict(CASES[0], solution_text="")
        assert prepare_case_entry(row) is None

    async def test_list_cases_is_sorted(self, session_factory):
        manager = SolutionCaseManager(session_factory=session_factory)
        await manager.add_many(CASES)

        rows = await manager.list_cases()

        assert [row.title for row in rows] == sorted(row.title for row in rows)

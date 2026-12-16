# tests/unit/test_models.py
"""
Юнит-тесты моделей backend.db.models.

Используется SQLite in-memory: Postgres не нужен. Каждый тест получает
свежий движок и удаляет его после себя, поэтому тесты изолированы.
"""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.db.models import (
    Base,
    SolutionCache,
    SolutionCaseDB,
    TrizTermDB,
    UncertainSolution,
    User,
)


@pytest.fixture
async def engine():
    """Один свежий in-memory движок на тест."""
    e = create_async_engine("sqlite+aiosqlite:///:memory:")
    yield e
    await e.dispose()


@pytest.fixture
async def session(engine):
    """Создаёт все таблицы и отдаёт сессию."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async_session = async_sessionmaker(engine, expire_on_commit=False)
    async with async_session() as s:
        yield s


class TestTablesCreated:
    """Проверка, что схема содержит нужные таблицы и индексы."""

    def test_all_tables(self):
        expected = {
            "triz_terms",
            "solution_cases",
            "uncertain_solutions",
            "solution_cache",
            "users",
            "query_history",
            "translation_memory",
            "translation_glossary",
            "translation_uncertain",
            "translation_history",
        }
        assert set(Base.metadata.tables.keys()) == expected

    def test_terms_has_category_index(self):
        idx_names = {i.name for i in TrizTermDB.__table__.indexes}
        assert "ix_terms_category" in idx_names

    def test_cases_has_industry_index(self):
        idx_names = {i.name for i in SolutionCaseDB.__table__.indexes}
        assert "ix_cases_industry" in idx_names

    def test_cache_has_eval_mode_index(self):
        idx_names = {i.name for i in SolutionCache.__table__.indexes}
        assert "ix_cache_eval_mode" in idx_names

    def test_uncertain_has_status_index(self):
        idx_names = {i.name for i in UncertainSolution.__table__.indexes}
        assert "ix_uncertain_status_created_at" in idx_names


class TestUserDefaults:
    """Значения по умолчанию у пользователя."""

    async def test_user_insert(self, session):
        u = User(
            id=str(uuid.uuid4()),
            email="a@b.com",
            username="alice",
            hashed_password="hash",
        )
        session.add(u)
        await session.commit()

        found = (
            await session.execute(select(User).where(User.email == "a@b.com"))
        ).scalar_one()
        assert found.username == "alice"
        assert found.role == "user"
        assert found.is_active is True


class TestSolutionCaseRoundTrip:
    """Чтение и запись кейса решения."""

    async def test_insert_and_select(self, session):
        case = SolutionCaseDB(
            id="mechanical|abcdef",
            title="Упрочнить кронштейн без роста массы",
            problem_text="Кронштейн гнётся под нагрузкой.",
            solution_text="Разделить нагрузку на два наклонных ребра.",
            methods="principles_40,ifr",
            industry="mechanical",
        )
        session.add(case)
        await session.commit()

        found = (
            await session.execute(
                select(SolutionCaseDB).where(SolutionCaseDB.id == "mechanical|abcdef")
            )
        ).scalar_one()
        assert found.title.startswith("Упрочнить")
        assert "principles_40" in found.methods

    async def test_deterministic_id_is_primary_key(self, session):
        """Две вставки с одинаковым id — вторая падает на PK-конфликте."""
        first = SolutionCaseDB(
            id="mechanical|same",
            title="Кейс",
            problem_text="Проблема",
            solution_text="Решение",
        )
        session.add(first)
        await session.commit()

        second = SolutionCaseDB(
            id="mechanical|same",
            title="Другой кейс",
            problem_text="Другая проблема",
            solution_text="Другое решение",
        )
        session.add(second)
        with pytest.raises(Exception):  # IntegrityError
            await session.commit()
        await session.rollback()


class TestCacheSentinel:
    """Кэш: сентинелы вместо NULL и уникальность ключа."""

    async def test_cache_defaults_to_unknown(self, session):
        c = SolutionCache(
            task_text="Снизить трение в узле",
            desired_result="Трение меньше без смазки",
            solution="Применить газовую смазку.",
        )
        session.add(c)
        await session.commit()

        found = (
            await session.execute(
                select(SolutionCache).where(
                    SolutionCache.task_text == "Снизить трение в узле"
                )
            )
        ).scalar_one()
        assert found.engine_used == "unknown"
        assert found.eval_mode == "unknown"
        assert found.model_used == "unknown"
        assert found.hits == 1

    async def test_duplicate_cache_key_rejected(self, session):
        kwargs = dict(
            task_text="Снизить трение в узле",
            desired_result="Трение меньше без смазки",
            solution="Применить газовую смазку.",
            engine_used="ollama",
            eval_mode="full",
            model_used="qwen2.5:7b",
        )
        session.add(SolutionCache(**kwargs))
        await session.commit()

        session.add(SolutionCache(**kwargs))
        with pytest.raises(Exception):  # IntegrityError on UNIQUE
            await session.commit()
        await session.rollback()

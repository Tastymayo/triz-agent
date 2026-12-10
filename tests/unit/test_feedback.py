# tests/unit/test_feedback.py
"""Прямое сохранение экспертных кейсов (``FeedbackHandler``)."""

import asyncio
from dataclasses import dataclass

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.data.knowledge_manager import KnowledgeManager
from backend.db.models import Base, SolutionCaseDB
from backend.hitl import feedback
from backend.hitl.feedback import FeedbackHandler

TASK = "Уменьшить массу кронштейна без потери прочности"
SOLUTION = "Сделали кронштейн переменного сечения с рёбрами."
DESIRED = "прочность та же"


class FakeVectorIndex:
    def add_entries(self, entries):
        return None


@dataclass
class Env:
    factory: object


@pytest.fixture
def env(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'feedback.db'}",
        poolclass=NullPool,
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _create_schema():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_create_schema())

    manager = KnowledgeManager(
        session_factory=factory,
        vector_index_factory=FakeVectorIndex,
    )

    original_factory = feedback.AsyncSessionLocal
    original_manager = feedback.knowledge_manager
    feedback.AsyncSessionLocal = factory
    feedback.knowledge_manager = manager
    try:
        yield Env(factory=factory)
    finally:
        feedback.AsyncSessionLocal = original_factory
        feedback.knowledge_manager = original_manager
        asyncio.run(engine.dispose())


async def _count(env):
    async with env.factory() as session:
        return await session.scalar(select(func.count()).select_from(SolutionCaseDB))


class TestSaveCorrection:
    async def test_new_correction_is_saved(self, env):
        result = await FeedbackHandler.save_correction(
            task_text=TASK,
            desired_result=DESIRED,
            corrected_solution=SOLUTION,
            methods=["ifr", "resource_analysis"],
            session_factory=env.factory,
        )

        assert result == {"status": "ok", "message": "Correction saved"}
        assert await _count(env) == 1

        async with env.factory() as session:
            case = (await session.execute(select(SolutionCaseDB))).scalar_one()
        assert case.solution_text == SOLUTION
        assert case.methods == "ifr,resource_analysis"
        assert case.source == "feedback"

    async def test_duplicate_returns_skipped(self, env):
        await FeedbackHandler.save_correction(
            task_text=TASK,
            corrected_solution=SOLUTION,
            session_factory=env.factory,
        )
        result = await FeedbackHandler.save_correction(
            task_text=TASK,
            corrected_solution=SOLUTION,
            session_factory=env.factory,
        )

        assert result == {"status": "skipped", "message": "Entry already exists"}
        assert await _count(env) == 1

    async def test_invalid_methods_are_dropped(self, env):
        await FeedbackHandler.save_correction(
            task_text=TASK,
            corrected_solution=SOLUTION,
            methods=["ifr", "telepathy"],
            session_factory=env.factory,
        )

        async with env.factory() as session:
            case = (await session.execute(select(SolutionCaseDB))).scalar_one()
        assert case.methods == "ifr"

    async def test_industry_is_stored(self, env):
        await FeedbackHandler.save_correction(
            task_text=TASK,
            corrected_solution=SOLUTION,
            industry="mechanical",
            session_factory=env.factory,
        )

        async with env.factory() as session:
            case = (await session.execute(select(SolutionCaseDB))).scalar_one()
        assert case.industry == "mechanical"

    async def test_saved_correction_enqueues_reindex(self, env, enqueued_reindex):
        enqueued_reindex.clear()

        await FeedbackHandler.save_correction(
            task_text=TASK,
            corrected_solution=SOLUTION,
            session_factory=env.factory,
        )

        assert enqueued_reindex == [True]

    async def test_duplicate_does_not_enqueue(self, env, enqueued_reindex):
        await FeedbackHandler.save_correction(
            task_text=TASK,
            corrected_solution=SOLUTION,
            session_factory=env.factory,
        )
        enqueued_reindex.clear()

        await FeedbackHandler.save_correction(
            task_text=TASK,
            corrected_solution=SOLUTION,
            session_factory=env.factory,
        )

        assert enqueued_reindex == []

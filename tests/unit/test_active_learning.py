# tests/unit/test_active_learning.py
"""Очередь HITL: дедупликация, подтверждение, отклонение, атомарность."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.core.exceptions import UncertainExampleNotFoundError
from backend.core.models import KIND_CASE
from backend.data.knowledge_manager import KnowledgeManager
from backend.db.models import Base, SolutionCaseDB, UncertainSolution
from backend.hitl import active_learning
from backend.hitl.active_learning import ActiveLearningManager

TASK = "Снизить вибрацию насоса без роста стоимости"
DESIRED = "вибрация в норме"
SOLUTION = "Изменили собственную частоту рамы, добавили демпфер из отходов."
CORRECTED = "Добавили динамический гаситель колебаний на раму насоса."


class FakeVectorIndex:
    def add_entries(self, entries):
        return None


@dataclass
class Env:
    factory: object
    manager: KnowledgeManager


@pytest.fixture
def env(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'hitl.db'}",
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

    original_factory = active_learning.AsyncSessionLocal
    original_manager = active_learning.knowledge_manager
    active_learning.AsyncSessionLocal = factory
    active_learning.knowledge_manager = manager
    try:
        yield Env(factory=factory, manager=manager)
    finally:
        active_learning.AsyncSessionLocal = original_factory
        active_learning.knowledge_manager = original_manager
        asyncio.run(engine.dispose())


async def _add(env, **overrides):
    params = dict(
        task_text=TASK,
        desired_result=DESIRED,
        proposed_solution=SOLUTION,
        project_name="project-x",
        recommended_methods=["ifr", "resource_analysis"],
        critic_score=5.5,
        validation_passed=True,
    )
    params.update(overrides)
    return await ActiveLearningManager.add_uncertain_example(
        session_factory=env.factory, **params
    )


async def _status(env, example_id):
    async with env.factory() as session:
        return (
            await session.execute(
                select(UncertainSolution).where(UncertainSolution.id == example_id)
            )
        ).scalar_one()


class TestAdd:
    async def test_creates_pending_row(self, env):
        example_id = await _add(env)
        row = await _status(env, example_id)
        assert row.status == "pending"
        assert row.task_text == TASK
        assert row.recommended_methods == "ifr,resource_analysis"
        assert row.critic_score == 5.5
        assert row.validation_passed is True

    async def test_duplicate_pending_returns_same_id(self, env):
        first = await _add(env)
        second = await _add(env, proposed_solution="Другое решение")
        assert first == second

        async with env.factory() as session:
            total = await session.scalar(
                select(func.count()).select_from(UncertainSolution)
            )
        assert total == 1

    async def test_invalid_methods_are_dropped(self, env):
        example_id = await _add(env, recommended_methods=["ifr", "telepathy", "ariz"])
        row = await _status(env, example_id)
        assert row.recommended_methods == "ifr,ariz"

    async def test_new_pending_after_confirmation(self, env):
        first = await _add(env)
        await ActiveLearningManager.confirm_correction(
            first, CORRECTED, session_factory=env.factory
        )

        second = await _add(env, proposed_solution="Новая попытка")
        assert second != first

        async with env.factory() as session:
            total = await session.scalar(
                select(func.count()).select_from(UncertainSolution)
            )
        assert total == 2


class TestPendingList:
    async def test_only_pending_sorted_desc(self, env):
        first = await _add(env, task_text="Первая задача")
        second = await _add(env, task_text="Вторая задача")
        rejected = await _add(env, task_text="Третья задача")
        await ActiveLearningManager.reject_example(
            rejected, session_factory=env.factory
        )

        async with env.factory() as session:
            await session.execute(
                update(UncertainSolution)
                .where(UncertainSolution.id == first)
                .values(created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
            )
            await session.execute(
                update(UncertainSolution)
                .where(UncertainSolution.id == second)
                .values(created_at=datetime(2026, 1, 2, tzinfo=timezone.utc))
            )
            await session.commit()

        examples = await ActiveLearningManager.get_pending_examples(
            session_factory=env.factory
        )
        assert [item["id"] for item in examples] == [second, first]

    async def test_project_filter_and_limit(self, env):
        await _add(env, task_text="Задача A", project_name="alpha")
        await _add(env, task_text="Задача B", project_name="beta")

        alpha = await ActiveLearningManager.get_pending_examples(
            project_name="alpha", session_factory=env.factory
        )
        assert [item["task_text"] for item in alpha] == ["Задача A"]

        limited = await ActiveLearningManager.get_pending_examples(
            limit=1, session_factory=env.factory
        )
        assert len(limited) == 1

    async def test_count_pending(self, env):
        await _add(env, task_text="Задача A")
        await _add(env, task_text="Задача B")
        assert (
            await ActiveLearningManager.count_pending(session_factory=env.factory) == 2
        )

    async def test_to_dict_fields(self, env):
        example_id = await _add(env)
        examples = await ActiveLearningManager.get_pending_examples(
            session_factory=env.factory
        )
        item = examples[0]
        assert item["id"] == example_id
        assert item["project_name"] == "project-x"
        assert item["recommended_methods"] == ["ifr", "resource_analysis"]
        assert item["status"] == "pending"
        assert item["created_at"]


class TestConfirm:
    async def test_confirm_creates_case_and_updates_status(self, env):
        example_id = await _add(env)

        inserted = await ActiveLearningManager.confirm_correction(
            example_id, CORRECTED, session_factory=env.factory
        )

        assert inserted is True
        row = await _status(env, example_id)
        assert row.status == "confirmed"
        assert row.corrected_solution == CORRECTED
        assert row.confirmed_at is not None

        async with env.factory() as session:
            case = (await session.execute(select(SolutionCaseDB))).scalar_one()
        assert case.title == TASK
        assert case.problem_text == f"{TASK}\nЖелаемый результат: {DESIRED}"
        assert case.solution_text == CORRECTED
        assert case.methods == "ifr,resource_analysis"
        assert case.source == "hitl"

    async def test_confirm_existing_case_returns_false(self, env):
        from backend.core.models import KnowledgeEntry

        await env.manager.add_many(
            [
                KnowledgeEntry(
                    id=None,
                    kind=KIND_CASE,
                    title=TASK,
                    text=f"{TASK}\nЖелаемый результат: {DESIRED}",
                    solution=CORRECTED,
                    industry="general",
                )
            ]
        )
        example_id = await _add(env)

        inserted = await ActiveLearningManager.confirm_correction(
            example_id, CORRECTED, session_factory=env.factory
        )

        assert inserted is False
        assert (await _status(env, example_id)).status == "confirmed"

        async with env.factory() as session:
            total = await session.scalar(
                select(func.count()).select_from(SolutionCaseDB)
            )
        assert total == 1

    async def test_unknown_id_raises(self, env):
        with pytest.raises(UncertainExampleNotFoundError):
            await ActiveLearningManager.confirm_correction(
                "missing", CORRECTED, session_factory=env.factory
            )

    async def test_already_confirmed_raises(self, env):
        example_id = await _add(env)
        await ActiveLearningManager.confirm_correction(
            example_id, CORRECTED, session_factory=env.factory
        )

        with pytest.raises(UncertainExampleNotFoundError):
            await ActiveLearningManager.confirm_correction(
                example_id, "Ещё раз", session_factory=env.factory
            )

    async def test_atomicity_on_commit_failure(self, env, monkeypatch):
        example_id = await _add(env)

        original_commit = AsyncSession.commit

        async def failing_commit(self):
            raise RuntimeError("simulated failure")

        monkeypatch.setattr(AsyncSession, "commit", failing_commit)
        try:
            with pytest.raises(RuntimeError):
                await ActiveLearningManager.confirm_correction(
                    example_id, CORRECTED, session_factory=env.factory
                )
        finally:
            monkeypatch.setattr(AsyncSession, "commit", original_commit)

        async with env.factory() as session:
            case_count = await session.scalar(
                select(func.count()).select_from(SolutionCaseDB)
            )
            row = (
                await session.execute(
                    select(UncertainSolution).where(UncertainSolution.id == example_id)
                )
            ).scalar_one()

        assert case_count == 0
        assert row.status == "pending"
        assert row.corrected_solution is None


class TestReindexHook:
    async def test_confirm_enqueues_reindex(self, env, enqueued_reindex):
        example_id = await _add(env)
        enqueued_reindex.clear()

        await ActiveLearningManager.confirm_correction(
            example_id, CORRECTED, session_factory=env.factory
        )

        assert enqueued_reindex == [True]

    async def test_existing_case_does_not_enqueue(self, env, enqueued_reindex):
        from backend.core.models import KnowledgeEntry

        await env.manager.add_many(
            [
                KnowledgeEntry(
                    id=None,
                    kind=KIND_CASE,
                    title=TASK,
                    text=f"{TASK}\nЖелаемый результат: {DESIRED}",
                    solution=CORRECTED,
                    industry="general",
                )
            ]
        )
        example_id = await _add(env)
        enqueued_reindex.clear()

        await ActiveLearningManager.confirm_correction(
            example_id, CORRECTED, session_factory=env.factory
        )

        assert enqueued_reindex == []

    async def test_reject_does_not_enqueue(self, env, enqueued_reindex):
        example_id = await _add(env)
        enqueued_reindex.clear()

        await ActiveLearningManager.reject_example(
            example_id, session_factory=env.factory
        )

        assert enqueued_reindex == []


class TestRejectAndStats:
    async def test_reject_marks_status_without_case(self, env):
        example_id = await _add(env)

        assert await ActiveLearningManager.reject_example(
            example_id, session_factory=env.factory
        )

        assert (await _status(env, example_id)).status == "rejected"
        async with env.factory() as session:
            total = await session.scalar(
                select(func.count()).select_from(SolutionCaseDB)
            )
        assert total == 0

    async def test_reject_unknown_raises(self, env):
        with pytest.raises(UncertainExampleNotFoundError):
            await ActiveLearningManager.reject_example(
                "missing", session_factory=env.factory
            )

    async def test_stats_empty(self, env):
        assert await ActiveLearningManager.get_stats(session_factory=env.factory) == {
            "pending": 0,
            "confirmed": 0,
            "rejected": 0,
        }

    async def test_stats_counts_all_statuses(self, env):
        pending = await _add(env, task_text="Pending")
        confirmed = await _add(env, task_text="Confirmed")
        rejected = await _add(env, task_text="Rejected")

        await ActiveLearningManager.confirm_correction(
            confirmed, CORRECTED, session_factory=env.factory
        )
        await ActiveLearningManager.reject_example(
            rejected, session_factory=env.factory
        )

        stats = await ActiveLearningManager.get_stats(session_factory=env.factory)
        assert stats == {"pending": 1, "confirmed": 1, "rejected": 1}
        assert pending

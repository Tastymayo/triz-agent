# tests/unit/test_tasks.py
"""Фоновые задачи Celery (eager-режим, без Redis)."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from celery.exceptions import Retry
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.db.models import Base, SolutionCache
from backend.worker import tasks
from backend.worker.celery_app import celery_app


@pytest.fixture(autouse=True)
def eager_mode():
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True
    try:
        yield
    finally:
        celery_app.conf.task_always_eager = False
        celery_app.conf.task_eager_propagates = False
        tasks.close_worker_loop()


class FakeIndexTask:
    """Подмена ``index_knowledge``: считает постановки, не ходит в Redis."""

    def __init__(self):
        self.calls = 0

    def delay(self):
        self.calls += 1


class TestIndexKnowledge:
    def test_returns_success(self, monkeypatch):
        calls = []

        async def fake_load():
            calls.append(True)

        monkeypatch.setattr(tasks.knowledge_manager, "load_all_into_cache", fake_load)

        result = tasks.index_knowledge.apply().get()

        assert result == {"status": "success", "message": "Knowledge indexed"}
        assert calls == [True]

    def test_retries_on_failure(self, monkeypatch):
        async def failing_load():
            raise RuntimeError("qdrant is down")

        monkeypatch.setattr(
            tasks.knowledge_manager, "load_all_into_cache", failing_load
        )

        with pytest.raises(Retry):
            tasks.index_knowledge.apply()


class TestBatchSolve:
    def test_solves_every_task(self, monkeypatch):
        async def fake_solution(task_text, *args, **kwargs):
            return True, {"solution": f"done: {task_text}"}

        monkeypatch.setattr(tasks, "safe_perform_solution", fake_solution)

        result = tasks.batch_solve.apply(
            args=[["задача 1", "задача 2", "задача 3"]]
        ).get()

        assert [item["solution"] for item in result] == [
            "done: задача 1",
            "done: задача 2",
            "done: задача 3",
        ]

    def test_limits_concurrency_to_four(self, monkeypatch):
        state = {"active": 0, "max": 0}

        async def fake_solution(task_text, *args, **kwargs):
            state["active"] += 1
            state["max"] = max(state["max"], state["active"])
            await asyncio.sleep(0.02)
            state["active"] -= 1
            return True, {"solution": task_text}

        monkeypatch.setattr(tasks, "safe_perform_solution", fake_solution)

        tasks.batch_solve.apply(args=[["a", "b", "c", "d", "e", "f"]]).get()

        assert state["max"] == tasks._MAX_CONCURRENT_SOLUTIONS

    def test_returns_partial_results(self, monkeypatch):
        async def fake_solution(task_text, *args, **kwargs):
            ok = task_text != "bad"
            return ok, {"solution": "" if not ok else task_text}

        monkeypatch.setattr(tasks, "safe_perform_solution", fake_solution)

        result = tasks.batch_solve.apply(args=[["good", "bad"]]).get()

        assert len(result) == 2
        assert result[0]["solution"] == "good"
        assert result[1]["solution"] == ""


class TestEvaluationTask:
    def test_returns_metrics(self):
        result = tasks.run_evaluation_async.apply(
            args=[["насос и рама"], ["насос и рама"]]
        ).get()

        assert result["total"] == 1
        assert result["token_f1"] == 1.0

    def test_length_mismatch_raises(self):
        with pytest.raises(ValueError):
            tasks.run_evaluation_async.apply(args=[["a"], ["b", "c"]]).get()


class TestClearOldCache:
    def test_deletes_only_old_rows(self, tmp_path, monkeypatch):
        engine = create_async_engine(
            f"sqlite+aiosqlite:///{tmp_path / 'cache.db'}",
            poolclass=NullPool,
        )
        factory = async_sessionmaker(engine, expire_on_commit=False)

        async def _prepare():
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with factory() as session:
                now = datetime.now(timezone.utc)
                session.add(
                    SolutionCache(
                        task_text="old",
                        desired_result="",
                        solution="s",
                        created_at=now - timedelta(days=40),
                    )
                )
                session.add(
                    SolutionCache(
                        task_text="new",
                        desired_result="",
                        solution="s",
                        created_at=now,
                    )
                )
                await session.commit()

        asyncio.run(_prepare())
        monkeypatch.setattr(tasks, "AsyncSessionLocal", factory)

        try:
            result = tasks.clear_old_cache.apply(args=[30]).get()

            assert result == {"deleted": 1}

            async def _count_old():
                async with factory() as session:
                    return await session.scalar(
                        select(func.count())
                        .select_from(SolutionCache)
                        .where(SolutionCache.task_text == "old")
                    )

            assert asyncio.run(_count_old()) == 0
        finally:
            asyncio.run(engine.dispose())


class TestBulkImport:
    def test_terms_are_added_and_reindexed(self, monkeypatch):
        added_calls = []

        async def fake_add_many(entries):
            added_calls.append(list(entries))
            return 2

        monkeypatch.setattr(tasks.knowledge_manager, "add_many", fake_add_many)
        fake_index = FakeIndexTask()
        monkeypatch.setattr(tasks, "index_knowledge", fake_index)

        result = tasks.add_terms_bulk.apply(
            args=[
                [
                    {
                        "term": "ИКР",
                        "definition": "Идеальный конечный результат",
                        "category": "core",
                    },
                    {
                        "term": "Ресурс",
                        "definition": "Всё, что можно использовать бесплатно",
                        "category": "core",
                    },
                    {"term": "x", "definition": "y"},
                ]
            ]
        ).get()

        assert result == {"added": 2, "invalid": 1, "total": 3}
        assert len(added_calls[0]) == 2
        assert fake_index.calls == 1

    def test_cases_are_added_and_reindexed(self, monkeypatch):
        async def fake_add_many(entries):
            return len(list(entries))

        monkeypatch.setattr(tasks.knowledge_manager, "add_many", fake_add_many)
        fake_index = FakeIndexTask()
        monkeypatch.setattr(tasks, "index_knowledge", fake_index)

        result = tasks.add_cases_bulk.apply(
            args=[
                [
                    {
                        "title": "Вибрация насоса",
                        "problem_text": "Насос вибрирует и разрушает раму",
                        "solution_text": "Добавили динамический гаситель",
                        "methods": ["ifr"],
                        "industry": "mechanical",
                    }
                ]
            ]
        ).get()

        assert result["added"] == 1
        assert fake_index.calls == 1

    def test_no_reindex_for_duplicates(self, monkeypatch):
        async def fake_add_many(entries):
            return 0

        monkeypatch.setattr(tasks.knowledge_manager, "add_many", fake_add_many)
        fake_index = FakeIndexTask()
        monkeypatch.setattr(tasks, "index_knowledge", fake_index)

        result = tasks.add_cases_bulk.apply(
            args=[
                [
                    {
                        "title": "Дубль",
                        "problem_text": "Задача уже есть в базе знаний",
                        "solution_text": "Решение уже есть",
                    }
                ]
            ]
        ).get()

        assert result["added"] == 0
        assert fake_index.calls == 0

# tests/unit/test_cache.py
"""Тесты постоянного кэша решений (``SolutionCacheManager``)."""

import asyncio

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.data.cache import SolutionCacheManager
from backend.db.models import Base


@pytest.fixture
def cache(tmp_path):
    db_path = tmp_path / "cache.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path.as_posix()}",
        poolclass=NullPool,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _create_schema():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_create_schema())
    manager = SolutionCacheManager(session_factory=session_factory)
    try:
        yield manager
    finally:
        asyncio.run(engine.dispose())


TASK = "Повысить прочность кронштейна без роста массы"


class TestSaveAndGet:
    async def test_round_trip(self, cache):
        await cache.save_cache(
            TASK,
            "Решение через ресурсный анализ",
            desired_result="масса прежняя",
            model_used="qwen2.5:7b",
            engine="ollama",
            eval_mode="full",
            recommended_methods=["resource_analysis", "ifr"],
        )

        hit = await cache.get_cached(
            TASK,
            "масса прежняя",
            engine="ollama",
            eval_mode="full",
            model="qwen2.5:7b",
        )

        assert hit is not None
        assert hit.solution == "Решение через ресурсный анализ"
        assert hit.engine_used == "ollama"
        assert hit.model_used == "qwen2.5:7b"
        assert hit.recommended_methods == ["resource_analysis", "ifr"]

    async def test_second_save_is_noop(self, cache):
        kwargs = dict(
            desired_result="",
            model_used="qwen2.5:7b",
            engine="ollama",
            eval_mode="full",
        )
        await cache.save_cache(TASK, "первое", **kwargs)
        await cache.save_cache(TASK, "второе", **kwargs)

        hit = await cache.get_cached(
            TASK, engine="ollama", eval_mode="full", model="qwen2.5:7b"
        )
        assert hit is not None
        assert hit.solution == "первое"

    async def test_different_eval_mode_is_miss(self, cache):
        await cache.save_cache(
            TASK,
            "решение",
            model_used="qwen2.5:7b",
            engine="ollama",
            eval_mode="baseline",
        )
        hit = await cache.get_cached(
            TASK, engine="ollama", eval_mode="full", model="qwen2.5:7b"
        )
        assert hit is None

    async def test_different_desired_result_is_miss(self, cache):
        await cache.save_cache(
            TASK,
            "решение",
            desired_result="масса прежняя",
            model_used="qwen2.5:7b",
            engine="ollama",
            eval_mode="full",
        )
        hit = await cache.get_cached(
            TASK,
            "дешевле в 2 раза",
            engine="ollama",
            eval_mode="full",
            model="qwen2.5:7b",
        )
        assert hit is None

    async def test_unknown_sentinel_for_missing_fields(self, cache):
        await cache.save_cache(TASK, "решение")
        hit = await cache.get_cached(TASK)
        assert hit is not None
        assert hit.engine_used == "unknown"
        assert hit.model_used == "unknown"


class TestHitsAndClear:
    async def test_hits_are_counted(self, cache):
        await cache.save_cache(
            TASK,
            "решение",
            model_used="qwen2.5:7b",
            engine="ollama",
            eval_mode="full",
        )
        for _ in range(3):
            await cache.get_cached(
                TASK, engine="ollama", eval_mode="full", model="qwen2.5:7b"
            )

        from sqlalchemy import select

        from backend.db.models import SolutionCache

        session_factory = cache._session_factory
        async with session_factory() as session:
            entry = (await session.execute(select(SolutionCache))).scalar_one()
            # hits создаётся со значением 1 (решение записано = одно
            # использование), дальше +1 за каждое попадание.
            assert entry.hits == 4

    async def test_clear_by_mode(self, cache):
        for mode in ("baseline", "full"):
            await cache.save_cache(
                TASK,
                f"решение-{mode}",
                model_used="qwen2.5:7b",
                engine="ollama",
                eval_mode=mode,
            )

        deleted = await cache.clear_cache(eval_mode="baseline")
        assert deleted == 1

        assert (
            await cache.get_cached(TASK, engine="ollama", eval_mode="baseline") is None
        )
        assert (
            await cache.get_cached(TASK, engine="ollama", eval_mode="full") is not None
        )

    async def test_clear_all(self, cache):
        await cache.save_cache(TASK, "a", eval_mode="full")
        await cache.save_cache("другая задача", "b", eval_mode="full")

        assert await cache.clear_cache() == 2
        assert await cache.get_cached(TASK, eval_mode="full") is None

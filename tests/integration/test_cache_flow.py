# tests/integration/test_cache_flow.py
"""Сквозной тест «пайплайн ↔ кэш» на реальной SQLite.

Первая задача решается через LLM (заглушка), вторая с тем же ключом
должна вернуться из кэша без вызова модели.
"""

import asyncio

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.data.cache import SolutionCacheManager
from backend.db.models import Base
from backend.services import pipeline

TASK = "Уменьшить массу корпуса без потери жёсткости"
DESIRED = "жёсткость та же"
SOLUTION = (
    "Техническое противоречие: тоньше стенка — меньше жёсткость. "
    "ИКР: корпус сам воспринимает нагрузку. Применяем принцип "
    "объединения и ресурсный анализ: рёбра из отходов листа."
)


@pytest.fixture
def cache(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'flow.db'}",
        poolclass=NullPool,
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _create_schema():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_create_schema())
    try:
        yield SolutionCacheManager(session_factory=factory)
    finally:
        asyncio.run(engine.dispose())


class FakeKnowledgeManager:
    async def search_terms(self, query, top_n=5):
        return []


@pytest.fixture
def patched(cache, monkeypatch):
    calls = []

    async def fake_generate(prompt, engine_used, model_name, temperature=0.3):
        calls.append(model_name)
        return SOLUTION

    async def fake_hybrid(query, kind=None, top_n=5):
        return []

    async def fake_get_engine(requested, hf_model=None):
        return "ollama"

    monkeypatch.setattr(pipeline, "cache_manager", cache)
    monkeypatch.setattr(pipeline, "knowledge_manager", FakeKnowledgeManager())
    monkeypatch.setattr(pipeline, "hybrid_search", fake_hybrid)
    monkeypatch.setattr(pipeline, "recommend_methods", lambda *a, **k: ["ifr"])
    monkeypatch.setattr(pipeline, "_generate", fake_generate)
    monkeypatch.setattr(pipeline.engine_manager, "get_engine", fake_get_engine)
    return calls


class TestCacheFlow:
    async def test_second_call_hits_cache(self, patched, cache):
        first = await pipeline.perform_solution(
            TASK, DESIRED, eval_mode="rag", domain="general"
        )
        assert first["cached"] is False
        assert len(patched) == 1

        second = await pipeline.perform_solution(
            TASK, DESIRED, eval_mode="rag", domain="general"
        )
        assert second["cached"] is True
        assert second["solution"] == first["solution"]
        assert second["recommended_methods"] == ["ifr"]
        # Модель повторно не вызывалась.
        assert len(patched) == 1

    async def test_different_mode_is_separate_cache_entry(self, patched, cache):
        await pipeline.perform_solution(
            TASK, DESIRED, eval_mode="rag", domain="general"
        )
        await pipeline.perform_solution(
            TASK, DESIRED, eval_mode="baseline", domain="general"
        )
        # baseline дал другой промпт, но модель вызвана второй раз.
        assert len(patched) == 2

    async def test_clear_cache_forces_regeneration(self, patched, cache):
        await pipeline.perform_solution(
            TASK, DESIRED, eval_mode="rag", domain="general"
        )
        await cache.clear_cache()

        again = await pipeline.perform_solution(
            TASK, DESIRED, eval_mode="rag", domain="general"
        )
        assert again["cached"] is False
        assert len(patched) == 2

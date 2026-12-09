# tests/unit/test_engine_manager.py
"""Runtime-выбор Ollama / HuggingFace с TTL-кэшем."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend.core.exceptions import EngineUnavailableError
from backend.data import engine_manager as module
from backend.data.engine_manager import EngineManager


def make_settings(fallback=True):
    return SimpleNamespace(
        ollama_url="http://localhost:11434/api/generate",
        FALLBACK_TO_HF_ON_ERROR=fallback,
    )


@pytest.fixture
def manager(monkeypatch):
    monkeypatch.setattr(module, "get_settings", lambda: make_settings())
    return EngineManager()


class FakeProbe:
    def __init__(self, status_code=200):
        self.status_code = status_code


class FakeClient:
    def __init__(self, status_code=200, error=None):
        self.status_code = status_code
        self.error = error

    async def get(self, url, timeout=None):
        if self.error:
            raise self.error
        return FakeProbe(self.status_code)


class TestProbe:
    async def test_successful_probe(self, manager, monkeypatch):
        monkeypatch.setattr(module, "get_ollama_client", lambda: FakeClient(200))

        assert await manager.is_ollama_available() is True

    async def test_connection_error_is_unavailable(self, manager, monkeypatch):
        monkeypatch.setattr(
            module,
            "get_ollama_client",
            lambda: FakeClient(error=ConnectionError("down")),
        )

        assert await manager.is_ollama_available() is False

    async def test_result_is_cached(self, manager, monkeypatch):
        calls = []

        class CountingClient(FakeClient):
            async def get(self, url, timeout=None):
                calls.append(url)
                return await super().get(url, timeout=timeout)

        monkeypatch.setattr(module, "get_ollama_client", lambda: CountingClient(200))

        await manager.is_ollama_available()
        await manager.is_ollama_available()

        assert len(calls) == 1

    async def test_cache_expires_after_ttl(self, manager, monkeypatch):
        calls = []

        class CountingClient(FakeClient):
            async def get(self, url, timeout=None):
                calls.append(url)
                return await super().get(url, timeout=timeout)

        monkeypatch.setattr(module, "get_ollama_client", lambda: CountingClient(200))
        clock = {"value": 100.0}
        monkeypatch.setattr(module.time, "monotonic", lambda: clock["value"])

        await manager.is_ollama_available()
        clock["value"] += 31.0
        await manager.is_ollama_available()

        assert len(calls) == 2

    def test_invalidate_resets_cache(self, manager):
        manager._ollama_available = True
        manager._cache_time = 123.0

        manager.invalidate()

        assert manager._ollama_available is None
        assert manager._cache_time == 0.0


class TestRouting:
    @pytest.fixture(autouse=True)
    def default_available(self, manager, monkeypatch):
        monkeypatch.setattr(
            manager, "is_ollama_available", AsyncMock(return_value=True)
        )

    async def test_huggingface_with_model(self, manager):
        assert await manager.get_engine("huggingface", "Qwen/Qwen2.5-7B") == (
            "huggingface"
        )

    async def test_huggingface_without_model_uses_ollama(self, manager):
        assert await manager.get_engine("huggingface", "") == "ollama"

    async def test_ollama_available(self, manager):
        assert await manager.get_engine("ollama") == "ollama"

    async def test_auto_prefers_ollama_even_with_hf(self, manager):
        assert await manager.get_engine("auto", "Qwen/Qwen2.5-7B") == "ollama"

    async def test_unknown_engine_behaves_like_auto(self, manager):
        assert await manager.get_engine("google", "Qwen/Qwen2.5-7B") == ("ollama")


class TestFallback:
    async def test_ollama_down_falls_back_to_hf(self, manager, monkeypatch):
        monkeypatch.setattr(
            manager, "is_ollama_available", AsyncMock(return_value=False)
        )

        assert await manager.get_engine("ollama", "Qwen/Qwen2.5-7B") == ("huggingface")

    async def test_auto_down_uses_hf(self, manager, monkeypatch):
        monkeypatch.setattr(
            manager, "is_ollama_available", AsyncMock(return_value=False)
        )

        assert await manager.get_engine("auto", "Qwen/Qwen2.5-7B") == ("huggingface")

    async def test_auto_down_without_hf_stays_ollama(self, manager, monkeypatch):
        monkeypatch.setattr(
            manager, "is_ollama_available", AsyncMock(return_value=False)
        )

        assert await manager.get_engine("auto", "") == "ollama"

    async def test_fallback_disabled_raises(self, monkeypatch):
        monkeypatch.setattr(
            module, "get_settings", lambda: make_settings(fallback=False)
        )
        manager = EngineManager()
        monkeypatch.setattr(
            manager, "is_ollama_available", AsyncMock(return_value=False)
        )

        with pytest.raises(EngineUnavailableError) as exc_info:
            await manager.get_engine("ollama", "Qwen/Qwen2.5-7B")

        assert exc_info.value.status_code == 502
        assert exc_info.value.code == "engine_unavailable"
        assert exc_info.value.context["fallback_enabled"] is False

# tests/unit/test_base_agent.py
"""Юнит-тесты BaseAgent / Agent."""

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend.agents import base
from backend.core.exceptions import ModelNotLoadedError


class DummyAgent(base.Agent):
    hf_model_setting = "HF_CRITIC_MODEL"
    ollama_model_setting = "CRITIC_MODEL"

    async def process(self, state):
        return state


def make_settings(**overrides) -> SimpleNamespace:
    data = {
        "TRIZ_ENGINE": "auto",
        "HF_CRITIC_MODEL": "",
        "CRITIC_MODEL": "qwen2.5:7b",
        "LLM_MODEL": "qwen2.5:7b",
        "ollama_url": "http://localhost:11434/api/generate",
    }
    data.update(overrides)
    return SimpleNamespace(**data)


@pytest.fixture
def patch_settings(monkeypatch):
    def _apply(**overrides) -> SimpleNamespace:
        settings = make_settings(**overrides)
        monkeypatch.setattr(base, "get_settings", lambda: settings)
        return settings

    return _apply


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self):
        return self._payload


class FakeClient:
    def __init__(self, payload=None):
        self.payload = payload or {"response": "ok"}
        self.calls: list[tuple[str, dict]] = []

    async def post(self, url, json):
        self.calls.append((url, json))
        return FakeResponse(self.payload)


class TestBaseAgent:
    def test_process_is_abstract(self):
        assert "process" in base.BaseAgent.__abstractmethods__

    def test_cannot_instantiate_base_agent(self):
        with pytest.raises(TypeError):
            base.BaseAgent()

    def test_last_result_initially_none(self, patch_settings):
        patch_settings()
        assert DummyAgent().get_last_result() is None


class TestResolveEngine:
    def test_auto_prefers_huggingface_when_hf_model_set(self, patch_settings):
        patch_settings(HF_CRITIC_MODEL="Qwen/Qwen2.5-7B-Instruct")
        assert DummyAgent().engine == "huggingface"

    def test_auto_falls_back_to_ollama_without_hf_model(self, patch_settings):
        patch_settings(HF_CRITIC_MODEL="")
        assert DummyAgent().engine == "ollama"

    def test_huggingface_without_hf_model_falls_back(self, patch_settings):
        patch_settings(HF_CRITIC_MODEL="")
        assert DummyAgent(engine="huggingface").engine == "ollama"

    def test_explicit_ollama(self, patch_settings):
        patch_settings(HF_CRITIC_MODEL="Qwen/Qwen2.5-7B-Instruct")
        assert DummyAgent(engine="ollama").engine == "ollama"

    def test_unknown_engine_falls_back_with_warning(self, patch_settings, caplog):
        patch_settings()
        with caplog.at_level(logging.WARNING):
            agent = DummyAgent(engine="google")
        assert agent.engine == "ollama"
        assert "unknown engine" in caplog.text

    def test_never_returns_auto(self, patch_settings):
        patch_settings()
        assert DummyAgent(engine="auto").engine in {"ollama", "huggingface"}


class TestCallLLM:
    async def test_ollama_payload_pins_seed(self, patch_settings, monkeypatch):
        settings = patch_settings(TRIZ_ENGINE="ollama")
        agent = DummyAgent(engine="ollama")
        agent.model_name = "qwen2.5:7b"
        client = FakeClient({"response": "  результат  "})
        monkeypatch.setattr(base, "get_ollama_client", lambda: client)

        result = await agent._call_llm("промпт")

        assert result == "результат"
        assert len(client.calls) == 1
        url, payload = client.calls[0]
        assert url == settings.ollama_url
        assert payload["model"] == "qwen2.5:7b"
        assert payload["options"]["seed"] == 42
        assert payload["options"]["temperature"] == 0.0
        assert payload["stream"] is False

    async def test_huggingface_without_model_raises(self, patch_settings, monkeypatch):
        patch_settings(
            TRIZ_ENGINE="huggingface",
            HF_CRITIC_MODEL="Qwen/Qwen2.5-7B-Instruct",
        )
        monkeypatch.setattr(
            "backend.utils.async_utils.asyncio.sleep", AsyncMock(return_value=None)
        )
        agent = DummyAgent(engine="huggingface")
        agent.hf_llm = None

        with pytest.raises(ModelNotLoadedError):
            await agent._call_llm("промпт")

    async def test_huggingface_delegates_to_wrapper(self, patch_settings):
        patch_settings(
            TRIZ_ENGINE="huggingface",
            HF_CRITIC_MODEL="Qwen/Qwen2.5-7B-Instruct",
        )
        agent = DummyAgent(engine="huggingface")
        wrapper = SimpleNamespace(generate=AsyncMock(return_value="hf ответ"))
        agent.hf_llm = wrapper

        assert await agent._call_llm("промпт") == "hf ответ"
        wrapper.generate.assert_awaited_once()
        kwargs = wrapper.generate.await_args.kwargs
        assert kwargs["seed"] == 42

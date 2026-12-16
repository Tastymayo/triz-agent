# tests/unit/test_llm_client.py
"""Прямой вызов Ollama с retry (без сети)."""

from unittest.mock import AsyncMock

import httpx
import pytest

from backend.utils import llm_client


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self):
        return self._payload


class FakeClient:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    async def post(self, url, json):
        self.calls.append((url, json))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return FakeResponse(outcome)


@pytest.fixture
def no_sleep(monkeypatch):
    sleep = AsyncMock(return_value=None)
    monkeypatch.setattr(llm_client.asyncio, "sleep", sleep)
    return sleep


def use_client(monkeypatch, outcomes):
    client = FakeClient(outcomes)
    monkeypatch.setattr(llm_client, "get_ollama_client", lambda: client)
    return client


class TestSuccess:
    async def test_returns_cleaned_response(self, monkeypatch, no_sleep):
        client = use_client(
            monkeypatch,
            [{"response": '{"solution": "Применить тепловую трубку."}'}],
        )

        result = await llm_client.call_ollama_with_model("prompt", "qwen2.5:7b")

        assert result == "Применить тепловую трубку."
        assert len(client.calls) == 1

    async def test_empty_response_is_not_retried(self, monkeypatch, no_sleep):
        client = use_client(monkeypatch, [{"response": ""}])

        result = await llm_client.call_ollama_with_model("prompt", "qwen2.5:7b")

        assert result == ""
        assert len(client.calls) == 1
        no_sleep.assert_not_awaited()

    async def test_clean_false_keeps_raw(self, monkeypatch, no_sleep):
        use_client(monkeypatch, [{"response": "Решение: текст"}])

        result = await llm_client.call_ollama_with_model(
            "prompt", "qwen2.5:7b", clean=False
        )

        assert result == "Решение: текст"


class TestPayload:
    async def test_strips_ollama_prefix(self, monkeypatch, no_sleep):
        client = use_client(monkeypatch, [{"response": "ok"}])

        await llm_client.call_ollama_with_model("prompt", "ollama/qwen2.5:7b")

        _, payload = client.calls[0]
        assert payload["model"] == "qwen2.5:7b"

    async def test_seed_is_42_by_default(self, monkeypatch, no_sleep):
        client = use_client(monkeypatch, [{"response": "ok"}])

        await llm_client.call_ollama_with_model("prompt", "qwen2.5:7b")

        _, payload = client.calls[0]
        assert payload["options"]["seed"] == 42
        assert payload["stream"] is False

    async def test_seed_none_is_omitted(self, monkeypatch, no_sleep):
        client = use_client(monkeypatch, [{"response": "ok"}])

        await llm_client.call_ollama_with_model("prompt", "qwen2.5:7b", seed=None)

        _, payload = client.calls[0]
        assert "seed" not in payload["options"]

    async def test_explicit_context_and_prediction_limits(self, monkeypatch, no_sleep):
        client = use_client(monkeypatch, [{"response": "ok"}])

        await llm_client.call_ollama_with_model("prompt", "qwen2.5:7b")

        _, payload = client.calls[0]
        assert payload["options"]["num_ctx"] == 8192
        assert payload["options"]["num_predict"] == 2048


class TestRetry:
    async def test_timeout_then_success(self, monkeypatch, no_sleep):
        client = use_client(
            monkeypatch,
            [httpx.TimeoutException("slow"), {"response": "готово"}],
        )

        result = await llm_client.call_ollama_with_model(
            "prompt", "qwen2.5:7b", max_retries=3
        )

        assert result == "готово"
        assert len(client.calls) == 2
        no_sleep.assert_awaited_once_with(5.0)

    async def test_all_attempts_fail(self, monkeypatch, no_sleep):
        use_client(
            monkeypatch,
            [
                httpx.ConnectError("down"),
                httpx.ConnectError("down"),
                httpx.ConnectError("down"),
            ],
        )

        with pytest.raises(httpx.ConnectError):
            await llm_client.call_ollama_with_model(
                "prompt", "qwen2.5:7b", max_retries=3
            )

        assert no_sleep.await_count == 2

    async def test_http_status_error_all_attempts(self, monkeypatch, no_sleep):
        request = httpx.Request("POST", "http://localhost:11434/api/generate")
        response = httpx.Response(500, request=request)
        error = httpx.HTTPStatusError("500", request=request, response=response)
        use_client(monkeypatch, [error, error, error])

        with pytest.raises(httpx.HTTPStatusError):
            await llm_client.call_ollama_with_model(
                "prompt", "qwen2.5:7b", max_retries=3
            )

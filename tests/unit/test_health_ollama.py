# tests/unit/test_health_ollama.py
"""Проверка Ollama в /health и точное сравнение имён моделей."""

from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.api.main import app
from backend.api.routes import health as health_module
from backend.api.routes.health import _ollama_name_matches, check_ollama


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self):
        return self._payload


class FakeClient:
    def __init__(self, payload=None, error=None):
        self.payload = payload or {"models": []}
        self.error = error

    async def get(self, url, timeout=None):
        if self.error:
            raise self.error
        return FakeResponse(self.payload)


class TestOllamaNameMatches:
    def test_exact(self):
        assert _ollama_name_matches("qwen2.5:7b", "qwen2.5:7b") is True

    def test_not_substring(self):
        assert _ollama_name_matches("qwen2.5:7b", "qwen2.5:7b-instruct") is False

    def test_bare_name_and_latest(self):
        assert _ollama_name_matches("qwen2.5", "qwen2.5:latest") is True

    def test_latest_and_bare_name(self):
        assert _ollama_name_matches("qwen2.5:latest", "qwen2.5") is True

    def test_partial_prefix_is_not_a_match(self):
        assert _ollama_name_matches("qwen", "qwen2.5:7b") is False

    def test_prefix_is_stripped_by_check(self, monkeypatch):
        client = FakeClient({"models": [{"name": "qwen2.5:7b"}]})
        monkeypatch.setattr(health_module, "get_ollama_client", lambda: client)

        import asyncio

        ok, error = asyncio.run(
            check_ollama("http://localhost:11434/api/generate", "ollama/qwen2.5:7b")
        )
        assert ok is True
        assert error is None


class TestCheckOllama:
    async def test_model_present(self, monkeypatch):
        client = FakeClient({"models": [{"name": "qwen2.5:7b"}]})
        monkeypatch.setattr(health_module, "get_ollama_client", lambda: client)

        assert await check_ollama("http://x/api/generate", "qwen2.5:7b") == (
            True,
            None,
        )

    async def test_model_missing(self, monkeypatch):
        client = FakeClient({"models": [{"name": "llama3.1:8b"}]})
        monkeypatch.setattr(health_module, "get_ollama_client", lambda: client)

        ok, error = await check_ollama("http://x/api/generate", "qwen2.5:7b")

        assert ok is False
        assert "not found" in error

    async def test_connection_error(self, monkeypatch):
        client = FakeClient(error=httpx.ConnectError("down"))
        monkeypatch.setattr(health_module, "get_ollama_client", lambda: client)

        ok, error = await check_ollama("http://x/api/generate", "qwen2.5:7b")

        assert ok is False
        assert error


class TestHealthEndpoint:
    @pytest.fixture
    def client(self):
        return TestClient(app)

    @pytest.fixture
    def all_checks(self, monkeypatch):
        checks = {
            "check_database": AsyncMock(return_value=(True, None)),
            "check_redis": AsyncMock(return_value=(True, None)),
            "check_qdrant": AsyncMock(return_value=(True, None)),
            "check_ollama": AsyncMock(return_value=(True, None)),
        }
        for name, mock in checks.items():
            monkeypatch.setattr(health_module, name, mock)
        return checks

    def test_all_services_healthy(self, client, all_checks):
        response = client.get("/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert set(data["services"]) == {
            "database",
            "redis",
            "qdrant",
            "ollama",
        }
        assert data["model"]
        assert "known_methods" in data

    def test_any_service_down_returns_503(self, client, monkeypatch, all_checks):
        all_checks["check_redis"].return_value = (False, "redis down")

        response = client.get("/health")

        assert response.status_code == 503
        assert response.json()["status"] == "unhealthy"
        assert response.json()["services"]["redis"]["healthy"] is False

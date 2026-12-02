# tests/unit/test_http_client.py
"""Юнит-тесты per-loop httpx-клиента."""

import asyncio

import pytest

from backend.utils import http_client


@pytest.fixture(autouse=True)
async def cleanup_clients():
    yield
    await http_client.close_ollama_clients()


class TestOllamaClient:
    async def test_same_client_within_loop(self):
        first = http_client.get_ollama_client()
        second = http_client.get_ollama_client()
        assert first is second

    async def test_close_resets_client(self):
        first = http_client.get_ollama_client()
        await http_client.close_ollama_clients()
        second = http_client.get_ollama_client()
        assert first is not second

    async def test_close_is_idempotent(self):
        http_client.get_ollama_client()
        await http_client.close_ollama_clients()
        await http_client.close_ollama_clients()
        # Реестр пуст, повторное закрытие не падает.
        assert len(http_client._clients) == 0

    def test_clients_are_per_loop(self):
        async def get_client():
            return http_client.get_ollama_client()

        first = asyncio.run(get_client())
        second = asyncio.run(get_client())

        assert first is not second
        # Клиенты привязаны к уже закрытым loop'ам — просто чистим реестр,
        # не пытаясь закрыть их в чужом event loop.
        http_client._clients.clear()

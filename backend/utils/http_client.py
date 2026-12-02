# backend/utils/http_client.py
"""
Единый httpx-клиент на каждый event loop.

FastAPI и Celery работают в разных loop'ах; шарить сокеты между ними
нельзя. Поэтому клиент кэшируется по loop'у в WeakKeyDictionary: loop
умирает — клиент освобождается.
"""

import asyncio
import logging
import threading
import weakref

import httpx

logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT = 300.0

_clients: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient]" = (
    weakref.WeakKeyDictionary()
)
_lock = threading.Lock()


def get_ollama_client() -> httpx.AsyncClient:
    """Возвращает ``httpx.AsyncClient``, привязанный к текущему loop'у."""
    loop = asyncio.get_running_loop()
    with _lock:
        client = _clients.get(loop)
        if client is None:
            client = httpx.AsyncClient(timeout=_DEFAULT_TIMEOUT)
            _clients[loop] = client
            logger.debug("Created httpx.AsyncClient for loop id=%s", id(loop))
        return client


async def close_ollama_clients() -> None:
    """Закрывает все клиенты. Идемпотентно: повторный вызов — no-op."""
    with _lock:
        clients = list(_clients.values())
        _clients.clear()
    for client in clients:
        try:
            await client.aclose()
        except Exception as e:  # noqa: BLE001 - shutdown не должен падать
            logger.warning("Error closing httpx.AsyncClient: %s", e)

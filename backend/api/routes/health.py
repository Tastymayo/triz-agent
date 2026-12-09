# backend/api/routes/health.py
"""
Healthcheck endpoints.

/healthz  — liveness-проверка, приложение запустилось.
/health   — readiness: БД, Redis, Qdrant и Ollama (503 при сбое любого).
/methods  — статический каталог методов ТРИЗ.
"""

import asyncio
import logging

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from backend.core.config import get_settings
from backend.core.constants import (
    KNOWN_METHODS,
    METHOD_CATEGORIES,
    METHOD_CATEGORY,
    TRIZ_METHODS,
)
from backend.db.session import async_engine
from backend.utils.http_client import get_ollama_client

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz():
    """
    Liveness-проверка.

    Возвращает 200, если приложение запустилось.
    Используется Docker и системами мониторинга.
    """
    return {"status": "ok"}


@router.get("/health")
async def health(response: Response):
    """
    Readiness-проверка.

    Возвращает HTTP 200, если все зависимости доступны, и 503 иначе,
    чтобы оркестратор (Docker healthcheck, k8s) мог реагировать по
    статус-коду. Тело ответа содержит детали по каждому сервису.
    """
    settings = get_settings()

    db_ok, db_error = await check_database()
    redis_ok, redis_error = await check_redis(settings.REDIS_URL)
    qdrant_ok, qdrant_error = await check_qdrant(settings.qdrant_url)
    ollama_ok, ollama_error = await check_ollama(
        settings.ollama_url, settings.LLM_MODEL
    )

    all_healthy = all((db_ok, redis_ok, qdrant_ok, ollama_ok))
    response.status_code = (
        status.HTTP_200_OK if all_healthy else status.HTTP_503_SERVICE_UNAVAILABLE
    )

    return {
        "status": "healthy" if all_healthy else "unhealthy",
        "project": settings.PROJECT_NAME,
        "model": settings.LLM_MODEL,
        "ensemble_models": settings.ensemble_models_list,
        "debug": settings.DEBUG,
        "known_methods": KNOWN_METHODS,
        "services": {
            "database": {"healthy": db_ok, "error": db_error},
            "redis": {"healthy": redis_ok, "error": redis_error},
            "qdrant": {"healthy": qdrant_ok, "error": qdrant_error},
            "ollama": {"healthy": ollama_ok, "error": ollama_error},
        },
    }


async def check_database() -> tuple[bool, str | None]:
    """Лёгкая проверка БД: SELECT 1 без чтения данных и блокировок."""
    try:
        async with async_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True, None
    except Exception as e:  # noqa: BLE001 - healthcheck не должен падать
        logger.error("Database health check failed: %s", e)
        return False, str(e)


async def check_redis(redis_url: str) -> tuple[bool, str | None]:
    """Проверка Redis через async-клиент, чтобы не блокировать loop."""
    try:
        import redis.asyncio as redis

        client = redis.from_url(redis_url, socket_connect_timeout=3)
        try:
            await client.ping()
        finally:
            await client.aclose()
        return True, None
    except Exception as e:  # noqa: BLE001 - healthcheck не должен падать
        logger.error("Redis health check failed: %s", e)
        return False, str(e)


async def check_qdrant(qdrant_url: str) -> tuple[bool, str | None]:
    """
    Проверка доступности Qdrant.

    ``qdrant-client`` синхронный, поэтому вызов уходит в worker thread:
    иначе сетевой таймаут заблокировал бы event loop. При настроенном
    ``QDRANT_API_KEY`` ключ передаётся, чтобы авторизованный Qdrant
    считался живым.
    """
    settings = get_settings()

    def _check() -> None:
        from qdrant_client import QdrantClient

        client_kwargs = {"url": qdrant_url, "timeout": 3}
        if settings.QDRANT_API_KEY:
            client_kwargs["api_key"] = settings.QDRANT_API_KEY

        client = QdrantClient(**client_kwargs)
        try:
            client.get_collections()
        finally:
            try:
                client.close()
            except Exception:  # noqa: BLE001 - закрытие не критично
                pass

    try:
        await asyncio.to_thread(_check)
        return True, None
    except Exception as e:  # noqa: BLE001 - healthcheck не должен падать
        logger.error("Qdrant health check failed: %s", e)
        return False, str(e)


def _ollama_name_matches(requested: str, available: str) -> bool:
    """
    Точное сравнение имён моделей Ollama.

    Подстрочное сравнение здесь неверно: ``"qwen2.5:7b" in
    "qwen2.5:7b-instruct"`` истинно, и ``/health`` считал бы модель
    доступной, хотя агент вызывает другую. Ollama резолвит имя без
    тега в ``name:latest``, поэтому обе формы считаются равными.

        requested="qwen2.5:7b"  available="qwen2.5:7b"          -> True
        requested="qwen2.5:7b"  available="qwen2.5:7b-instruct" -> False
        requested="qwen2.5"     available="qwen2.5:latest"      -> True
        requested="qwen2.5"     available="qwen2.5"             -> True
        requested="qwen"        available="qwen2.5:7b"          -> False
    """
    if requested == available:
        return True

    if ":" not in requested and available == f"{requested}:latest":
        return True
    if ":" not in available and requested == f"{available}:latest":
        return True

    return False


async def check_ollama(ollama_url: str, model_name: str) -> tuple[bool, str | None]:
    """
    Проверяет, что Ollama жива и нужная модель скачана.

    Использует общий per-loop клиент с таймаутом 5 с на запрос.
    Префикс ``ollama/`` снимается: API возвращает имена без него.
    """
    normalised = model_name.replace("ollama/", "") if model_name else ""
    try:
        tags_url = ollama_url.replace("/api/generate", "/api/tags")
        client = get_ollama_client()
        response = await client.get(tags_url, timeout=5.0)
        response.raise_for_status()
        data = response.json()
        models = [m["name"] for m in data.get("models", [])]
        if not any(_ollama_name_matches(normalised, m) for m in models):
            return False, f"Model '{normalised}' not found"
        return True, None
    except Exception as e:  # noqa: BLE001 - healthcheck не должен падать
        logger.error("Ollama health check failed: %s", e)
        return False, str(e)


@router.get("/methods")
async def methods():
    """
    Возвращает каталог методов ТРИЗ.

    Используется UI для построения справочника и выпадающих списков.
    """
    return {
        "methods": TRIZ_METHODS,
        "categories": METHOD_CATEGORIES,
        "method_categories": METHOD_CATEGORY,
        "known_methods": KNOWN_METHODS,
    }

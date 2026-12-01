# backend/api/routes/health.py
"""
Healthcheck endpoints.

/healthz  — liveness-проверка, приложение запустилось.
/health   — readiness: проверяет доступность БД (503 при сбое).
/methods  — статический каталог методов ТРИЗ.
"""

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

    all_healthy = db_ok
    response.status_code = (
        status.HTTP_200_OK if all_healthy else status.HTTP_503_SERVICE_UNAVAILABLE
    )

    return {
        "status": "healthy" if all_healthy else "unhealthy",
        "project": settings.PROJECT_NAME,
        "debug": settings.DEBUG,
        "services": {
            "database": {"healthy": db_ok, "error": db_error},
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

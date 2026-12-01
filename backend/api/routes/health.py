# backend/api/routes/health.py
"""
Healthcheck endpoints.

/healthz  — простой liveness-проверка, приложение запустилось.
/methods  — статический каталог методов ТРИЗ.
/health   — полная проверка сервисов (появится на этапе 3).
"""

import logging

from fastapi import APIRouter

from backend.core.constants import (
    KNOWN_METHODS,
    METHOD_CATEGORIES,
    METHOD_CATEGORY,
    TRIZ_METHODS,
)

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

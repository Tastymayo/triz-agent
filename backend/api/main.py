# backend/api/main.py
"""
Точка входа FastAPI.

Здесь создаётся приложение, подключаются middleware и роутеры.
Uvicorn запускает объект app по пути backend.api.main:app.

Этап 3: при старте создаются таблицы БД и выполняется идемпотентная
миграция индексов. Полноценный /health с проверкой БД живёт в health.py.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.api.routes import (
    admin,
    auth,
    eval,
    health,
    hitl,
    history,
    solve,
    translate,
)
from backend.core.config import get_settings
from backend.core.exceptions import TRIZException
from backend.db.models import Base
from backend.db.session import async_engine
from backend.utils.http_client import close_ollama_clients
from backend.utils.logging import setup_logging

# Настраиваем логирование при импорте модуля. Это нужно для случаев,
# когда приложение запускается через `uvicorn backend.api.main:app`
# напрямую (в Docker), а не через `run.py`.
setup_logging()

logger = logging.getLogger(__name__)
settings = get_settings()

# Идемпотентные миграции индексов для уже существующих БД.
#
# ``Base.metadata.create_all`` создаёт только отсутствующие таблицы и
# индексы. Если индекс добавили в модель позже, на существующем volume
# он не появится. Каждый statement здесь — no-op на свежей БД и
# безопасная миграция на существующей. ``IF NOT EXISTS`` понимают и
# Postgres, и SQLite.
_POST_CREATE_STATEMENTS = (
    # solution_cache.eval_mode фильтруется в get_cached()/clear_cache(),
    # но в UniqueConstraint стоит в середине ключа — префиксный скан
    # его не использует.
    "CREATE INDEX IF NOT EXISTS ix_cache_eval_mode "
    "ON solution_cache (eval_mode)",
)


# ============================================================================
# Lifespan — код, выполняющийся при старте и остановке приложения
# ============================================================================
@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Управляет ресурсами приложения.

    Всё, что до yield — выполняется при старте.
    Всё, что после yield — при остановке.
    """
    logger.info("=" * 60)
    logger.info("%s starting...", settings.PROJECT_NAME)
    logger.info("Debug mode: %s", settings.DEBUG)
    logger.info("TRIZ engine: %s", settings.TRIZ_ENGINE)
    logger.info("Database: %s", settings.ASYNC_DATABASE_URL)
    logger.info("=" * 60)

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        for statement in _POST_CREATE_STATEMENTS:
            await conn.execute(text(statement))

    try:
        yield
    finally:
        await close_ollama_clients()
        await async_engine.dispose()
        logger.info("=" * 60)
        logger.info("%s stopped", settings.PROJECT_NAME)
        logger.info("=" * 60)


# ============================================================================
# Приложение
# ============================================================================
app = FastAPI(
    title=settings.PROJECT_NAME,
    description="ИИ-сервис для решения изобретательских задач по ТРИЗ с RAG",
    version="0.1.0",
    debug=settings.DEBUG,
    lifespan=lifespan,
)


# ============================================================================
# Middleware
# ============================================================================
# CORS — разрешает браузеру обращаться к API с другого домена.
# В DEBUG-режиме разрешаем всё, в проде — только конкретные origin.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if settings.DEBUG else [],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================================
# Обработчик собственных исключений
# ============================================================================
@app.exception_handler(TRIZException)
async def triz_exception_handler(request: Request, exc: TRIZException) -> JSONResponse:
    """
    Отдаёт любое TRIZException структурированным JSON.

    Формат: {"detail": "...", "code": "...", "context": {...}}
    Статус берётся из класса исключения.
    """
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())


# ============================================================================
# Роутеры
# ============================================================================
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(history.router)
app.include_router(solve.router)
app.include_router(translate.router)
app.include_router(admin.router)
app.include_router(hitl.router)
app.include_router(eval.router)


# ============================================================================
# Базовые эндпоинты
# ============================================================================
@app.get("/", tags=["root"])
async def root():
    """Корневой эндпоинт — простая проверка, что приложение работает."""
    return {
        "message": f"{settings.PROJECT_NAME} is running",
        "docs": "/docs",
        "healthz": "/healthz",
    }

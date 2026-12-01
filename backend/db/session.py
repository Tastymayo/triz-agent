# backend/db/session.py
"""
Единая точка подключения к БД.

Здесь создаётся async-движок (пул соединений), async_sessionmaker
(фабрика сессий) и dependency для FastAPI.
"""

from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from backend.core.config import get_settings

settings = get_settings()

# ---------------------------------------------------------------------------
# Async engine
# ---------------------------------------------------------------------------
# SQLite не поддерживает параметры пула (pool_size / max_overflow),
# поэтому для него движок создаётся без них. Для Postgres — с пулом,
# чтобы не открывать сотни соединений.
_engine_kwargs: dict = {
    "echo": settings.DEBUG,
    "pool_pre_ping": True,
}

if not settings.ASYNC_DATABASE_URL.startswith("sqlite"):
    _engine_kwargs.update(pool_size=10, max_overflow=20)

async_engine = create_async_engine(settings.ASYNC_DATABASE_URL, **_engine_kwargs)

AsyncSessionLocal = async_sessionmaker(
    async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_async_session() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency, которая отдаёт async-сессию.

    Единая точка управления сессиями. Роуты и хелперы импортируют её
    отсюда (напрямую или через ``backend.api.deps``).
    """
    async with AsyncSessionLocal() as session:
        yield session


# Короткий алиас: ``Depends(get_db)`` и ``Depends(get_async_session)``
# ссылаются на один и тот же callable.
get_db = get_async_session

# backend/data/schema.py
"""Создание таблиц для standalone-скриптов импорта.

В приложении схема создаётся при старте (Этап 3). Скрипты импорта
могут запускаться на чистой SQLite-базе, поэтому им нужен явный
``create_all``. На существующей Postgres-схеме операция безопасна:
SQLAlchemy использует ``CREATE TABLE IF NOT EXISTS``-семантику.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncEngine

from backend.db.models import Base
from backend.db.session import async_engine


async def create_schema(engine: AsyncEngine = async_engine) -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

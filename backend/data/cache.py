# backend/data/cache.py
"""Постоянный кэш результатов решения задач.

Аналог ``TranslationCacheManager`` из методички. Ключ кэша —
``(engine_used, eval_mode, model_used, task_text, desired_result)``:
решение зависит и от условия задачи, и от желаемого результата, и от
режима ablation-эксперимента.

Все ключевые поля хранятся как непустые строки. Если вызывающий код не
передал ``engine``/``eval_mode``/``model``, пишется сентинел
``"unknown"``: SQL считает ``NULL``-ы различными в UNIQUE-ограничении,
поэтому NULL-колонка молча разрешала бы дубли.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import SolutionCache
from backend.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

_UNKNOWN = "unknown"


@dataclass(slots=True)
class CacheHit:
    """Попадание в кэш: готовое решение и его происхождение."""

    solution: str
    engine_used: str
    model_used: str
    recommended_methods: List[str] = field(default_factory=list)


def _split_methods(value: Optional[str]) -> List[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


class SolutionCacheManager:
    """Чтение и запись кэша решений."""

    def __init__(
        self,
        session_factory: Callable[[], AsyncSession] = AsyncSessionLocal,
    ) -> None:
        self._session_factory = session_factory

    @staticmethod
    def _normalize(value: Optional[str]) -> str:
        return (value or "").strip() or _UNKNOWN

    async def get_cached(
        self,
        task_text: str,
        desired_result: str = "",
        engine: Optional[str] = None,
        eval_mode: Optional[str] = None,
        model: Optional[str] = None,
    ) -> Optional[CacheHit]:
        """Возвращает кэш-попадание или ``None``.

        ``engine=None``, ``model=None`` и ``eval_mode=None`` означают
        «без фильтра по этому полю». Пайплайн всегда передаёт конкретный
        движок, поэтому на практике фильтр есть.
        """

        async with self._session_factory() as session:
            try:
                stmt = select(SolutionCache).where(
                    SolutionCache.task_text == task_text,
                    SolutionCache.desired_result == desired_result,
                )
                if eval_mode is not None:
                    stmt = stmt.where(
                        SolutionCache.eval_mode == self._normalize(eval_mode)
                    )
                if engine is not None:
                    stmt = stmt.where(SolutionCache.engine_used == engine)
                if model is not None:
                    stmt = stmt.where(
                        SolutionCache.model_used == self._normalize(model)
                    )
                stmt = stmt.limit(1)

                entry = (await session.execute(stmt)).scalar_one_or_none()
                if entry is None:
                    return None

                entry.hits = (entry.hits or 0) + 1
                await session.commit()
                return CacheHit(
                    solution=entry.solution,
                    engine_used=entry.engine_used,
                    model_used=entry.model_used,
                    recommended_methods=_split_methods(entry.recommended_methods),
                )
            except Exception as exc:  # noqa: BLE001 - кэш не должен ронять запрос
                logger.error("Cache get error: %s", exc, exc_info=True)
                await session.rollback()
                return None

    async def save_cache(
        self,
        task_text: str,
        solution: str,
        desired_result: str = "",
        model_used: str = "",
        engine: Optional[str] = None,
        eval_mode: Optional[str] = None,
        recommended_methods: Optional[List[str]] = None,
    ) -> None:
        """Сохраняет решение; повторная запись того же ключа — no-op."""

        engine_value = self._normalize(engine)
        eval_mode_value = self._normalize(eval_mode)
        model_value = self._normalize(model_used)
        methods_value = ",".join(recommended_methods or [])

        async with self._session_factory() as session:
            try:
                stmt = (
                    select(SolutionCache)
                    .where(
                        SolutionCache.task_text == task_text,
                        SolutionCache.desired_result == desired_result,
                        SolutionCache.engine_used == engine_value,
                        SolutionCache.eval_mode == eval_mode_value,
                        SolutionCache.model_used == model_value,
                    )
                    .limit(1)
                )
                existing = (await session.execute(stmt)).scalar_one_or_none()
                if existing is not None:
                    return

                session.add(
                    SolutionCache(
                        task_text=task_text,
                        desired_result=desired_result,
                        solution=solution,
                        recommended_methods=methods_value,
                        model_used=model_value,
                        engine_used=engine_value,
                        eval_mode=eval_mode_value,
                    )
                )
                await session.commit()
            except Exception as exc:  # noqa: BLE001 - кэш не должен ронять запрос
                logger.error("Cache save error: %s", exc, exc_info=True)
                await session.rollback()

    async def clear_cache(
        self,
        eval_mode: Optional[str] = None,
        task_text: Optional[str] = None,
    ) -> int:
        """Удаляет записи кэша; ``None`` означает «не фильтровать»."""

        async with self._session_factory() as session:
            try:
                stmt = delete(SolutionCache)
                if eval_mode is not None:
                    stmt = stmt.where(SolutionCache.eval_mode == eval_mode)
                if task_text:
                    stmt = stmt.where(SolutionCache.task_text == task_text)

                result = await session.execute(stmt)
                await session.commit()
                return result.rowcount or 0
            except Exception as exc:  # noqa: BLE001 - кэш не должен ронять запрос
                logger.error("Cache clear error: %s", exc, exc_info=True)
                await session.rollback()
                return 0


cache_manager = SolutionCacheManager()

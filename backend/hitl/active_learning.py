# backend/hitl/active_learning.py
"""Очередь HITL: сохранение решений, в которых система не уверена.

Пайплайн этапа 9 вызывает ``add_uncertain_example``, когда Critic
поставил оценку ниже порога или Validator нашёл формальные дефекты.
Полноценные роуты подтверждения появятся на этапе 10; здесь — только
запись в ``uncertain_solutions``.

Ошибка записи не должна ронять основной запрос: решение уже получено,
а очередь — вспомогательный механизм.
"""

from __future__ import annotations

import logging
from typing import Callable, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import UncertainSolution
from backend.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)


class ActiveLearningManager:
    """Запись неуверенных решений в очередь эксперта."""

    def __init__(
        self,
        session_factory: Callable[[], AsyncSession] = AsyncSessionLocal,
    ) -> None:
        self._session_factory = session_factory

    async def add_uncertain_example(
        self,
        task_text: str,
        proposed_solution: str,
        desired_result: str = "",
        project_name: str = "",
        recommended_methods: Optional[List[str]] = None,
        critic_score: Optional[float] = None,
        validation_passed: Optional[bool] = None,
    ) -> bool:
        """Добавляет запись в очередь. ``True`` — запись создана."""

        try:
            async with self._session_factory() as session:
                session.add(
                    UncertainSolution(
                        project_name=project_name or "",
                        task_text=task_text,
                        desired_result=desired_result or "",
                        proposed_solution=proposed_solution,
                        recommended_methods=",".join(recommended_methods or []),
                        critic_score=critic_score,
                        validation_passed=bool(validation_passed),
                        status="pending",
                    )
                )
                await session.commit()
            logger.info("Uncertain solution queued for expert review")
            return True
        except Exception as exc:  # noqa: BLE001 - очередь не должна ронять запрос
            logger.error("Failed to queue uncertain solution: %s", exc, exc_info=True)
            return False


active_learning_manager = ActiveLearningManager()

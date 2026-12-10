# backend/hitl/active_learning.py
"""Очередь HITL для решений, в которых система не уверена.

Аналог ``ActiveLearningManager`` из методички. Роль «перевода» играет
предложенное ТРИЗ-решение: если Critic поставил низкую оценку или
Validator нашёл формальные дефекты, решение попадает в
``uncertain_solutions``. Эксперт может:

- подтвердить исправленный вариант — он атомарно превращается в кейс
  базы знаний (``solution_cases``) и получает ``status="confirmed"``;
- отклонить пример — ``status="rejected"`` без записи в базу знаний.

Подтверждение атомарно: INSERT кейса и UPDATE статуса идут в одной
сессии и коммитятся один раз. Если упадёт хотя бы одна операция,
откатываются обе.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.constants import TRIZ_METHODS
from backend.core.exceptions import UncertainExampleNotFoundError
from backend.core.models import KIND_CASE, KnowledgeEntry
from backend.data.knowledge_manager import knowledge_manager
from backend.db.models import UncertainSolution
from backend.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

_MAX_TITLE_LEN = 200
_MAX_METHODS = 15

SessionFactory = Callable[[], AsyncSession]


def _split_methods(value: Optional[str]) -> List[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def _case_title(task_text: str) -> str:
    """Заголовок кейса: одна строка условия, обрезанная до 200 символов."""

    flat = " ".join((task_text or "").split())
    return flat[:_MAX_TITLE_LEN] or "HITL case"


def _case_text(task_text: str, desired_result: str) -> str:
    text = (task_text or "").strip()
    desired = (desired_result or "").strip()
    if desired:
        text = f"{text}\nЖелаемый результат: {desired}"
    return text


def _valid_methods(methods: Optional[List[str]]) -> List[str]:
    seen: set[str] = set()
    result: List[str] = []
    for method in methods or []:
        name = (method or "").strip()
        if name and name in TRIZ_METHODS and name not in seen:
            seen.add(name)
            result.append(name)
    return result[:_MAX_METHODS]


def _schedule_reindex() -> bool:
    """Best-effort постановка переиндексации после пополнения базы.

    Импорт ленивый: ``worker.tasks`` импортирует пайплайн, а тот — HITL.
    """

    from backend.worker.enqueue import enqueue_knowledge_reindex

    return enqueue_knowledge_reindex()


def _to_dict(example: UncertainSolution) -> Dict[str, Any]:
    """Плоское представление примера для JSON-ответа."""

    return {
        "id": example.id,
        "project_name": example.project_name,
        "task_text": example.task_text,
        "desired_result": example.desired_result,
        "proposed_solution": example.proposed_solution,
        "recommended_methods": _split_methods(example.recommended_methods),
        "critic_score": example.critic_score,
        "validation_passed": example.validation_passed,
        "status": example.status,
        "created_at": (example.created_at.isoformat() if example.created_at else None),
    }


class ActiveLearningManager:
    """Управляет очередью неуверенных решений.

    Все методы статические: менеджер не хранит состояния, сессию
    открывает сам. Это позволяет вызывать его и из пайплайна, и из
    Celery-задач (этап 11).
    """

    @staticmethod
    async def add_uncertain_example(
        task_text: str,
        proposed_solution: str,
        desired_result: str = "",
        project_name: str = "",
        recommended_methods: Optional[List[str]] = None,
        critic_score: Optional[float] = None,
        validation_passed: Optional[bool] = None,
        session_factory: Optional[SessionFactory] = None,
    ) -> str:
        """Добавляет пример в очередь и возвращает его id.

        Повторный вызов для той же задачи (``task_text`` + желаемый
        результат), которая уже ждёт разбора, возвращает id
        существующей записи — очередь не засоряется дублями.
        """

        methods = _valid_methods(recommended_methods)

        factory = session_factory or AsyncSessionLocal

        async with factory() as session:
            try:
                stmt = (
                    select(UncertainSolution)
                    .where(
                        UncertainSolution.task_text == task_text,
                        UncertainSolution.desired_result == desired_result,
                        UncertainSolution.status == "pending",
                    )
                    .limit(1)
                )
                existing = (await session.execute(stmt)).scalar_one_or_none()
                if existing is not None:
                    logger.debug(
                        "Pending example already exists: %s...", task_text[:50]
                    )
                    return existing.id

                example = UncertainSolution(
                    project_name=project_name or "",
                    task_text=task_text,
                    desired_result=desired_result or "",
                    proposed_solution=proposed_solution,
                    recommended_methods=",".join(methods),
                    critic_score=critic_score,
                    validation_passed=bool(validation_passed),
                    status="pending",
                )
                session.add(example)
                await session.commit()
                logger.info("Uncertain solution queued: %s", example.id)
                return example.id
            except Exception as exc:  # noqa: BLE001 - логируем и пробрасываем
                logger.error("Failed to add uncertain solution: %s", exc, exc_info=True)
                await session.rollback()
                raise

    @staticmethod
    async def get_pending_examples(
        project_name: Optional[str] = None,
        limit: int = 10,
        offset: int = 0,
        session_factory: Optional[SessionFactory] = None,
    ) -> List[Dict[str, Any]]:
        """Возвращает очередь ``pending``, свежие сверху.

        Ошибка чтения не роняет UI: возвращается пустой список.
        """

        factory = session_factory or AsyncSessionLocal

        async with factory() as session:
            try:
                stmt = select(UncertainSolution).where(
                    UncertainSolution.status == "pending"
                )
                if project_name:
                    stmt = stmt.where(UncertainSolution.project_name == project_name)
                stmt = (
                    stmt.order_by(UncertainSolution.created_at.desc())
                    .offset(offset)
                    .limit(limit)
                )
                examples = (await session.execute(stmt)).scalars().all()
                return [_to_dict(example) for example in examples]
            except Exception as exc:  # noqa: BLE001 - очередь read-only
                logger.error("Failed to fetch pending examples: %s", exc, exc_info=True)
                return []

    @staticmethod
    async def count_pending(
        project_name: Optional[str] = None,
        session_factory: Optional[SessionFactory] = None,
    ) -> int:
        factory = session_factory or AsyncSessionLocal

        async with factory() as session:
            try:
                stmt = (
                    select(func.count())
                    .select_from(UncertainSolution)
                    .where(UncertainSolution.status == "pending")
                )
                if project_name:
                    stmt = stmt.where(UncertainSolution.project_name == project_name)
                return (await session.execute(stmt)).scalar_one()
            except Exception as exc:  # noqa: BLE001
                logger.error("Failed to count pending examples: %s", exc, exc_info=True)
                return 0

    @staticmethod
    async def confirm_correction(
        example_id: str,
        corrected_solution: str,
        industry: str = "general",
        session_factory: Optional[SessionFactory] = None,
    ) -> bool:
        """Подтверждает пример и атомарно сохраняет его кейсом.

        Возвращает ``True``, если кейс действительно добавлен в базу
        знаний, и ``False``, если такой кейс уже существовал (пример
        всё равно переходит в ``confirmed``).

        Raises:
            UncertainExampleNotFoundError: нет ``pending``-примера с
                таким id (в том числе если он уже подтверждён).
        """

        # Загружаем кэш менеджера заранее: после commit
        # ``index_after_insert`` дополнит уже загруженный кэш, а не
        # создаст его заново.
        await knowledge_manager.ensure_loaded()

        inserted: List[KnowledgeEntry] = []

        factory = session_factory or AsyncSessionLocal

        async with factory() as session:
            try:
                stmt = (
                    select(UncertainSolution)
                    .where(
                        UncertainSolution.id == example_id,
                        UncertainSolution.status == "pending",
                    )
                    .limit(1)
                )
                example = (await session.execute(stmt)).scalar_one_or_none()
                if example is None:
                    logger.warning(
                        "Pending example %s not found for confirmation",
                        example_id,
                    )
                    raise UncertainExampleNotFoundError(
                        "Pending example not found",
                        context={"example_id": example_id},
                    )

                entry = KnowledgeEntry(
                    id=None,
                    kind=KIND_CASE,
                    title=_case_title(example.task_text),
                    text=_case_text(example.task_text, example.desired_result),
                    solution=corrected_solution,
                    methods=example.recommended_methods or "",
                    industry=industry or "general",
                    source="hitl",
                )

                inserted = await knowledge_manager.insert_in_session([entry], session)

                example.corrected_solution = corrected_solution
                example.status = "confirmed"
                example.confirmed_at = datetime.now(timezone.utc)

                await session.commit()

            except UncertainExampleNotFoundError:
                raise
            except Exception as exc:  # noqa: BLE001 - откатываем оба write
                logger.error("Failed to confirm correction: %s", exc, exc_info=True)
                await session.rollback()
                raise

        await knowledge_manager.index_after_insert(inserted)

        if inserted:
            # Полная переиндексация в worker'е: web-процесс обновил свой
            # кэш, но BM25/Qdrant в отдельном процессе должны увидеть
            # новый кейс. Ошибка брокера не отменяет уже сохранённый кейс.
            _schedule_reindex()

        logger.info(
            "Correction confirmed for example %s (case_inserted=%d)",
            example_id,
            len(inserted),
        )
        return bool(inserted)

    @staticmethod
    async def reject_example(
        example_id: str,
        session_factory: Optional[SessionFactory] = None,
    ) -> bool:
        """Переводит пример в ``rejected``, не трогая базу знаний."""

        factory = session_factory or AsyncSessionLocal

        async with factory() as session:
            try:
                stmt = (
                    select(UncertainSolution)
                    .where(
                        UncertainSolution.id == example_id,
                        UncertainSolution.status == "pending",
                    )
                    .limit(1)
                )
                example = (await session.execute(stmt)).scalar_one_or_none()
                if example is None:
                    logger.warning(
                        "Pending example %s not found for rejection", example_id
                    )
                    raise UncertainExampleNotFoundError(
                        "Pending example not found",
                        context={"example_id": example_id},
                    )

                example.status = "rejected"
                await session.commit()
                logger.info("Example %s rejected", example_id)
                return True

            except UncertainExampleNotFoundError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.error("Failed to reject example: %s", exc, exc_info=True)
                await session.rollback()
                raise

    @staticmethod
    async def get_stats(
        session_factory: Optional[SessionFactory] = None,
    ) -> Dict[str, int]:
        """Счётчики по статусам одним запросом."""

        factory = session_factory or AsyncSessionLocal

        async with factory() as session:
            try:
                stmt = select(
                    func.sum(
                        case(
                            (UncertainSolution.status == "pending", 1),
                            else_=0,
                        )
                    ).label("pending"),
                    func.sum(
                        case(
                            (UncertainSolution.status == "confirmed", 1),
                            else_=0,
                        )
                    ).label("confirmed"),
                    func.sum(
                        case(
                            (UncertainSolution.status == "rejected", 1),
                            else_=0,
                        )
                    ).label("rejected"),
                )
                row = (await session.execute(stmt)).one()
                return {
                    "pending": row.pending or 0,
                    "confirmed": row.confirmed or 0,
                    "rejected": row.rejected or 0,
                }
            except Exception as exc:  # noqa: BLE001 - read-only
                logger.error("Failed to get stats: %s", exc, exc_info=True)
                return {"pending": 0, "confirmed": 0, "rejected": 0}


# Синглтон для вызовов из пайплайна: статические методы доступны и
# через экземпляр, поэтому сигнатура вызова не меняется.
active_learning_manager = ActiveLearningManager()

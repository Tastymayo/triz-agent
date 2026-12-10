# backend/hitl/feedback.py
"""Прямое сохранение экспертной корректировки в базу знаний.

Второй сценарий HITL: редактор не разбирает очередь, а сразу добавляет
проверенный кейс. Дубликат определяется по заголовку, условию и
решению: повторное сохранение возвращает ``status="skipped"``.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.constants import TRIZ_METHODS
from backend.core.models import KIND_CASE, KnowledgeEntry
from backend.data.knowledge_manager import knowledge_manager
from backend.db.models import SolutionCaseDB
from backend.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

_MAX_TITLE_LEN = 200

SessionFactory = Callable[[], AsyncSession]


def _case_title(task_text: str) -> str:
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
    return result


def _schedule_reindex() -> bool:
    """Best-effort переиндексация после добавления кейса."""

    from backend.worker.enqueue import enqueue_knowledge_reindex

    return enqueue_knowledge_reindex()


class FeedbackHandler:
    """Запись подтверждённых экспертом кейсов в базу знаний."""

    @staticmethod
    async def save_correction(
        task_text: str,
        corrected_solution: str,
        desired_result: str = "",
        methods: Optional[List[str]] = None,
        industry: str = "general",
        source: str = "feedback",
        session_factory: Optional[SessionFactory] = None,
    ) -> Dict[str, Any]:
        """Сохраняет кейс; дубликат не добавляется.

        Дубликат проверяется дважды: здесь — чтобы отличить
        ``"skipped"`` от ``"ok"`` для UI, и внутри ``add_many`` —
        через ``ON CONFLICT DO NOTHING`` на случай гонки.
        """

        title = _case_title(task_text)
        problem_text = _case_text(task_text, desired_result)
        methods_value = ",".join(_valid_methods(methods))

        factory = session_factory or AsyncSessionLocal

        async with factory() as session:
            stmt = (
                select(SolutionCaseDB)
                .where(
                    SolutionCaseDB.title == title,
                    SolutionCaseDB.problem_text == problem_text,
                    SolutionCaseDB.solution_text == corrected_solution,
                )
                .limit(1)
            )
            existing = (await session.execute(stmt)).scalar_one_or_none()
            if existing is not None:
                logger.info("Correction already exists in knowledge base")
                return {"status": "skipped", "message": "Entry already exists"}

        entry = KnowledgeEntry(
            id=None,
            kind=KIND_CASE,
            title=title,
            text=problem_text,
            solution=corrected_solution,
            methods=methods_value,
            industry=industry or "general",
            source=source,
        )

        try:
            inserted = await knowledge_manager.add_many([entry])
        except Exception as exc:  # noqa: BLE001 - логируем и пробрасываем
            logger.error("Failed to save correction: %s", exc, exc_info=True)
            raise

        if inserted > 0:
            _schedule_reindex()
            logger.info(
                "Correction saved to knowledge base (%s... -> %s...)",
                task_text[:40],
                corrected_solution[:40],
            )
        else:
            logger.info("Correction insert skipped as duplicate (concurrent request)")

        return {"status": "ok", "message": "Correction saved"}

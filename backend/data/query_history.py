"""Серверная история запросов и ответов пользователя.

Запись создаётся автоматически после успешного ``/solve``: в
``result_json`` лежит полный ответ (решение, источники, проверка
агентов, оценка). Повторный тот же запрос обновляет существующую
запись и поднимает её наверх, а не плодит дубликаты.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import QueryHistory

HISTORY_MAX_ENTRIES = 50


def _entry_to_dict(entry: QueryHistory) -> Dict[str, Any]:
    try:
        result = json.loads(entry.result_json) if entry.result_json else {}
    except (TypeError, ValueError):
        result = {}
    created_at = entry.created_at.isoformat() if entry.created_at else None
    return {
        "id": entry.id,
        "task_text": entry.task_text,
        "desired_result": entry.desired_result or "",
        "engine": entry.engine or "auto",
        "eval_mode": entry.eval_mode or "full",
        "domain": entry.domain or "general",
        "project_name": entry.project_name or "",
        "result": result if isinstance(result, dict) else {},
        "created_at": created_at,
    }


async def save_solve_history(
    session: AsyncSession,
    *,
    user_id: str,
    task_text: str,
    desired_result: str = "",
    engine: str = "auto",
    eval_mode: str = "full",
    domain: str = "general",
    project_name: str = "",
    result: Dict[str, Any] | None = None,
) -> None:
    """Сохранить или обновить запись истории для пользователя."""

    if not result:
        return

    stmt = (
        select(QueryHistory)
        .where(
            QueryHistory.user_id == user_id,
            QueryHistory.task_text == task_text,
            QueryHistory.desired_result == desired_result,
            QueryHistory.engine == engine,
            QueryHistory.eval_mode == eval_mode,
            QueryHistory.domain == domain,
        )
        .limit(1)
    )
    existing = (await session.execute(stmt)).scalar_one_or_none()
    payload = json.dumps(result, ensure_ascii=False)
    now = datetime.now(timezone.utc)

    if existing is not None:
        existing.result_json = payload
        existing.project_name = project_name
        existing.created_at = now
    else:
        session.add(
            QueryHistory(
                id=str(uuid.uuid4()),
                user_id=user_id,
                task_text=task_text,
                desired_result=desired_result,
                engine=engine,
                eval_mode=eval_mode,
                domain=domain,
                project_name=project_name,
                result_json=payload,
                created_at=now,
            )
        )

    await session.flush()

    stale_ids = (
        (
            await session.execute(
                select(QueryHistory.id)
                .where(QueryHistory.user_id == user_id)
                .order_by(QueryHistory.created_at.desc())
                .offset(HISTORY_MAX_ENTRIES)
            )
        )
        .scalars()
        .all()
    )
    if stale_ids:
        await session.execute(
            delete(QueryHistory).where(QueryHistory.id.in_(stale_ids))
        )
    await session.commit()


async def list_history(
    session: AsyncSession,
    user_id: str,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """Последние записи истории пользователя (сначала новые)."""

    stmt = (
        select(QueryHistory)
        .where(QueryHistory.user_id == user_id)
        .order_by(QueryHistory.created_at.desc())
        .limit(limit)
    )
    entries = (await session.execute(stmt)).scalars().all()
    return [_entry_to_dict(entry) for entry in entries]


async def clear_history(session: AsyncSession, user_id: str) -> int:
    """Удалить всю историю пользователя; возвращает число записей."""

    result = await session.execute(
        delete(QueryHistory).where(QueryHistory.user_id == user_id)
    )
    await session.commit()
    return result.rowcount or 0

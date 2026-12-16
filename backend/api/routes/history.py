"""HTTP-эндпоинты истории запросов и ответов текущего пользователя."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import get_current_user
from backend.data import query_history
from backend.db.models import User
from backend.db.session import get_async_session

router = APIRouter(prefix="/history", tags=["history"])


class HistoryEntry(BaseModel):
    id: str
    task_text: str
    desired_result: str = ""
    engine: str = "auto"
    eval_mode: str = "full"
    domain: str = "general"
    project_name: str = ""
    result: Dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None


class HistoryListResponse(BaseModel):
    entries: List[HistoryEntry] = Field(default_factory=list)


@router.get("", response_model=HistoryListResponse)
async def get_history(
    limit: int = Query(default=20, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> HistoryListResponse:
    entries = await query_history.list_history(session, current_user.id, limit=limit)
    return HistoryListResponse(entries=[HistoryEntry(**entry) for entry in entries])


@router.delete("")
async def clear_history(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, Any]:
    deleted = await query_history.clear_history(session, current_user.id)
    return {"deleted": deleted}

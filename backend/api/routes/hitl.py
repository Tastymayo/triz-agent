# backend/api/routes/hitl.py
"""REST-слой HITL: очередь неуверенных решений и экспертные правки.

Все роуты закрыты ``require_editor`` (роли ``admin`` и ``editor``):
- ``POST /hitl/save-correction`` — прямой путь, кейс сразу в базу знаний;
- ``GET  /hitl/uncertain`` — очередь ``pending`` со статистикой;
- ``POST /hitl/uncertain/{id}/confirm`` — подтвердить исправление;
- ``POST /hitl/uncertain/{id}/reject`` — отклонить;
- ``GET  /hitl/uncertain/stats`` — счётчики без загрузки примеров.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator

from backend.api.deps import require_editor
from backend.core.constants import TRIZ_METHODS
from backend.core.exceptions import TRIZException
from backend.hitl.active_learning import ActiveLearningManager
from backend.hitl.feedback import FeedbackHandler

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/hitl", tags=["human-in-the-loop"])


class CorrectionRequest(BaseModel):
    """Прямое сохранение кейса, минуя очередь."""

    task_text: str = Field(min_length=3, max_length=8000)
    corrected_solution: str = Field(min_length=5, max_length=20000)
    desired_result: str = Field(default="", max_length=2000)
    methods: List[str] = Field(default_factory=list, max_length=15)
    industry: str = Field(default="general", max_length=200)

    @field_validator("task_text", "corrected_solution")
    @classmethod
    def not_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty")
        return cleaned

    @field_validator("methods")
    @classmethod
    def validate_methods(cls, value: List[str]) -> List[str]:
        for method in value:
            if method not in TRIZ_METHODS:
                raise ValueError(
                    f"Unknown TRIZ method: {method}. "
                    f"Supported: {sorted(TRIZ_METHODS)}"
                )
        return value


class ConfirmCorrectionRequest(BaseModel):
    """Исправленное решение для подтверждения примера из очереди."""

    corrected_solution: str = Field(min_length=5, max_length=20000)
    industry: str = Field(default="general", max_length=200)

    @field_validator("corrected_solution")
    @classmethod
    def not_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Solution cannot be empty")
        return cleaned


@router.post("/save-correction", status_code=status.HTTP_201_CREATED)
async def save_correction(
    request: CorrectionRequest,
    _=Depends(require_editor),
):
    try:
        return await FeedbackHandler.save_correction(
            task_text=request.task_text,
            corrected_solution=request.corrected_solution,
            desired_result=request.desired_result,
            methods=request.methods,
            industry=request.industry,
        )
    except TRIZException:
        raise
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to save correction: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to save correction")


@router.get("/uncertain")
async def get_uncertain_examples(
    project_name: Optional[str] = None,
    limit: int = Query(10, ge=1, le=100),
    offset: int = Query(0, ge=0),
    _=Depends(require_editor),
):
    try:
        examples = await ActiveLearningManager.get_pending_examples(
            project_name=project_name,
            limit=limit,
            offset=offset,
        )
        total = await ActiveLearningManager.count_pending(project_name)
        stats = await ActiveLearningManager.get_stats()
        return {
            "examples": examples,
            "stats": stats,
            "total": total,
            "limit": limit,
            "offset": offset,
        }
    except TRIZException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to get uncertain examples: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get uncertain examples")


@router.post("/uncertain/{example_id}/confirm", status_code=status.HTTP_200_OK)
async def confirm_uncertain_example(
    example_id: str,
    request: ConfirmCorrectionRequest,
    _=Depends(require_editor),
):
    try:
        inserted = await ActiveLearningManager.confirm_correction(
            example_id,
            request.corrected_solution,
            industry=request.industry,
        )
    except TRIZException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to confirm correction: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to confirm correction")

    if inserted:
        message = "Correction confirmed and added to knowledge base"
    else:
        message = "Correction confirmed; entry already existed"

    return {
        "status": "ok",
        "case_inserted": inserted,
        # Алиас методички: в ТРИЗ-домене TM — это база кейсов.
        "tm_inserted": inserted,
        "message": message,
    }


@router.post("/uncertain/{example_id}/reject", status_code=status.HTTP_200_OK)
async def reject_uncertain_example(
    example_id: str,
    _=Depends(require_editor),
):
    try:
        await ActiveLearningManager.reject_example(example_id)
    except TRIZException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to reject example: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to reject example")

    return {"status": "ok", "message": "Example rejected"}


@router.get("/uncertain/stats")
async def get_uncertain_stats(_=Depends(require_editor)):
    try:
        return await ActiveLearningManager.get_stats()
    except TRIZException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to get stats: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to get stats")

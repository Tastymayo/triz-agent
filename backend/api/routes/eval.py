# backend/api/routes/eval.py
"""HTTP-обёртка над метриками решений (этап 12).

Метрики считаются тем же кодом, что и Celery-задача
``run_evaluation_async``: token-F1, char-ngram-F1 и покрытие методами.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator

from backend.api.deps import get_current_user
from backend.db.models import User
from backend.services.evaluation import evaluate_solutions

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/eval", tags=["evaluation"])


class EvaluationRequest(BaseModel):
    hypotheses: List[str] = Field(min_length=1, max_length=500)
    references: Optional[List[str]] = None
    methods: Optional[List[List[str]]] = None

    @model_validator(mode="after")
    def validate_lengths(self):
        if self.references is not None and len(self.references) != len(self.hypotheses):
            raise ValueError("hypotheses and references must have the same length")
        if self.methods is not None and len(self.methods) != len(self.hypotheses):
            raise ValueError("hypotheses and methods must have the same length")
        return self


@router.post("/run")
async def run_evaluation(
    request: EvaluationRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        return evaluate_solutions(
            request.hypotheses,
            references=request.references,
            methods=request.methods,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "Evaluation failed for user=%s: %s",
            current_user.email,
            exc,
            exc_info=True,
        )
        raise HTTPException(status_code=500, detail="Evaluation failed")

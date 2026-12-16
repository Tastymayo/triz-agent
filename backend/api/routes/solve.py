# backend/api/routes/solve.py
"""HTTP-слой пайплайна: /solve, /solve/multi, /solve/batch, /solve/ensemble.

Роуты только собирают ответ и переводят transport-ошибки в HTTP-коды;
вся логика живёт в ``backend.services.pipeline``.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from backend.agents.critic import Critic
from backend.api.deps import get_current_user
from backend.core.config import get_settings
from backend.core.exceptions import RequestRejectedError, TRIZException
from backend.core.models import (
    EnsembleRequest,
    EnsembleResponse,
    EnsembleVariant,
    SolveBatchRequest,
    SolveBatchResponse,
    SolveDetails,
    SolveMultiRequest,
    SolveMultiResponse,
    SolveRequest,
    SolveResponse,
)
from backend.data.cache import cache_manager
from backend.data.query_history import save_solve_history
from backend.db.models import User
from backend.db.session import get_async_session
from backend.services.pipeline import (
    CACHEABLE_DOMAIN,
    build_solution_prompt,
    collect_retrieval_context,
    entry_to_ref,
    generate_with_model,
    perform_solution,
    safe_perform_solution,
    select_best_variant,
)
from backend.services.request_filter import assess_request
from backend.utils.llm_processing import clean_solution

logger = logging.getLogger(__name__)

router = APIRouter(tags=["solve"])
settings = get_settings()

# Ограничение одновременных исходящих вызовов LLM. Без него батч из 50
# задач открыл бы 50 соединений к Ollama.
_MAX_CONCURRENT_SOLUTIONS = 4
_solution_semaphore = asyncio.Semaphore(_MAX_CONCURRENT_SOLUTIONS)


def _http_error_from_transport(exc: Exception, user_email: str) -> HTTPException:
    """Разворачивает исключения транспорта в корректный HTTP-статус."""

    if isinstance(exc, (httpx.TimeoutException, httpx.ReadTimeout)):
        logger.error("Upstream timeout for user=%s", user_email)
        return HTTPException(status_code=504, detail="Upstream timeout")
    if isinstance(exc, httpx.ConnectError):
        logger.error("Upstream connection error for user=%s", user_email)
        return HTTPException(status_code=502, detail="Upstream service unavailable")
    if isinstance(exc, httpx.HTTPStatusError):
        logger.error(
            "Upstream HTTP error for user=%s: %s",
            user_email,
            exc.response.status_code,
        )
        return HTTPException(
            status_code=502,
            detail=f"Upstream error: {exc.response.status_code}",
        )
    logger.error("Unexpected error for user=%s: %s", user_email, exc, exc_info=True)
    return HTTPException(status_code=500, detail=str(exc))


def _refs(entries: List[Any]) -> List[Dict[str, Any]]:
    return [entry_to_ref(entry) for entry in entries]


def _ensure_task_allowed(task_text: str, desired_result: str = "") -> None:
    """Отклонить заведомо неподходящий запрос до запуска пайплайна."""

    if not settings.REQUEST_FILTER_ENABLED:
        return

    assessment = assess_request(task_text, desired_result)
    if assessment.accepted:
        return

    raise RequestRejectedError(
        "Запрос отклонён без запуска пайплайна: "
        f"{assessment.reason}. {assessment.suggestion}",
        context=assessment.to_context(),
    )


def _ensure_batch_allowed(tasks: List[str], desired_result: str = "") -> None:
    """Проверить все задачи пакета и объяснить, какие не подходят."""

    if not settings.REQUEST_FILTER_ENABLED:
        return

    rejected = []
    for index, task_text in enumerate(tasks, start=1):
        assessment = assess_request(task_text, desired_result)
        if not assessment.accepted:
            rejected.append((index, task_text, assessment))

    if not rejected:
        return

    shown = rejected[:3]
    parts = [f"задача {index} — {assessment.reason}" for index, _, assessment in shown]
    if len(rejected) > len(shown):
        parts.append(f"и ещё {len(rejected) - len(shown)}")

    raise RequestRejectedError(
        "Пакет не запущен: " + "; ".join(parts) + ". " + shown[0][2].suggestion,
        context={
            "rejected": [
                {
                    "index": index,
                    "task_text": task_text[:200],
                    **assessment.to_context(),
                }
                for index, task_text, assessment in rejected
            ],
        },
    )


def _build_details(result: Dict[str, Any]) -> SolveDetails:
    return SolveDetails(
        recommended_methods=result.get("recommended_methods") or [],
        terms_used=_refs(result.get("terms_used") or []),
        cases_used=_refs(result.get("cases_used") or []),
        validation_passed=result.get("validation_passed"),
        critic_score=result.get("critic_score"),
        critic_relevance=result.get("critic_relevance"),
        critic_feasibility=result.get("critic_feasibility"),
        critic_triz_grounding=result.get("critic_triz_grounding"),
        critic_clarity=result.get("critic_clarity"),
        critic_reasoning=result.get("critic_reasoning"),
        critic_suggestions=result.get("critic_suggestions") or [],
        critic_missing_methods=result.get("critic_missing_methods") or [],
        editor_changed=result.get("editor_changed"),
        iterations=result.get("iterations") or 0,
        reasoning_log=result.get("reasoning_log"),
    )


async def _bounded_solve(*args: Any, **kwargs: Any):
    async with _solution_semaphore:
        return await safe_perform_solution(*args, **kwargs)


async def _bounded_generate(*args: Any, **kwargs: Any):
    async with _solution_semaphore:
        return await generate_with_model(*args, **kwargs)


@router.post("/solve", response_model=SolveResponse)
async def solve(
    request: SolveRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    try:
        _ensure_task_allowed(request.task_text, request.desired_result)
        result = await perform_solution(
            request.task_text,
            request.desired_result,
            engine=request.engine,
            eval_mode=request.eval_mode,
            domain=request.domain,
            project_name=request.project_name,
            strict_engine=request.strict_engine,
        )
        response = SolveResponse(
            task_text=request.task_text,
            desired_result=request.desired_result,
            solution=result["solution"],
            model_used=result["model_used"],
            engine_used=result["engine_used"],
            eval_mode=result["eval_mode"],
            cached=result["cached"],
            **_build_details(result).model_dump(),
        )
        try:
            await save_solve_history(
                session,
                user_id=current_user.id,
                task_text=request.task_text,
                desired_result=request.desired_result,
                engine=request.engine or "auto",
                eval_mode=request.eval_mode or result["eval_mode"],
                domain=request.domain or "general",
                project_name=request.project_name,
                result=response.model_dump(mode="json"),
            )
        except Exception as exc:  # noqa: BLE001 - история не должна ронять ответ
            logger.warning(
                "Failed to save solve history for user=%s: %s",
                current_user.email,
                exc,
            )
            await session.rollback()
        return response
    except TRIZException:
        raise
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - конвертация в HTTP-статус
        raise _http_error_from_transport(exc, current_user.email)


@router.post("/solve/multi", response_model=SolveMultiResponse)
async def solve_multi(
    request: SolveMultiRequest,
    current_user: User = Depends(get_current_user),
):
    """Решает одну задачу несколькими методами ТРИЗ параллельно."""

    try:
        _ensure_task_allowed(request.task_text, request.desired_result)
        tasks = [
            _bounded_solve(
                request.task_text,
                request.desired_result,
                engine=request.engine,
                domain=request.domain,
                project_name=request.project_name,
                strict_engine=request.strict_engine,
                forced_methods=[method],
            )
            for method in request.methods
        ]
        outcomes = await asyncio.gather(*tasks)

        solutions: Dict[str, str] = {}
        details: Dict[str, SolveDetails] = {}

        for method, (ok, result) in zip(request.methods, outcomes):
            if not ok:
                logger.warning(
                    "Method %s failed for user=%s", method, current_user.email
                )
            solutions[method] = result["solution"]
            details[method] = _build_details(result)

        return SolveMultiResponse(
            task_text=request.task_text,
            desired_result=request.desired_result,
            solutions=solutions,
            details=details,
        )
    except TRIZException:
        raise
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _http_error_from_transport(exc, current_user.email)


@router.post("/solve/batch", response_model=SolveBatchResponse)
async def solve_batch(
    request: SolveBatchRequest,
    current_user: User = Depends(get_current_user),
):
    """Решает пачку задач с общим желаемым результатом."""

    try:
        _ensure_batch_allowed(request.tasks, request.desired_result)
        tasks = [
            _bounded_solve(
                task_text,
                request.desired_result,
                engine=request.engine,
                domain=request.domain,
                project_name=request.project_name,
                strict_engine=request.strict_engine,
            )
            for task_text in request.tasks
        ]
        outcomes = await asyncio.gather(*tasks)

        solutions: List[str] = []
        details: List[SolveDetails] = []
        failures = 0

        for ok, result in outcomes:
            if not ok:
                failures += 1
            solutions.append(result["solution"])
            details.append(_build_details(result))

        if failures:
            logger.warning(
                "Batch finished with %d/%d failures for user=%s",
                failures,
                len(outcomes),
                current_user.email,
            )

        return SolveBatchResponse(solutions=solutions, details=details)
    except TRIZException:
        raise
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _http_error_from_transport(exc, current_user.email)


@router.post("/solve/ensemble", response_model=EnsembleResponse)
async def solve_ensemble(
    request: EnsembleRequest,
    current_user: User = Depends(get_current_user),
):
    """Генерирует решение несколькими моделями и выбирает лучший вариант."""

    models = request.models or settings.ensemble_models_list
    if not models:
        raise HTTPException(status_code=400, detail="No models specified")

    try:
        _ensure_task_allowed(request.task_text, request.desired_result)
        mode = settings.EVAL_MODE
        terms, cases, methods = await collect_retrieval_context(
            request.task_text,
            request.desired_result,
            mode,
        )

        prompt = build_solution_prompt(
            request.task_text,
            desired_result=request.desired_result,
            methods=methods,
            terms=terms,
            cases=cases,
            domain=request.domain,
        )

        generation_tasks = [_bounded_generate(prompt, model) for model in models]
        outcomes = await asyncio.gather(*generation_tasks, return_exceptions=True)

        critic = Critic(engine=settings.TRIZ_ENGINE)
        variants: List[EnsembleVariant] = []

        for model, outcome in zip(models, outcomes):
            if isinstance(outcome, Exception):
                logger.error(
                    "Ensemble: model %s failed: %s", model, outcome, exc_info=True
                )
                continue

            critic_state = await critic.process(
                {
                    "project_name": request.project_name,
                    "task_text": request.task_text,
                    "desired_result": request.desired_result,
                    "proposed_solution": outcome,
                    "recommended_methods": methods,
                    "problem_domain": request.domain,
                }
            )

            variants.append(
                EnsembleVariant(
                    model=model,
                    solution=outcome,
                    critic_score=critic_state.get("critic_score"),
                    critic_relevance=critic_state.get("critic_relevance"),
                    critic_feasibility=critic_state.get("critic_feasibility"),
                    critic_triz_grounding=critic_state.get("critic_triz_grounding"),
                    critic_clarity=critic_state.get("critic_clarity"),
                    critic_reasoning=critic_state.get("critic_reasoning"),
                )
            )

        if not variants:
            raise HTTPException(
                status_code=502,
                detail="All ensemble models failed to produce a solution",
            )

        best_variant = select_best_variant(variants)

        best_clean = clean_solution(best_variant.solution)
        if best_clean and len(best_clean) > 1:
            best_solution = best_clean
        else:
            best_solution = best_variant.solution

        if request.domain == CACHEABLE_DOMAIN:
            await cache_manager.save_cache(
                request.task_text,
                best_solution,
                desired_result=request.desired_result,
                model_used=best_variant.model,
                engine="ollama",
                eval_mode=mode,
                recommended_methods=methods,
            )

        return EnsembleResponse(
            task_text=request.task_text,
            desired_result=request.desired_result,
            best_solution=best_solution,
            best_model=best_variant.model,
            best_critic_score=best_variant.critic_score or 0.0,
            variants=variants,
        )
    except TRIZException:
        raise
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _http_error_from_transport(exc, current_user.email)

# backend/worker/tasks.py
"""Фоновые задачи Celery: индексация, batch-решения, eval, кэш, импорт.

Ключевая деталь — постоянный event loop на процесс (``_get_worker_loop``).
Async-движок SQLAlchemy привязан к loop'у: если создавать новый loop на
каждую задачу, вторая задача упадёт с ``attached to a different loop``.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional

from sqlalchemy import delete

from backend.core.models import KIND_CASE, KIND_TERM, KnowledgeEntry
from backend.data.glossary import prepare_glossary_entry
from backend.data.knowledge_manager import knowledge_manager
from backend.data.solution_cases import prepare_case_entry
from backend.db.models import SolutionCache
from backend.db.session import AsyncSessionLocal
from backend.services.evaluation import evaluate_solutions
from backend.services.pipeline import safe_perform_solution
from backend.worker.celery_app import celery_app

logger = logging.getLogger(__name__)

# Столько решений одновременно уходит в LLM. Ollama запускается с
# OLLAMA_NUM_PARALLEL=2; 4 — запас, как в эталонной методичке.
_MAX_CONCURRENT_SOLUTIONS = 4

_worker_loop: Optional[asyncio.AbstractEventLoop] = None
_worker_loop_lock = threading.Lock()


def _get_worker_loop() -> asyncio.AbstractEventLoop:
    """Возвращает постоянный loop процесса, создавая его при первом вызове."""

    global _worker_loop
    if _worker_loop is None or _worker_loop.is_closed():
        with _worker_loop_lock:
            if _worker_loop is None or _worker_loop.is_closed():
                _worker_loop = asyncio.new_event_loop()
                asyncio.set_event_loop(_worker_loop)
    return _worker_loop


def _run_async(coro):
    """Выполняет корутину в постоянном loop'е worker'а."""

    return _get_worker_loop().run_until_complete(coro)


def close_worker_loop() -> None:
    """Закрывает loop worker'а; повторный вызов — no-op."""

    global _worker_loop
    if _worker_loop is not None and not _worker_loop.is_closed():
        _worker_loop.close()
        logger.info("Worker event loop closed")
    _worker_loop = None


@celery_app.task(bind=True, max_retries=3)
def index_knowledge(self, force: bool = False):
    """Полная переиндексация базы знаний (BM25 + Qdrant)."""

    try:
        logger.info("Starting knowledge indexing...")
        _run_async(knowledge_manager.load_all_into_cache())
        logger.info("Knowledge indexing completed.")
        return {"status": "success", "message": "Knowledge indexed"}
    except Exception as exc:  # noqa: BLE001 - повторяем через минуту
        logger.error("Knowledge indexing failed: %s", exc, exc_info=True)
        self.retry(exc=exc, countdown=60)
        raise


@celery_app.task(bind=True, max_retries=2)
def batch_solve(
    self,
    tasks: List[str],
    desired_result: str = "",
    eval_mode: str = "full",
    domain: str = "general",
    project_name: str = "",
    engine: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Решает пачку задач; ошибка одной не роняет остальные."""

    async def _solve_all():
        semaphore = asyncio.Semaphore(_MAX_CONCURRENT_SOLUTIONS)
        counters = {"ok": 0, "failed": 0}

        async def _bounded(task_text: str) -> Dict[str, Any]:
            async with semaphore:
                ok, result = await safe_perform_solution(
                    task_text,
                    desired_result,
                    engine=engine,
                    eval_mode=eval_mode,
                    domain=domain,
                    project_name=project_name,
                )
                counters["ok" if ok else "failed"] += 1
                return result

        results = await asyncio.gather(*(_bounded(text) for text in tasks))
        return results, counters

    try:
        logger.info(
            "Batch solve started: %d tasks, mode=%s, domain=%s",
            len(tasks),
            eval_mode,
            domain,
        )
        results, counters = _run_async(_solve_all())
        logger.info(
            "Batch solve completed: %d ok, %d failed",
            counters["ok"],
            counters["failed"],
        )
        return results
    except Exception as exc:  # noqa: BLE001
        logger.error("Batch solve failed: %s", exc, exc_info=True)
        self.retry(exc=exc, countdown=30)
        raise


@celery_app.task
def run_evaluation_async(
    hypotheses: List[str],
    references: Optional[List[str]] = None,
    methods: Optional[List[List[str]]] = None,
):
    """Считает метрики решений (sync: внешних моделей не требуется)."""

    try:
        results = evaluate_solutions(
            hypotheses,
            references=references,
            methods=methods,
        )
        logger.info("Evaluation completed: %s", results)
        return results
    except Exception as exc:  # noqa: BLE001
        logger.error("Evaluation failed: %s", exc, exc_info=True)
        raise


@celery_app.task
def clear_old_cache(days: int = 30):
    """Удаляет записи кэша старше ``days`` дней."""

    async def _clear():
        async with AsyncSessionLocal() as session:
            cutoff = datetime.now(timezone.utc) - timedelta(days=days)
            stmt = delete(SolutionCache).where(SolutionCache.created_at < cutoff)
            result = await session.execute(stmt)
            await session.commit()
            deleted = result.rowcount or 0
            logger.info(
                "Cleared %d old cache entries (older than %d days)",
                deleted,
                days,
            )
            return {"deleted": deleted}

    try:
        return _run_async(_clear())
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to clear old cache: %s", exc, exc_info=True)
        raise


def _term_entry(raw: Mapping[str, Any]) -> Optional[KnowledgeEntry]:
    prepared = prepare_glossary_entry(raw)
    if prepared is None:
        return None
    return KnowledgeEntry(
        id=prepared["id"],
        kind=KIND_TERM,
        title=prepared["term"],
        text=prepared["definition"],
        industry=prepared["category"],
        source=prepared["source"],
    )


def _case_entry(raw: Mapping[str, Any]) -> Optional[KnowledgeEntry]:
    prepared = prepare_case_entry(raw)
    if prepared is None:
        return None
    return KnowledgeEntry(
        id=prepared["id"],
        kind=KIND_CASE,
        title=prepared["title"],
        text=prepared["problem_text"],
        solution=prepared["solution_text"],
        methods=prepared["methods"],
        industry=prepared["industry"],
        source=prepared["source"],
    )


@celery_app.task
def add_terms_bulk(entries: List[Dict[str, Any]]):
    """Пакетный импорт терминов ТРИЗ с последующей переиндексацией."""

    async def _add():
        knowledge_entries = []
        invalid = 0
        for raw in entries:
            entry = _term_entry(raw)
            if entry is None:
                invalid += 1
                continue
            knowledge_entries.append(entry)
        added = await knowledge_manager.add_many(knowledge_entries)
        return {
            "added": added,
            "invalid": invalid,
            "total": len(entries),
        }

    try:
        result = _run_async(_add())
        logger.info("Added %d TRIZ terms", result["added"])
    except Exception as exc:  # noqa: BLE001
        logger.error("Bulk term import failed: %s", exc, exc_info=True)
        raise

    if result["added"] > 0:
        index_knowledge.delay()
        logger.info(
            "Triggered knowledge reindex after inserting %d terms",
            result["added"],
        )
    return result


@celery_app.task
def add_cases_bulk(entries: List[Dict[str, Any]]):
    """Пакетный импорт кейсов с последующей переиндексацией."""

    async def _add():
        knowledge_entries = []
        invalid = 0
        for raw in entries:
            entry = _case_entry(raw)
            if entry is None:
                invalid += 1
                continue
            knowledge_entries.append(entry)
        added = await knowledge_manager.add_many(knowledge_entries)
        return {
            "added": added,
            "invalid": invalid,
            "total": len(entries),
        }

    try:
        result = _run_async(_add())
        logger.info("Added %d solution cases", result["added"])
    except Exception as exc:  # noqa: BLE001
        logger.error("Bulk case import failed: %s", exc, exc_info=True)
        raise

    if result["added"] > 0:
        index_knowledge.delay()
        logger.info(
            "Triggered knowledge reindex after inserting %d cases",
            result["added"],
        )
    return result

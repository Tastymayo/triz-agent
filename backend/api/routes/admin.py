# backend/api/routes/admin.py
"""Админ-CRUD базы знаний ТРИЗ и кэша решений.

Все эндпоинты закрыты ролью ``admin``. Импорт CSV идёт через
``knowledge_manager``: он использует ``INSERT ... ON CONFLICT DO NOTHING``
и возвращает точное число реально вставленных записей, поэтому повторный
импорт того же файла идемпотентен.
"""

from __future__ import annotations

import csv
import io
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import require_admin
from backend.core.exceptions import ImportFormatError, TRIZException
from backend.core.models import KIND_CASE, KIND_TERM, KnowledgeEntry
from backend.data.cache import cache_manager
from backend.data.knowledge_manager import knowledge_manager
from backend.db.models import SolutionCache
from backend.db.session import get_async_session
from backend.services.pipeline import entry_to_ref

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])

_TERM_COLUMNS = {"term", "definition"}
_CASE_COLUMNS = {"title", "problem_text", "solution_text"}
_MAX_REPORTED_ERRORS = 20


class TermCreate(BaseModel):
    term: str = Field(min_length=2, max_length=300)
    definition: str = Field(min_length=5)
    category: str = "general"
    source: Optional[str] = None


class CaseCreate(BaseModel):
    title: str = Field(min_length=3, max_length=500)
    problem_text: str = Field(min_length=10)
    solution_text: str = Field(min_length=5)
    methods: List[str] = Field(default_factory=list)
    industry: str = "general"
    source: Optional[str] = None


async def _read_csv(file: UploadFile, required: set[str]) -> List[Dict[str, str]]:
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise ImportFormatError("File must be CSV")

    content = await file.read()
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportFormatError("File must be UTF-8 encoded")

    reader = csv.DictReader(io.StringIO(text))
    fieldnames = set(reader.fieldnames or [])
    if not required.issubset(fieldnames):
        raise ImportFormatError(
            f"CSV must contain columns: {sorted(required)}; got: {sorted(fieldnames)}"
        )
    return [dict(row) for row in reader]


def _import_report(total: int, inserted: int) -> Dict[str, Any]:
    return {
        "status": "ok",
        "total": total,
        "added": inserted,
        "skipped": total - inserted,
    }


async def _import_terms_csv(file: UploadFile) -> Dict[str, Any]:
    rows = await _read_csv(file, _TERM_COLUMNS)
    entries = [
        KnowledgeEntry(
            id=None,
            kind=KIND_TERM,
            title=(row.get("term") or "").strip(),
            text=(row.get("definition") or "").strip(),
            industry=(row.get("category") or "general").strip() or "general",
            source=(row.get("source") or "").strip() or None,
        )
        for row in rows
        if (row.get("term") or "").strip() and (row.get("definition") or "").strip()
    ]
    inserted = await knowledge_manager.add_many(entries)
    return _import_report(len(rows), inserted)


async def _import_cases_csv(file: UploadFile) -> Dict[str, Any]:
    rows = await _read_csv(file, _CASE_COLUMNS)
    entries = [
        KnowledgeEntry(
            id=None,
            kind=KIND_CASE,
            title=(row.get("title") or "").strip(),
            text=(row.get("problem_text") or "").strip(),
            solution=(row.get("solution_text") or "").strip(),
            methods=(row.get("methods") or "").strip(),
            industry=(row.get("industry") or "general").strip() or "general",
            source=(row.get("source") or "").strip() or None,
        )
        for row in rows
        if (row.get("title") or "").strip()
        and (row.get("problem_text") or "").strip()
        and (row.get("solution_text") or "").strip()
    ]
    inserted = await knowledge_manager.add_many(entries)
    return _import_report(len(rows), inserted)


# ---------------------------------------------------------------------------
# Термины
# ---------------------------------------------------------------------------
@router.post("/terms/add", status_code=status.HTTP_201_CREATED)
async def add_term(term: TermCreate, _=Depends(require_admin)):
    try:
        inserted = await knowledge_manager.add_entry(
            KnowledgeEntry(
                id=None,
                kind=KIND_TERM,
                title=term.term,
                text=term.definition,
                industry=term.category,
                source=term.source,
            )
        )
        return {
            "status": "ok",
            "added": inserted,
            "message": f"Added: {term.term}" if inserted else "Already exists",
        }
    except TRIZException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to add term: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/terms/import-csv", status_code=status.HTTP_201_CREATED)
async def import_terms_csv(
    file: UploadFile = File(
        ...,
        description="CSV with columns: term,definition,category,source",
    ),
    _=Depends(require_admin),
):
    try:
        return await _import_terms_csv(file)
    except TRIZException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Terms CSV import failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"Import failed: {exc}")


@router.get("/terms/list")
async def list_terms(
    category: Optional[str] = None,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _=Depends(require_admin),
):
    try:
        entries = await knowledge_manager.list_all(
            kind=KIND_TERM, limit=limit, offset=offset, industry=category
        )
        total = await knowledge_manager.count(KIND_TERM)
        return {
            "entries": [entry_to_ref(entry) for entry in entries],
            "total": total,
            "limit": limit,
            "offset": offset,
        }
    except TRIZException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to list terms: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/terms/{entry_id}")
async def delete_term(entry_id: str, _=Depends(require_admin)):
    try:
        removed = await knowledge_manager.delete_entry(entry_id)
        if not removed:
            raise HTTPException(status_code=404, detail="Term not found")
        return {"status": "ok", "message": "Deleted"}
    except (TRIZException, HTTPException):
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to delete term: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# Кейсы
# ---------------------------------------------------------------------------
@router.post("/cases/add", status_code=status.HTTP_201_CREATED)
async def add_case(case: CaseCreate, _=Depends(require_admin)):
    try:
        inserted = await knowledge_manager.add_entry(
            KnowledgeEntry(
                id=None,
                kind=KIND_CASE,
                title=case.title,
                text=case.problem_text,
                solution=case.solution_text,
                methods=",".join(case.methods),
                industry=case.industry,
                source=case.source,
            )
        )
        return {
            "status": "ok",
            "added": inserted,
            "message": f"Added: {case.title}" if inserted else "Already exists",
        }
    except TRIZException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to add case: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/cases/import-csv", status_code=status.HTTP_201_CREATED)
async def import_cases_csv(
    file: UploadFile = File(
        ...,
        description=(
            "CSV with columns: title,problem_text,solution_text,methods,industry,source"
        ),
    ),
    _=Depends(require_admin),
):
    try:
        return await _import_cases_csv(file)
    except TRIZException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Cases CSV import failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"Import failed: {exc}")


@router.get("/cases/list")
async def list_cases(
    industry: Optional[str] = None,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _=Depends(require_admin),
):
    try:
        entries = await knowledge_manager.list_all(
            kind=KIND_CASE, limit=limit, offset=offset, industry=industry
        )
        total = await knowledge_manager.count(KIND_CASE)
        return {
            "entries": [entry_to_ref(entry) for entry in entries],
            "total": total,
            "limit": limit,
            "offset": offset,
        }
    except TRIZException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to list cases: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/cases/{entry_id}")
async def delete_case(entry_id: str, _=Depends(require_admin)):
    try:
        removed = await knowledge_manager.delete_entry(entry_id)
        if not removed:
            raise HTTPException(status_code=404, detail="Case not found")
        return {"status": "ok", "message": "Deleted"}
    except (TRIZException, HTTPException):
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to delete case: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# Кэш
# ---------------------------------------------------------------------------
@router.delete("/cache/clear")
async def clear_cache(
    eval_mode: Optional[str] = None,
    task_text: Optional[str] = None,
    _=Depends(require_admin),
):
    try:
        deleted = await cache_manager.clear_cache(
            eval_mode=eval_mode, task_text=task_text
        )
        return {"status": "ok", "deleted": deleted}
    except TRIZException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to clear cache: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/cache/stats")
async def cache_stats(
    session: AsyncSession = Depends(get_async_session),
    _=Depends(require_admin),
):
    try:
        total = await session.scalar(select(func.count()).select_from(SolutionCache))
        total_hits = (await session.scalar(select(func.sum(SolutionCache.hits)))) or 0
        return {"total_entries": total, "total_hits": total_hits}
    except TRIZException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to get cache stats: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))

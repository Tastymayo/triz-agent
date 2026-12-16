# backend/api/routes/translate.py
"""HTTP-слой перевода: одиночный, пакетный и ансамблевый перевод.

Также обслуживает память переводов (TM), глоссарий, историю, очередь
HITL и необязательные метрики. Вся логика — в
``backend.services.translation``.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.deps import get_current_user, require_editor
from backend.core.languages import (
    DEFAULT_SOURCE_LANGUAGE,
    DEFAULT_TARGET_LANGUAGE,
    LANGUAGES,
    TARGET_LANGUAGES,
    TRANSLATION_MODES,
    is_supported_language,
)
from backend.services import translation as service
from backend.db.models import User
from backend.db.session import get_async_session

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/translate", tags=["translate"])


# ---------------------------------------------------------------------------
# Модели запросов и ответов
# ---------------------------------------------------------------------------
def _validate_pair(source_lang: str, target_lang: str) -> None:
    if not is_supported_language(source_lang, allow_auto=True):
        raise ValueError(f"Unsupported source_lang: {source_lang}")
    if not is_supported_language(target_lang):
        raise ValueError(f"Unsupported target_lang: {target_lang}")


def _validate_mode(mode: str) -> str:
    if mode not in TRANSLATION_MODES:
        raise ValueError(
            f"Unknown mode: {mode}. Supported: {sorted(TRANSLATION_MODES)}"
        )
    return mode


class TranslationRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    source_lang: str = DEFAULT_SOURCE_LANGUAGE
    target_lang: str = DEFAULT_TARGET_LANGUAGE
    mode: str = "hybrid"
    model: Optional[str] = None
    use_tm: bool = True
    use_glossary: bool = True

    @field_validator("text")
    @classmethod
    def clean_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("text must not be empty")
        return cleaned

    @field_validator("source_lang", "target_lang")
    @classmethod
    def check_lang(cls, value: str, info) -> str:
        source = (
            value
            if info.field_name == "source_lang"
            else info.data.get("source_lang", DEFAULT_SOURCE_LANGUAGE)
        )
        target = value if info.field_name == "target_lang" else DEFAULT_TARGET_LANGUAGE
        _validate_pair(source, target)
        return value

    @field_validator("mode")
    @classmethod
    def check_mode(cls, value: str) -> str:
        return _validate_mode(value)


class TranslationBatchRequest(BaseModel):
    texts: List[str] = Field(min_length=1, max_length=50)
    source_lang: str = DEFAULT_SOURCE_LANGUAGE
    target_lang: str = DEFAULT_TARGET_LANGUAGE
    mode: str = "hybrid"
    model: Optional[str] = None
    use_tm: bool = True
    use_glossary: bool = True

    @field_validator("texts")
    @classmethod
    def clean_texts(cls, value: List[str]) -> List[str]:
        cleaned = [item.strip() for item in value]
        if any(not item for item in cleaned):
            raise ValueError("Each text must not be empty")
        if any(len(item) > 20000 for item in cleaned):
            raise ValueError("Each text must be at most 20000 characters")
        return cleaned

    @field_validator("source_lang", "target_lang")
    @classmethod
    def check_lang(cls, value: str, info) -> str:
        source = (
            value
            if info.field_name == "source_lang"
            else info.data.get("source_lang", DEFAULT_SOURCE_LANGUAGE)
        )
        target = value if info.field_name == "target_lang" else DEFAULT_TARGET_LANGUAGE
        _validate_pair(source, target)
        return value

    @field_validator("mode")
    @classmethod
    def check_mode(cls, value: str) -> str:
        return _validate_mode(value)


class TranslationEnsembleRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    models: Optional[List[str]] = Field(default=None, max_length=10)
    source_lang: str = DEFAULT_SOURCE_LANGUAGE
    target_lang: str = DEFAULT_TARGET_LANGUAGE
    mode: str = "full"
    use_tm: bool = True
    use_glossary: bool = True

    @field_validator("text")
    @classmethod
    def clean_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("text must not be empty")
        return cleaned

    @field_validator("models")
    @classmethod
    def clean_models(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        if value is None:
            return value
        cleaned = [name.strip() for name in value if name and name.strip()]
        if not cleaned:
            raise ValueError("models must contain at least one model name")
        return cleaned

    @field_validator("source_lang", "target_lang")
    @classmethod
    def check_lang(cls, value: str, info) -> str:
        source = (
            value
            if info.field_name == "source_lang"
            else info.data.get("source_lang", DEFAULT_SOURCE_LANGUAGE)
        )
        target = value if info.field_name == "target_lang" else DEFAULT_TARGET_LANGUAGE
        _validate_pair(source, target)
        return value

    @field_validator("mode")
    @classmethod
    def check_mode(cls, value: str) -> str:
        return _validate_mode(value)


class TranslationVariantModel(BaseModel):
    model: str
    translated_text: str
    quality_score: Optional[float] = None
    passed: bool = False
    reasons: List[str] = Field(default_factory=list)


class TranslationResponse(BaseModel):
    source_text: str
    translated_text: str
    source_lang: str
    detected_source_lang: str
    target_lang: str
    mode: str
    model_used: str
    attempts: int = 0
    quality_score: Optional[float] = None
    passed: bool = False
    reasons: List[str] = Field(default_factory=list)
    tm_hit: bool = False
    glossary_terms_used: List[str] = Field(default_factory=list)
    hitl_required: bool = False
    hitl_id: Optional[str] = None
    variants: List[TranslationVariantModel] = Field(default_factory=list)


class TranslationBatchResponse(BaseModel):
    items: List[TranslationResponse]
    total: int
    passed: int
    tm_hits: int
    hitl_required: int


class TranslationMemoryCreate(BaseModel):
    source_lang: str
    target_lang: str
    source_text: str = Field(min_length=1, max_length=20000)
    target_text: str = Field(min_length=1, max_length=20000)

    @field_validator("source_lang", "target_lang")
    @classmethod
    def check_langs(cls, value: str) -> str:
        if not is_supported_language(value):
            raise ValueError(f"Unsupported language: {value}")
        return value


class GlossaryCreate(BaseModel):
    source_lang: str
    target_lang: str
    source_term: str = Field(min_length=1, max_length=500)
    target_term: str = Field(min_length=1, max_length=500)
    note: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("source_lang", "target_lang")
    @classmethod
    def check_langs(cls, value: str) -> str:
        if not is_supported_language(value):
            raise ValueError(f"Unsupported language: {value}")
        return value

    @field_validator("source_term", "target_term")
    @classmethod
    def clean_term(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("term must not be empty")
        return cleaned


class HitlConfirmRequest(BaseModel):
    corrected_translation: str = Field(min_length=1, max_length=20000)

    @field_validator("corrected_translation")
    @classmethod
    def clean(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("corrected_translation must not be empty")
        return cleaned


def _transport_error(exc: Exception) -> HTTPException:
    if isinstance(exc, (httpx.TimeoutException, httpx.ReadTimeout)):
        return HTTPException(status_code=504, detail="Upstream timeout")
    if isinstance(exc, httpx.ConnectError):
        return HTTPException(status_code=502, detail="Upstream service unavailable")
    if isinstance(exc, httpx.HTTPStatusError):
        return HTTPException(
            status_code=502,
            detail=f"Upstream error: {exc.response.status_code}",
        )
    if isinstance(exc, RuntimeError):
        return HTTPException(status_code=502, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


async def _save_item_history(
    session: AsyncSession,
    user_id: str,
    result: Dict[str, Any],
) -> None:
    try:
        await service.save_history(session, user_id, result)
    except Exception as exc:  # noqa: BLE001 - история не должна ронять ответ
        logger.warning("Failed to save translation history: %s", exc)
        await session.rollback()


# ---------------------------------------------------------------------------
# Справочники
# ---------------------------------------------------------------------------
@router.get("/options")
async def get_options(current_user: User = Depends(get_current_user)) -> Dict[str, Any]:
    return {
        "languages": LANGUAGES,
        "target_languages": TARGET_LANGUAGES,
        "modes": [
            {"code": code, "label": label} for code, label in TRANSLATION_MODES.items()
        ],
        "models": service.available_models(),
        "default_source": DEFAULT_SOURCE_LANGUAGE,
        "default_target": DEFAULT_TARGET_LANGUAGE,
    }


# ---------------------------------------------------------------------------
# Перевод
# ---------------------------------------------------------------------------
@router.post("", response_model=TranslationResponse)
async def translate(
    request: TranslationRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> TranslationResponse:
    try:
        result = await service.perform_translation(
            session,
            text=request.text,
            source_lang=request.source_lang,
            target_lang=request.target_lang,
            mode=request.mode,
            model=request.model,
            use_tm=request.use_tm,
            use_glossary=request.use_glossary,
            user_id=current_user.id,
        )
        response = TranslationResponse(**result)
        await _save_item_history(session, current_user.id, response.model_dump())
        return response
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error("Translation failed: %s", exc, exc_info=True)
        raise _transport_error(exc)


@router.post("/batch", response_model=TranslationBatchResponse)
async def translate_batch(
    request: TranslationBatchRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> TranslationBatchResponse:
    try:
        result = await service.perform_translation_batch(
            session,
            texts=request.texts,
            source_lang=request.source_lang,
            target_lang=request.target_lang,
            mode=request.mode,
            model=request.model,
            use_tm=request.use_tm,
            use_glossary=request.use_glossary,
            user_id=current_user.id,
        )
        items = [TranslationResponse(**item) for item in result.get("items", [])]
        for item in items:
            await _save_item_history(session, current_user.id, item.model_dump())
        return TranslationBatchResponse(
            items=items,
            total=len(items),
            passed=sum(1 for item in items if item.passed),
            tm_hits=sum(1 for item in items if item.tm_hit),
            hitl_required=sum(1 for item in items if item.hitl_required),
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error("Batch translation failed: %s", exc, exc_info=True)
        raise _transport_error(exc)


@router.post("/ensemble", response_model=TranslationResponse)
async def translate_ensemble(
    request: TranslationEnsembleRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> TranslationResponse:
    try:
        result = await service.perform_translation_ensemble(
            session,
            text=request.text,
            models=request.models,
            source_lang=request.source_lang,
            target_lang=request.target_lang,
            mode=request.mode,
            use_tm=request.use_tm,
            use_glossary=request.use_glossary,
            user_id=current_user.id,
        )
        response = TranslationResponse(**result)
        await _save_item_history(session, current_user.id, response.model_dump())
        return response
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error("Ensemble translation failed: %s", exc, exc_info=True)
        raise _transport_error(exc)


# ---------------------------------------------------------------------------
# История
# ---------------------------------------------------------------------------
@router.get("/history")
async def get_history(
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, Any]:
    entries = await service.list_history(session, current_user.id, limit=limit)
    return {"entries": entries}


@router.delete("/history")
async def delete_history(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, Any]:
    deleted = await service.clear_history(session, current_user.id)
    return {"deleted": deleted}


# ---------------------------------------------------------------------------
# Память переводов
# ---------------------------------------------------------------------------
@router.get("/memory")
async def list_memory(
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None,
    query: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, Any]:
    return await service.list_tm_entries(
        session,
        source_lang=source_lang or None,
        target_lang=target_lang or None,
        query=query or None,
        limit=limit,
        offset=offset,
    )


@router.post("/memory")
async def add_memory(
    request: TranslationMemoryCreate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, Any]:
    if request.source_lang == request.target_lang:
        raise HTTPException(
            status_code=400, detail="source_lang and target_lang must differ"
        )
    entry = await service.store_tm_entry(
        session,
        source_text=request.source_text,
        target_text=request.target_text,
        source_lang=request.source_lang,
        target_lang=request.target_lang,
        quality=1.0,
        user_id=current_user.id,
    )
    return {
        "id": entry.id,
        "source_lang": entry.source_lang,
        "target_lang": entry.target_lang,
        "source_text": entry.source_text,
        "target_text": entry.target_text,
        "quality": entry.quality,
        "hits": entry.hits,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
    }


@router.delete("/memory/{entry_id}")
async def delete_memory(
    entry_id: str,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, Any]:
    deleted = await service.delete_tm_entry(session, entry_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="TM entry not found")
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Глоссарий
# ---------------------------------------------------------------------------
@router.get("/glossary")
async def list_glossary(
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None,
    query: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, Any]:
    return await service.list_glossary_entries(
        session,
        source_lang=source_lang or None,
        target_lang=target_lang or None,
        query=query or None,
        limit=limit,
        offset=offset,
    )


@router.post("/glossary")
async def add_glossary(
    request: GlossaryCreate,
    current_user: User = Depends(require_editor),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, Any]:
    if request.source_lang == request.target_lang:
        raise HTTPException(
            status_code=400, detail="source_lang and target_lang must differ"
        )
    entry = await service.add_glossary_entry(
        session,
        source_lang=request.source_lang,
        target_lang=request.target_lang,
        source_term=request.source_term,
        target_term=request.target_term,
        note=request.note,
    )
    return {
        "id": entry.id,
        "source_lang": entry.source_lang,
        "target_lang": entry.target_lang,
        "source_term": entry.source_term,
        "target_term": entry.target_term,
        "note": entry.note,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
    }


@router.delete("/glossary/{entry_id}")
async def delete_glossary(
    entry_id: str,
    current_user: User = Depends(require_editor),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, Any]:
    deleted = await service.delete_glossary_entry(session, entry_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Glossary entry not found")
    return {"deleted": True}


# ---------------------------------------------------------------------------
# HITL
# ---------------------------------------------------------------------------
@router.get("/hitl/stats")
async def hitl_stats(
    current_user: User = Depends(require_editor),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, int]:
    return await service.uncertain_stats(session)


@router.get("/hitl")
async def list_hitl(
    limit: int = Query(default=10, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None,
    current_user: User = Depends(require_editor),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, Any]:
    return await service.list_uncertain(
        session,
        limit=limit,
        offset=offset,
        source_lang=source_lang or None,
        target_lang=target_lang or None,
    )


@router.post("/hitl/{entry_id}/confirm")
async def confirm_hitl(
    entry_id: str,
    request: HitlConfirmRequest,
    current_user: User = Depends(require_editor),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, Any]:
    ok = await service.confirm_uncertain(
        session,
        entry_id,
        corrected_translation=request.corrected_translation,
        user_id=current_user.id,
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Pending translation not found")
    return {"status": "confirmed", "message": "Перевод подтверждён и сохранён в TM"}


@router.post("/hitl/{entry_id}/reject")
async def reject_hitl(
    entry_id: str,
    current_user: User = Depends(require_editor),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, Any]:
    ok = await service.reject_uncertain(session, entry_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Pending translation not found")
    return {"status": "rejected", "message": "Запись отклонена"}


# ---------------------------------------------------------------------------
# Метрики
# ---------------------------------------------------------------------------
@router.get("/metrics")
async def metrics(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> Dict[str, Any]:
    return await service.translation_metrics(session)

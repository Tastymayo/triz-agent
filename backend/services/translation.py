# backend/services/translation.py
"""Пайплайн перевода: LLM, глоссарий, память переводов и HITL.

Модуль повторяет идею ``backend.services.pipeline`` для другой задачи:
режим перевода выбирает, какие компоненты участвуют.

============  ==========  =========  ==================
режим         глоссарий   TM         попытки / HITL
============  ==========  =========  ==================
basic         нет         нет        1
glossary      да          нет        1
hybrid        да          да         2
full          да          да         3
============  ==========  =========  ==================

Качество перевода проверяется детерминированными эвристиками (пустой
ответ, совпадение с исходником, алфавит целевого языка, служебные
фразы модели, соблюдение глоссария). Если после всех попыток перевод
не прошёл проверку, запись попадает в очередь ``translation_uncertain``:
эксперт исправляет, выбирает вариант ансамбля или отклоняет запись.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import get_settings
from backend.core.languages import (
    DEFAULT_TARGET_LANGUAGE,
    TRANSLATION_MODES,
    expected_script,
    language_name,
)
from backend.db.models import (
    TranslationGlossaryDB,
    TranslationHistoryDB,
    TranslationMemoryDB,
    TranslationUncertainDB,
)
from backend.utils.llm_client import call_ollama_with_model

logger = logging.getLogger(__name__)
settings = get_settings()

_WHITESPACE_RE = re.compile(r"\s+")
_LETTER_RE = re.compile(r"[^\W\d_]", re.UNICODE)

_MODE_CONFIG: Dict[str, Dict[str, Any]] = {
    "basic": {"use_glossary": False, "use_tm": False, "attempts": 1},
    "glossary": {"use_glossary": True, "use_tm": False, "attempts": 1},
    "hybrid": {"use_glossary": True, "use_tm": True, "attempts": 2},
    "full": {"use_glossary": True, "use_tm": True, "attempts": 3},
}

_CRITICAL_REASONS = {
    "пустой перевод",
    "перевод совпадает с исходным текстом",
    "текст не на целевом языке",
}

_ARTIFACTS = (
    "вот перевод",
    "перевод:",
    "translation:",
    "as an ai",
    "i cannot",
    "i can't",
    "извините, но",
    "к сожалению, я не",
)


# ---------------------------------------------------------------------------
# Текст и языки
# ---------------------------------------------------------------------------
def normalize_text(text: str) -> str:
    """Нормализация для ключа TM: пробелы и регистр не важны."""

    return _WHITESPACE_RE.sub(" ", (text or "").strip()).casefold()


def text_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def _script_counts(text: str) -> Dict[str, int]:
    counts = {
        "cyrillic": 0,
        "latin": 0,
        "cjk": 0,
        "hangul": 0,
        "arabic": 0,
        "devanagari": 0,
        "other": 0,
    }
    for char in text or "":
        code = ord(char)
        if 0x0400 <= code <= 0x04FF:
            counts["cyrillic"] += 1
        elif 0x0041 <= code <= 0x024F:
            counts["latin"] += 1
        elif 0x3040 <= code <= 0x30FF or 0x4E00 <= code <= 0x9FFF:
            counts["cjk"] += 1
        elif 0xAC00 <= code <= 0xD7AF:
            counts["hangul"] += 1
        elif 0x0600 <= code <= 0x06FF:
            counts["arabic"] += 1
        elif 0x0900 <= code <= 0x097F:
            counts["devanagari"] += 1
        elif char.isalpha():
            counts["other"] += 1
    return counts


def detect_language(text: str) -> str:
    """Простое определение языка по алфавиту.

    Для перевода этого достаточно: серверу важно выбрать алфавит и
    подсказать модели исходный язык, а не определить диалект.
    """

    counts = _script_counts(text)
    if counts["cjk"]:
        # Хирагана/катакана — надёжный признак японского.
        if any(0x3040 <= ord(ch) <= 0x30FF for ch in text or ""):
            return "ja"
        return "zh"
    if counts["hangul"]:
        return "ko"
    if counts["arabic"]:
        return "ar"
    if counts["devanagari"]:
        return "hi"
    if counts["cyrillic"] >= max(counts["latin"], counts["other"]):
        return "ru"
    return "en"


def _matches_script(text: str, target_lang: str) -> bool:
    counts = _script_counts(text)
    expected = expected_script(target_lang)
    total = sum(counts.values())
    if total == 0:
        return False
    if expected == "cjk":
        # В японском тексте много каны, она уже учтена в cjk.
        return counts["cjk"] / total >= 0.25
    if expected == "hangul":
        return counts["hangul"] / total >= 0.25
    if expected == "arabic":
        return counts["arabic"] / total >= 0.25
    if expected == "devanagari":
        return counts["devanagari"] / total >= 0.25
    if expected == "cyrillic":
        return counts["cyrillic"] / total >= 0.45
    return counts["latin"] / total >= 0.45


# ---------------------------------------------------------------------------
# Оценка качества
# ---------------------------------------------------------------------------
def evaluate_translation(
    source_text: str,
    translation: str,
    source_lang: str,
    target_lang: str,
    glossary: Optional[Sequence[Tuple[str, str]]] = None,
) -> Tuple[float, bool, List[str]]:
    """Эвристическая оценка перевода ``(score, passed, reasons)``.

    Функция намеренно детерминирована: тесты не зависят от LLM, а
    пользователь получает объяснимую причину попадания в HITL.
    """

    reasons: List[str] = []
    score = 1.0
    text = (translation or "").strip()

    if len(text) < 2:
        return 0.0, False, ["пустой перевод"]

    if (
        source_lang
        and source_lang != target_lang
        and normalize_text(text) == normalize_text(source_text)
    ):
        reasons.append("перевод совпадает с исходным текстом")
        score -= 0.8

    lower = text.casefold()
    if any(artifact in lower[:160] for artifact in _ARTIFACTS):
        reasons.append("в ответе служебная фраза модели")
        score -= 0.35

    if text.startswith(("{", "[", "```")):
        reasons.append("ответ похож на JSON или разметку")
        score -= 0.25

    source_len = max(len((source_text or "").strip()), 1)
    ratio = len(text) / source_len
    if source_len >= 20 and ratio < 0.25:
        reasons.append("перевод слишком короткий")
        score -= 0.35
    elif ratio > 4.0:
        reasons.append("перевод подозрительно длинный")
        score -= 0.2

    if source_lang != target_lang and not _matches_script(text, target_lang):
        reasons.append("текст не на целевом языке")
        score -= 0.5

    if glossary:
        missing = [
            source_term
            for source_term, target_term in glossary
            if source_term.casefold() in (source_text or "").casefold()
            and target_term.casefold() not in lower
        ]
        if missing:
            shown = ", ".join(missing[:3])
            reasons.append(f"не использованы термины глоссария: {shown}")
            score -= min(0.5 * len(missing), 0.8)

    score = max(0.0, min(1.0, score))
    critical = any(reason in _CRITICAL_REASONS for reason in reasons)
    passed = score >= 0.6 and not critical
    return round(score, 3), passed, reasons


# ---------------------------------------------------------------------------
# Промпт
# ---------------------------------------------------------------------------
def _format_glossary(glossary: Sequence[Dict[str, str]]) -> str:
    lines = []
    for item in glossary:
        line = f"- {item['source_term']} → {item['target_term']}"
        if item.get("note"):
            line += f" ({item['note']})"
        lines.append(line)
    return "\n".join(lines)


def build_translation_prompt(
    text: str,
    source_lang: str,
    target_lang: str,
    glossary: Optional[Sequence[Dict[str, str]]] = None,
    feedback: Optional[Sequence[str]] = None,
) -> str:
    """Промпт перевода: только перевод, без пояснений и разметки."""

    source_name = language_name(source_lang)
    target_name = language_name(target_lang)
    prompt = (
        "Ты — профессиональный переводчик. "
        f"Переведи текст с языка «{source_name}» на язык «{target_name}».\n\n"
        f"Исходный текст:\n{text}\n"
    )
    if glossary:
        prompt += (
            "\nОбязательный глоссарий (используй указанные соответствия):\n"
            f"{_format_glossary(glossary)}\n"
        )
    if feedback:
        prompt += (
            "\nПредыдущая попытка не прошла проверку: "
            + "; ".join(feedback)
            + ". Исправь перевод.\n"
        )
    prompt += (
        "\nТребования:\n"
        "- переведи весь текст, не сокращая и не добавляя смысла;\n"
        "- сохрани абзацы, списки и порядок предложений;\n"
        "- используй термины глоссария строго в указанном переводе;\n"
        "- не добавляй пояснений, заголовков, кавычек и служебных пометок;\n"
        "- верни только перевод.\n"
        "\nПеревод:"
    )
    return prompt


def available_models() -> List[str]:
    """Модели для выбора в UI: основная + ансамбль без дублей."""

    names: List[str] = []
    for name in [settings.LLM_MODEL, *settings.ensemble_models_list]:
        cleaned = (name or "").replace("ollama/", "").strip()
        if cleaned and cleaned not in names:
            names.append(cleaned)
    return names


def _normalize_model(name: Optional[str]) -> str:
    return (name or settings.LLM_MODEL or "unknown").replace("ollama/", "").strip()


def _mode_config(mode: str) -> Dict[str, Any]:
    if mode not in _MODE_CONFIG:
        raise ValueError(
            f"Unknown translation mode='{mode}'. " f"Supported: {sorted(_MODE_CONFIG)}"
        )
    return _MODE_CONFIG[mode]


async def _generate_translation(
    prompt: str,
    model_name: str,
    temperature: float = 0.2,
) -> str:
    return await call_ollama_with_model(
        prompt,
        model_name,
        temperature=temperature,
        clean=True,
    )


# ---------------------------------------------------------------------------
# Память переводов
# ---------------------------------------------------------------------------
def _tm_to_dict(entry: TranslationMemoryDB) -> Dict[str, Any]:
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


async def get_tm_entry(
    session: AsyncSession,
    source_text: str,
    source_lang: str,
    target_lang: str,
    count_hit: bool = True,
) -> Optional[TranslationMemoryDB]:
    stmt = (
        select(TranslationMemoryDB)
        .where(
            TranslationMemoryDB.source_lang == source_lang,
            TranslationMemoryDB.target_lang == target_lang,
            TranslationMemoryDB.source_hash == text_hash(source_text),
        )
        .limit(1)
    )
    entry = (await session.execute(stmt)).scalar_one_or_none()
    if entry is not None and count_hit:
        entry.hits = (entry.hits or 0) + 1
        await session.commit()
    return entry


async def store_tm_entry(
    session: AsyncSession,
    source_text: str,
    target_text: str,
    source_lang: str,
    target_lang: str,
    quality: float = 1.0,
    user_id: Optional[str] = None,
) -> TranslationMemoryDB:
    """Добавить или обновить запись TM по точному ключу."""

    digest = text_hash(source_text)
    stmt = (
        select(TranslationMemoryDB)
        .where(
            TranslationMemoryDB.source_lang == source_lang,
            TranslationMemoryDB.target_lang == target_lang,
            TranslationMemoryDB.source_hash == digest,
        )
        .limit(1)
    )
    entry = (await session.execute(stmt)).scalar_one_or_none()
    if entry is None:
        entry = TranslationMemoryDB(
            source_lang=source_lang,
            target_lang=target_lang,
            source_hash=digest,
            source_text=(source_text or "").strip(),
            target_text=(target_text or "").strip(),
            quality=quality,
            created_by=user_id,
        )
        session.add(entry)
    else:
        entry.target_text = (target_text or "").strip()
        entry.quality = quality
    await session.commit()
    await session.refresh(entry)
    return entry


async def list_tm_entries(
    session: AsyncSession,
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None,
    query: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, Any]:
    filters = []
    if source_lang:
        filters.append(TranslationMemoryDB.source_lang == source_lang)
    if target_lang:
        filters.append(TranslationMemoryDB.target_lang == target_lang)

    stmt = select(TranslationMemoryDB)
    if filters:
        stmt = stmt.where(*filters)

    if query:
        # SQLite LIKE/lower() не умеет Unicode-регистр, поэтому поиск по
        # кириллице фильтруем в Python после выборки по языковой паре.
        needle = query.strip().casefold()
        rows = (
            (
                await session.execute(
                    stmt.order_by(TranslationMemoryDB.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        matched = [
            entry
            for entry in rows
            if needle in (entry.source_text or "").casefold()
            or needle in (entry.target_text or "").casefold()
        ]
        total = len(matched)
        entries = matched[offset : offset + limit]
        return {"entries": [_tm_to_dict(entry) for entry in entries], "total": total}

    count_stmt = select(func.count()).select_from(TranslationMemoryDB)
    if filters:
        count_stmt = count_stmt.where(*filters)
    total = int((await session.execute(count_stmt)).scalar_one())
    stmt = (
        stmt.order_by(TranslationMemoryDB.created_at.desc()).offset(offset).limit(limit)
    )
    entries = (await session.execute(stmt)).scalars().all()
    return {"entries": [_tm_to_dict(entry) for entry in entries], "total": total}


async def delete_tm_entry(session: AsyncSession, entry_id: str) -> bool:
    result = await session.execute(
        delete(TranslationMemoryDB).where(TranslationMemoryDB.id == entry_id)
    )
    await session.commit()
    return bool(result.rowcount)


# ---------------------------------------------------------------------------
# Глоссарий
# ---------------------------------------------------------------------------
def _glossary_to_dict(entry: TranslationGlossaryDB) -> Dict[str, Any]:
    return {
        "id": entry.id,
        "source_lang": entry.source_lang,
        "target_lang": entry.target_lang,
        "source_term": entry.source_term,
        "target_term": entry.target_term,
        "note": entry.note,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
    }


async def get_glossary_entries(
    session: AsyncSession,
    source_lang: str,
    target_lang: str,
    text: Optional[str] = None,
    limit: int = 40,
) -> List[Dict[str, str]]:
    stmt = (
        select(TranslationGlossaryDB)
        .where(
            TranslationGlossaryDB.source_lang == source_lang,
            TranslationGlossaryDB.target_lang == target_lang,
        )
        .order_by(TranslationGlossaryDB.source_term)
        .limit(500)
    )
    entries = (await session.execute(stmt)).scalars().all()
    if text:
        needle = text.casefold()
        entries = [
            entry for entry in entries if (entry.source_term or "").casefold() in needle
        ]
    return [
        {
            "source_term": entry.source_term,
            "target_term": entry.target_term,
            "note": entry.note or "",
        }
        for entry in entries[:limit]
    ]


async def list_glossary_entries(
    session: AsyncSession,
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None,
    query: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
) -> Dict[str, Any]:
    filters = []
    if source_lang:
        filters.append(TranslationGlossaryDB.source_lang == source_lang)
    if target_lang:
        filters.append(TranslationGlossaryDB.target_lang == target_lang)

    stmt = select(TranslationGlossaryDB)
    if filters:
        stmt = stmt.where(*filters)

    if query:
        needle = query.strip().casefold()
        rows = (
            (await session.execute(stmt.order_by(TranslationGlossaryDB.source_term)))
            .scalars()
            .all()
        )
        matched = [
            entry
            for entry in rows
            if needle in (entry.source_term or "").casefold()
            or needle in (entry.target_term or "").casefold()
        ]
        total = len(matched)
        entries = matched[offset : offset + limit]
        return {
            "entries": [_glossary_to_dict(entry) for entry in entries],
            "total": total,
        }

    count_stmt = select(func.count()).select_from(TranslationGlossaryDB)
    if filters:
        count_stmt = count_stmt.where(*filters)
    total = int((await session.execute(count_stmt)).scalar_one())
    stmt = stmt.order_by(TranslationGlossaryDB.source_term).offset(offset).limit(limit)
    entries = (await session.execute(stmt)).scalars().all()
    return {
        "entries": [_glossary_to_dict(entry) for entry in entries],
        "total": total,
    }


async def add_glossary_entry(
    session: AsyncSession,
    source_lang: str,
    target_lang: str,
    source_term: str,
    target_term: str,
    note: Optional[str] = None,
) -> TranslationGlossaryDB:
    stmt = (
        select(TranslationGlossaryDB)
        .where(
            TranslationGlossaryDB.source_lang == source_lang,
            TranslationGlossaryDB.target_lang == target_lang,
            TranslationGlossaryDB.source_term == source_term,
        )
        .limit(1)
    )
    entry = (await session.execute(stmt)).scalar_one_or_none()
    if entry is None:
        entry = TranslationGlossaryDB(
            source_lang=source_lang,
            target_lang=target_lang,
            source_term=source_term,
            target_term=target_term,
            note=note or None,
        )
        session.add(entry)
    else:
        entry.target_term = target_term
        entry.note = note or None
    await session.commit()
    await session.refresh(entry)
    return entry


async def delete_glossary_entry(session: AsyncSession, entry_id: str) -> bool:
    result = await session.execute(
        delete(TranslationGlossaryDB).where(TranslationGlossaryDB.id == entry_id)
    )
    await session.commit()
    return bool(result.rowcount)


# ---------------------------------------------------------------------------
# HITL
# ---------------------------------------------------------------------------
def _uncertain_to_dict(entry: TranslationUncertainDB) -> Dict[str, Any]:
    try:
        variants = json.loads(entry.variants_json or "[]")
    except ValueError:
        variants = []
    try:
        reasons = json.loads(entry.reasons_json or "[]")
    except ValueError:
        reasons = []
    return {
        "id": entry.id,
        "source_text": entry.source_text,
        "source_lang": entry.source_lang,
        "target_lang": entry.target_lang,
        "mode": entry.mode,
        "model_used": entry.model_used,
        "proposed_translation": entry.proposed_translation,
        "variants": variants,
        "attempts": entry.attempts,
        "quality_score": entry.quality_score,
        "reasons": reasons,
        "status": entry.status,
        "corrected_translation": entry.corrected_translation,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
    }


async def queue_uncertain(
    session: AsyncSession,
    source_text: str,
    source_lang: str,
    target_lang: str,
    proposed_translation: str,
    mode: str,
    model_used: str,
    attempts: int,
    quality_score: Optional[float],
    reasons: Sequence[str],
    variants: Optional[Sequence[Dict[str, Any]]] = None,
    user_id: Optional[str] = None,
) -> str:
    """Поставить перевод в очередь; повторный запрос обновляет запись."""

    digest = text_hash(source_text)
    stmt = (
        select(TranslationUncertainDB)
        .where(
            TranslationUncertainDB.source_hash == digest,
            TranslationUncertainDB.source_lang == source_lang,
            TranslationUncertainDB.target_lang == target_lang,
            TranslationUncertainDB.status == "pending",
        )
        .limit(1)
    )
    entry = (await session.execute(stmt)).scalar_one_or_none()
    if entry is None:
        entry = TranslationUncertainDB(
            user_id=user_id,
            source_hash=digest,
            source_text=(source_text or "").strip(),
            source_lang=source_lang,
            target_lang=target_lang,
            mode=mode,
            model_used=model_used,
            proposed_translation=(proposed_translation or "").strip(),
            attempts=attempts,
            quality_score=quality_score,
            reasons_json=json.dumps(list(reasons), ensure_ascii=False),
            variants_json=json.dumps(list(variants or []), ensure_ascii=False),
            status="pending",
        )
        session.add(entry)
    else:
        entry.proposed_translation = (proposed_translation or "").strip()
        entry.mode = mode
        entry.model_used = model_used
        entry.attempts = attempts
        entry.quality_score = quality_score
        entry.reasons_json = json.dumps(list(reasons), ensure_ascii=False)
        entry.variants_json = json.dumps(list(variants or []), ensure_ascii=False)
        if user_id:
            entry.user_id = user_id
    await session.commit()
    await session.refresh(entry)
    logger.info("Translation queued for HITL: %s", entry.id)
    return entry.id


async def list_uncertain(
    session: AsyncSession,
    limit: int = 10,
    offset: int = 0,
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None,
) -> Dict[str, Any]:
    filters = [TranslationUncertainDB.status == "pending"]
    if source_lang:
        filters.append(TranslationUncertainDB.source_lang == source_lang)
    if target_lang:
        filters.append(TranslationUncertainDB.target_lang == target_lang)

    count_stmt = (
        select(func.count()).select_from(TranslationUncertainDB).where(*filters)
    )
    total = int((await session.execute(count_stmt)).scalar_one())
    stmt = (
        select(TranslationUncertainDB)
        .where(*filters)
        .order_by(TranslationUncertainDB.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    entries = (await session.execute(stmt)).scalars().all()
    return {
        "examples": [_uncertain_to_dict(entry) for entry in entries],
        "total": total,
    }


async def uncertain_stats(session: AsyncSession) -> Dict[str, int]:
    stmt = select(TranslationUncertainDB.status, func.count()).group_by(
        TranslationUncertainDB.status
    )
    rows = (await session.execute(stmt)).all()
    stats = {"pending": 0, "confirmed": 0, "rejected": 0}
    for status, count in rows:
        stats[status] = int(count)
    return stats


async def confirm_uncertain(
    session: AsyncSession,
    entry_id: str,
    corrected_translation: str,
    user_id: Optional[str] = None,
) -> bool:
    stmt = (
        select(TranslationUncertainDB)
        .where(
            TranslationUncertainDB.id == entry_id,
            TranslationUncertainDB.status == "pending",
        )
        .limit(1)
    )
    entry = (await session.execute(stmt)).scalar_one_or_none()
    if entry is None:
        return False

    entry.corrected_translation = corrected_translation.strip()
    entry.status = "confirmed"
    entry.resolved_at = datetime.now(timezone.utc)

    # Подтверждённый экспертом перевод сразу становится записью TM.
    await store_tm_entry(
        session,
        source_text=entry.source_text,
        target_text=corrected_translation,
        source_lang=entry.source_lang,
        target_lang=entry.target_lang,
        quality=1.0,
        user_id=user_id,
    )
    await session.commit()
    return True


async def reject_uncertain(session: AsyncSession, entry_id: str) -> bool:
    stmt = (
        select(TranslationUncertainDB)
        .where(
            TranslationUncertainDB.id == entry_id,
            TranslationUncertainDB.status == "pending",
        )
        .limit(1)
    )
    entry = (await session.execute(stmt)).scalar_one_or_none()
    if entry is None:
        return False
    entry.status = "rejected"
    entry.resolved_at = datetime.now(timezone.utc)
    await session.commit()
    return True


# ---------------------------------------------------------------------------
# История
# ---------------------------------------------------------------------------
async def save_history(
    session: AsyncSession,
    user_id: str,
    result: Dict[str, Any],
) -> TranslationHistoryDB:
    entry = TranslationHistoryDB(
        user_id=user_id,
        source_text=result.get("source_text") or "",
        source_lang=result.get("detected_source_lang")
        or result.get("source_lang")
        or "auto",
        target_lang=result.get("target_lang") or DEFAULT_TARGET_LANGUAGE,
        mode=result.get("mode") or "hybrid",
        model_used=result.get("model_used") or "unknown",
        translated_text=result.get("translated_text") or "",
        quality_score=result.get("quality_score"),
        tm_hit=bool(result.get("tm_hit")),
        hitl_required=bool(result.get("hitl_required")),
        result_json=json.dumps(result, ensure_ascii=False),
    )
    session.add(entry)
    await session.commit()
    return entry


async def list_history(
    session: AsyncSession,
    user_id: str,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    stmt = (
        select(TranslationHistoryDB)
        .where(TranslationHistoryDB.user_id == user_id)
        .order_by(TranslationHistoryDB.created_at.desc())
        .limit(limit)
    )
    entries = (await session.execute(stmt)).scalars().all()
    result = []
    for entry in entries:
        try:
            payload = json.loads(entry.result_json or "{}")
        except ValueError:
            payload = {}
        result.append(
            {
                "id": entry.id,
                "source_text": entry.source_text,
                "source_lang": entry.source_lang,
                "target_lang": entry.target_lang,
                "mode": entry.mode,
                "model_used": entry.model_used,
                "translated_text": entry.translated_text,
                "quality_score": entry.quality_score,
                "tm_hit": entry.tm_hit,
                "hitl_required": entry.hitl_required,
                "result": payload,
                "created_at": (
                    entry.created_at.isoformat() if entry.created_at else None
                ),
            }
        )
    return result


async def clear_history(session: AsyncSession, user_id: str) -> int:
    result = await session.execute(
        delete(TranslationHistoryDB).where(TranslationHistoryDB.user_id == user_id)
    )
    await session.commit()
    return int(result.rowcount or 0)


# ---------------------------------------------------------------------------
# Метрики
# ---------------------------------------------------------------------------
async def translation_metrics(session: AsyncSession) -> Dict[str, Any]:
    total = int(
        (
            await session.execute(
                select(func.count()).select_from(TranslationHistoryDB)
            )
        ).scalar_one()
    )
    tm_hits = int(
        (
            await session.execute(
                select(func.count())
                .select_from(TranslationHistoryDB)
                .where(TranslationHistoryDB.tm_hit.is_(True))
            )
        ).scalar_one()
    )
    hitl_required = int(
        (
            await session.execute(
                select(func.count())
                .select_from(TranslationHistoryDB)
                .where(TranslationHistoryDB.hitl_required.is_(True))
            )
        ).scalar_one()
    )
    avg_quality = (
        await session.execute(select(func.avg(TranslationHistoryDB.quality_score)))
    ).scalar_one()
    tm_entries = int(
        (
            await session.execute(select(func.count()).select_from(TranslationMemoryDB))
        ).scalar_one()
    )
    glossary_entries = int(
        (
            await session.execute(
                select(func.count()).select_from(TranslationGlossaryDB)
            )
        ).scalar_one()
    )
    pair_stmt = (
        select(
            TranslationHistoryDB.source_lang,
            TranslationHistoryDB.target_lang,
            func.count(),
        )
        .group_by(TranslationHistoryDB.source_lang, TranslationHistoryDB.target_lang)
        .order_by(func.count().desc())
    )
    pairs = [
        {"source_lang": source, "target_lang": target, "count": int(count)}
        for source, target, count in (await session.execute(pair_stmt)).all()
    ]
    stats = await uncertain_stats(session)
    return {
        "total_translations": total,
        "tm_hits": tm_hits,
        "hitl_required": hitl_required,
        "avg_quality": (
            round(float(avg_quality), 3) if avg_quality is not None else None
        ),
        "tm_entries": tm_entries,
        "glossary_entries": glossary_entries,
        "hitl": stats,
        "pairs": pairs,
        "modes": list(TRANSLATION_MODES),
    }


# ---------------------------------------------------------------------------
# Основной сценарий
# ---------------------------------------------------------------------------
def _base_result(
    text: str,
    source_lang: str,
    target_lang: str,
    mode: str,
    model_used: str,
) -> Dict[str, Any]:
    return {
        "source_text": text,
        "translated_text": "",
        "source_lang": source_lang,
        "detected_source_lang": source_lang,
        "target_lang": target_lang,
        "mode": mode,
        "model_used": model_used,
        "attempts": 0,
        "quality_score": None,
        "passed": False,
        "reasons": [],
        "tm_hit": False,
        "glossary_terms_used": [],
        "hitl_required": False,
        "hitl_id": None,
        "variants": [],
    }


async def perform_translation(
    session: AsyncSession,
    text: str,
    source_lang: str = "auto",
    target_lang: str = DEFAULT_TARGET_LANGUAGE,
    mode: str = "hybrid",
    model: Optional[str] = None,
    use_tm: bool = True,
    use_glossary: bool = True,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Перевести один текст и вернуть полный результат пайплайна."""

    mode_config = _mode_config(mode)
    source_lang = source_lang or "auto"
    detected = detect_language(text) if source_lang == "auto" else source_lang
    model_used = _normalize_model(model)
    result = _base_result(text, source_lang, target_lang, mode, model_used)
    result["detected_source_lang"] = detected

    if detected == target_lang:
        # Переводить нечего: возвращаем исходник как валидный результат.
        result.update(
            translated_text=text,
            quality_score=1.0,
            passed=True,
            attempts=0,
        )
        return result

    tm_allowed = use_tm and mode_config["use_tm"]
    if tm_allowed:
        tm_entry = await get_tm_entry(session, text, detected, target_lang)
        if tm_entry is not None:
            result.update(
                translated_text=tm_entry.target_text,
                quality_score=1.0,
                passed=True,
                tm_hit=True,
                attempts=0,
            )
            return result

    glossary: List[Dict[str, str]] = []
    if use_glossary and mode_config["use_glossary"]:
        glossary = await get_glossary_entries(session, detected, target_lang, text=text)
    result["glossary_terms_used"] = [item["source_term"] for item in glossary]

    glossary_pairs = [(item["source_term"], item["target_term"]) for item in glossary]
    feedback: List[str] = []
    attempts_allowed = int(mode_config["attempts"])
    translation = ""
    score = 0.0
    reasons: List[str] = []

    for attempt in range(1, attempts_allowed + 1):
        prompt = build_translation_prompt(
            text,
            detected,
            target_lang,
            glossary=glossary,
            feedback=feedback,
        )
        translation = await _generate_translation(
            prompt,
            model_used,
            temperature=0.2 if attempt == 1 else 0.1,
        )
        score, passed, reasons = evaluate_translation(
            text,
            translation,
            detected,
            target_lang,
            glossary=glossary_pairs,
        )
        result.update(
            translated_text=translation,
            quality_score=score,
            passed=passed,
            reasons=reasons,
            attempts=attempt,
        )
        if passed:
            break
        feedback = reasons

    if result["passed"]:
        if tm_allowed and translation.strip():
            await store_tm_entry(
                session,
                source_text=text,
                target_text=translation,
                source_lang=detected,
                target_lang=target_lang,
                quality=score,
                user_id=user_id,
            )
        return result

    hitl_id = await queue_uncertain(
        session,
        source_text=text,
        source_lang=detected,
        target_lang=target_lang,
        proposed_translation=translation,
        mode=mode,
        model_used=model_used,
        attempts=int(result["attempts"]),
        quality_score=score,
        reasons=reasons,
        user_id=user_id,
    )
    result["hitl_required"] = True
    result["hitl_id"] = hitl_id
    return result


async def perform_translation_batch(
    session: AsyncSession,
    texts: Sequence[str],
    source_lang: str = "auto",
    target_lang: str = DEFAULT_TARGET_LANGUAGE,
    mode: str = "hybrid",
    model: Optional[str] = None,
    use_tm: bool = True,
    use_glossary: bool = True,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Последовательный перевод пачки: одна сессия БД без гонок."""

    items: List[Dict[str, Any]] = []
    for text in texts:
        items.append(
            await perform_translation(
                session,
                text=text,
                source_lang=source_lang,
                target_lang=target_lang,
                mode=mode,
                model=model,
                use_tm=use_tm,
                use_glossary=use_glossary,
                user_id=user_id,
            )
        )

    return {
        "items": items,
        "total": len(items),
        "passed": sum(1 for item in items if item["passed"]),
        "tm_hits": sum(1 for item in items if item["tm_hit"]),
        "hitl_required": sum(1 for item in items if item["hitl_required"]),
    }


def _best_variant(variants: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    return max(
        variants,
        key=lambda item: (
            bool(item.get("passed")),
            float(item.get("quality_score") or 0.0),
            len(item.get("translated_text") or ""),
        ),
    )


async def perform_translation_ensemble(
    session: AsyncSession,
    text: str,
    models: Optional[Sequence[str]] = None,
    source_lang: str = "auto",
    target_lang: str = DEFAULT_TARGET_LANGUAGE,
    mode: str = "full",
    use_tm: bool = True,
    use_glossary: bool = True,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Перевод несколькими моделями и выбор лучшего варианта."""

    model_names = [
        _normalize_model(name) for name in (models or available_models()) if name
    ]
    if not model_names:
        raise ValueError("No models specified")

    mode_config = _mode_config(mode)
    source_lang = source_lang or "auto"
    detected = detect_language(text) if source_lang == "auto" else source_lang
    result = _base_result(text, source_lang, target_lang, mode, model_names[0])
    result["detected_source_lang"] = detected

    if detected == target_lang:
        result.update(
            translated_text=text,
            quality_score=1.0,
            passed=True,
            attempts=0,
            variants=[
                {
                    "model": name,
                    "translated_text": text,
                    "quality_score": 1.0,
                    "passed": True,
                    "reasons": [],
                }
                for name in model_names
            ],
            best_model=model_names[0],
        )
        return result

    tm_allowed = use_tm and mode_config["use_tm"]
    if tm_allowed:
        tm_entry = await get_tm_entry(session, text, detected, target_lang)
        if tm_entry is not None:
            result.update(
                translated_text=tm_entry.target_text,
                quality_score=1.0,
                passed=True,
                tm_hit=True,
                attempts=0,
                best_model="tm",
                variants=[
                    {
                        "model": "tm",
                        "translated_text": tm_entry.target_text,
                        "quality_score": 1.0,
                        "passed": True,
                        "reasons": [],
                    }
                ],
            )
            return result

    glossary: List[Dict[str, str]] = []
    if use_glossary and mode_config["use_glossary"]:
        glossary = await get_glossary_entries(session, detected, target_lang, text=text)
    result["glossary_terms_used"] = [item["source_term"] for item in glossary]
    glossary_pairs = [(item["source_term"], item["target_term"]) for item in glossary]

    prompt = build_translation_prompt(
        text,
        detected,
        target_lang,
        glossary=glossary,
    )
    outcomes = await asyncio.gather(
        *[_generate_translation(prompt, name, temperature=0.2) for name in model_names],
        return_exceptions=True,
    )

    variants: List[Dict[str, Any]] = []
    for name, outcome in zip(model_names, outcomes):
        if isinstance(outcome, Exception):
            logger.error("Ensemble translation model %s failed: %s", name, outcome)
            continue
        score, passed, reasons = evaluate_translation(
            text,
            outcome,
            detected,
            target_lang,
            glossary=glossary_pairs,
        )
        variants.append(
            {
                "model": name,
                "translated_text": outcome,
                "quality_score": score,
                "passed": passed,
                "reasons": reasons,
            }
        )

    if not variants:
        raise RuntimeError("All ensemble models failed to produce a translation")

    best = _best_variant(variants)
    result.update(
        translated_text=best["translated_text"],
        quality_score=best["quality_score"],
        passed=best["passed"],
        reasons=best["reasons"],
        attempts=1,
        variants=variants,
        best_model=best["model"],
        model_used=best["model"],
    )

    if best["passed"]:
        if tm_allowed and best["translated_text"].strip():
            await store_tm_entry(
                session,
                source_text=text,
                target_text=best["translated_text"],
                source_lang=detected,
                target_lang=target_lang,
                quality=best["quality_score"],
                user_id=user_id,
            )
        return result

    hitl_id = await queue_uncertain(
        session,
        source_text=text,
        source_lang=detected,
        target_lang=target_lang,
        proposed_translation=best["translated_text"],
        mode=mode,
        model_used=best["model"],
        attempts=1,
        quality_score=best["quality_score"],
        reasons=best["reasons"],
        variants=variants,
        user_id=user_id,
    )
    result["hitl_required"] = True
    result["hitl_id"] = hitl_id
    return result

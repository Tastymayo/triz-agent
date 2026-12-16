# backend/core/languages.py
"""Языки и режимы перевода.

Справочник общий для API и Streamlit: коды языков совпадают с ISO 639-1,
режимы — с ablation-режимами пайплайна перевода. ``auto`` допустим только
для исходного языка: целевой язык всегда должен быть конкретным.
"""

from __future__ import annotations

from typing import Dict, List

LANGUAGES: Dict[str, str] = {
    "auto": "Определить автоматически",
    "ru": "Русский",
    "en": "Английский",
    "de": "Немецкий",
    "fr": "Французский",
    "es": "Испанский",
    "it": "Итальянский",
    "pt": "Португальский",
    "zh": "Китайский",
    "ja": "Японский",
    "ko": "Корейский",
    "ar": "Арабский",
    "tr": "Турецкий",
    "uk": "Украинский",
    "kk": "Казахский",
    "pl": "Польский",
    "nl": "Нидерландский",
    "hi": "Хинди",
}

TARGET_LANGUAGES: Dict[str, str] = {
    code: name for code, name in LANGUAGES.items() if code != "auto"
}

TRANSLATION_MODES: Dict[str, str] = {
    "basic": "Базовый — только LLM",
    "glossary": "С глоссарием",
    "hybrid": "Гибридный — глоссарий и память переводов",
    "full": "Полный — TM, глоссарий и повторные попытки",
}

DEFAULT_SOURCE_LANGUAGE = "auto"
DEFAULT_TARGET_LANGUAGE = "ru"

# Целевой алфавит: используется эвристической проверкой качества перевода.
_SCRIPT_BY_LANGUAGE = {
    "ru": "cyrillic",
    "uk": "cyrillic",
    "kk": "cyrillic",
    "bg": "cyrillic",
    "sr": "cyrillic",
    "zh": "cjk",
    "ja": "cjk",
    "ko": "hangul",
    "ar": "arabic",
    "fa": "arabic",
    "ur": "arabic",
    "hi": "devanagari",
}


def language_name(code: str) -> str:
    """Человекочитаемое название языка (сам код, если он неизвестен)."""

    return LANGUAGES.get(code, code)


def is_supported_language(code: str, allow_auto: bool = False) -> bool:
    if code == "auto":
        return allow_auto
    return code in TARGET_LANGUAGES


def expected_script(code: str) -> str:
    """Ожидаемый алфавит целевого языка (``latin`` по умолчанию)."""

    return _SCRIPT_BY_LANGUAGE.get(code, "latin")


def language_codes(allow_auto: bool = False) -> List[str]:
    return list(LANGUAGES) if allow_auto else list(TARGET_LANGUAGES)

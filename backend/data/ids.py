# backend/data/ids.py
"""Детерминированные идентификаторы записей базы знаний.

Импорт должен быть идемпотентным: повторный запуск скрипта не создаёт
дубликаты. Поэтому id не генерируется случайно, а вычисляется из
естественного ключа записи:

- термин: ``<category>|<sha256(term)[:16]>``;
- кейс:   ``<industry>|<sha256(title)[:16]>``.

Схема БД (Этап 3) уже рассчитана на такие id и на
``INSERT ... ON CONFLICT (id) DO NOTHING``.
"""

from __future__ import annotations

import hashlib
import re
from typing import Final

_WHITESPACE_RE: Final = re.compile(r"\s+")
_HASH_LENGTH: Final = 16


def normalize_key(text: str) -> str:
    """Нормализует естественный ключ перед хешированием.

    Приводит регистр к нижнему, схлопывает пробелы и обрезает края.
    Этого достаточно, чтобы ``"Дробление"`` и ``" дробление "``
    считались одной записью.
    """

    if not isinstance(text, str):
        raise TypeError("key must be a string")
    return _WHITESPACE_RE.sub(" ", text).strip().casefold()


def make_id(prefix: str, key: str) -> str:
    """Собирает id вида ``prefix|<16 hex>``."""

    normalized = normalize_key(key)
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return f"{prefix}|{digest[:_HASH_LENGTH]}"


def make_term_id(category: str, term: str) -> str:
    """Id термина глоссария."""

    return make_id(category or "general", term)


def make_case_id(industry: str, title: str) -> str:
    """Id кейса решения."""

    return make_id(industry or "general", title)

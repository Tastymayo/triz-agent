# backend/utils/llm_processing.py
"""
Очистка «сырого» ответа LLM перед сохранением решения.

Модели регулярно возвращают не чистый текст, а JSON-обёртку,
Markdown-блок, префикс «Решение:», вступительные фразы или
китайскую пунктуацию. Всё это вычищается здесь, чтобы Editor
сравнивал осмысленный текст, а не обёртки.
"""

import json
import logging
import re

from backend.core.constants import TRIZ_METHODS

logger = logging.getLogger(__name__)

_METHOD_IDS = tuple(sorted(TRIZ_METHODS, key=len, reverse=True))
_METHOD_ID_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    + "|".join(re.escape(item) for item in _METHOD_IDS)
    + r")(?![A-Za-z0-9_])",
    re.IGNORECASE,
)

_TOKENIZER_ARTEFACT_RE = re.compile(
    r"(?:LBLBLB|YYZBB|CCWCC|XXZXX)[A-Z_]*",
    re.IGNORECASE,
)

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")

_CJK_PUNCT_RE = re.compile(r"[\u3000-\u303F\uFF00-\uFFEF]")

# Ключи, под которыми LLM может отдать текст решения.
_SOLUTION_KEYS = ("solution", "text", "response", "answer", "ответ", "решение")


def _extract_from_json(raw: str) -> str:
    """Возвращает строку из JSON-объекта или исходный текст."""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, AttributeError):
        logger.debug("Response is not a single JSON object, trying other formats")
        return raw

    if not isinstance(data, dict):
        logger.debug("JSON is not an object, keeping original response")
        return raw

    for key in _SOLUTION_KEYS:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()

    logger.warning("JSON has no known solution key, keeping original response")
    return raw


def humanize_method_ids(text: str) -> str:
    """Заменяет машинные id методов ТРИЗ на русские названия.

    Модель иногда переписывает в ответ технические идентификаторы из
    промпта (``ifr``, ``principles_40``). Пользователю нужны названия
    методов, а не ключи каталога.
    """

    if not text:
        return text

    for method, title in TRIZ_METHODS.items():
        token = rf"(?<![A-Za-z0-9_]){re.escape(method)}(?![A-Za-z0-9_])"
        escaped_title = re.escape(title)
        text = re.sub(
            rf"{token}\s*[—–\-:]\s*{escaped_title}",
            title,
            text,
            flags=re.IGNORECASE,
        )
        text = re.sub(
            rf"{token}\s*\(\s*{escaped_title}\s*\)",
            title,
            text,
            flags=re.IGNORECASE,
        )

    return _METHOD_ID_RE.sub(
        lambda match: TRIZ_METHODS.get(match.group(0).lower(), match.group(0)),
        text,
    )


def clean_solution(raw: str) -> str:
    """Нормализует ответ LLM: JSON, Markdown, префиксы, meta, CJK."""
    if not raw:
        return ""

    original = raw

    # 1. Одиночный JSON-объект.
    raw = _extract_from_json(raw)

    # 2. ```json ... ``` блок.
    json_match = re.search(r"```json\s*(\{.*?\})\s*```", raw, re.DOTALL)
    if json_match:
        raw = _extract_from_json(json_match.group(1))

    # 3. XML-обёртка.
    xml_match = re.search(r"<[^>]+>(.*?)</[^>]+>", raw, re.DOTALL)
    if xml_match:
        raw = xml_match.group(1).strip()

    # 4. Префиксы в начале ответа.
    prefixes = [
        r"^Solution\s*\([^)]*\)\s*:\s*",
        r"^Solution\s*:\s*",
        r"^Here is the solution\s*:\s*",
        r"^Исправленное решение\s*:\s*",
        r"^Решение\s*:\s*",
        r"^Ответ\s*:\s*",
        r"^Result\s*:\s*",
    ]
    for pattern in prefixes:
        raw = re.sub(pattern, "", raw, flags=re.IGNORECASE)

    # 5. Вступительные/meta-строки.
    lines = raw.split("\n")
    filtered_lines = []
    meta_re = re.compile(
        r"^(I am|I'm|Note:|Here is|Let me|Sure|Of course|As an AI|"
        r"I'll|I will|My response|The solution is|"
        r"Как ИИ|Конечно|Вот решение|Примечание:)",
        re.IGNORECASE,
    )
    for line in lines:
        if meta_re.match(line.strip()):
            continue
        filtered_lines.append(line)
    raw = "\n".join(filtered_lines).strip()

    # 6. Обрамляющие кавычки.
    raw = raw.strip(" \"'«»")

    # 7. Артефакты токенизатора.
    if _TOKENIZER_ARTEFACT_RE.search(raw):
        logger.warning("Tokenizer artefact detected in output")
        raw = _TOKENIZER_ARTEFACT_RE.sub("", raw).strip()

    # 8. Иероглифы в русскоязычном решении.
    if _CJK_RE.search(raw):
        logger.warning("CJK characters detected in output")
        raw = _CJK_RE.sub("", raw).strip()

    # 9. Китайская пунктуация.
    if _CJK_PUNCT_RE.search(raw):
        logger.warning("CJK punctuation detected in output")
        raw = _CJK_PUNCT_RE.sub("", raw).strip()

    # 10. Машинные id методов ТРИЗ → русские названия.
    raw = humanize_method_ids(raw).strip()

    if not raw:
        logger.warning("Clean solution resulted in empty string, returning raw")
        return original.strip()

    return raw

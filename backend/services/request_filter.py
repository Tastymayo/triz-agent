# backend/services/request_filter.py
"""L0-фильтр запросов: дешёвые правила до вызова LLM и RAG.

Фильтр не пытается понять задачу семантически. Он отсекает очевидные
случаи, на которые не нужно тратить подбор методов, поиск по базе и
генерацию: код, учебную математику, светскую беседу, стихи, перевод,
клавиатурный мусор и слишком общие формулировки.

Каждый отказ объясним: возвращается категория, причина и подсказка,
как переформулировать запрос.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MIN_TASK_LENGTH = 6

DEFAULT_SUGGESTION = (
    "Опишите техническую задачу: что нужно улучшить и какое ограничение "
    "нельзя нарушить. Например: «снизить вибрацию насоса без роста стоимости»."
)

CATEGORY_LABELS = {
    "too_short": "условие задачи слишком короткое",
    "gibberish": "текст не похож на осмысленное описание задачи",
    "code": "похоже на просьбу написать код или программу",
    "math": "похоже на учебную задачу по математике",
    "chit_chat": "это общение, а не изобретательская задача",
    "creative": "похоже на просьбу написать текст, а не решить техническую задачу",
    "translation": "похоже на просьбу о переводе",
    "vague": "задача сформулирована слишком общо",
}

CATEGORY_SUGGESTIONS = {
    "code": (
        "Опишите инженерную задачу, а не программу: что нужно улучшить "
        "в устройстве или процессе и какое ограничение нельзя нарушить."
    ),
    "math": (
        "Опишите техническое противоречие, а не учебный пример: "
        "что улучшить и что при этом нельзя ухудшить."
    ),
    "chit_chat": (
        "Сервис решает изобретательские задачи. Опишите техническую "
        "проблему, нежелательный эффект и ограничение."
    ),
    "vague": (
        "Добавьте объект, нежелательный эффект и ограничение. Вместо "
        "«сделай лучше» — «снизить вибрацию насоса без роста стоимости»."
    ),
}

_CODE_PATTERNS = (
    re.compile(r"```"),
    re.compile(
        r"(?im)^\s*(?:def|class|import|from|function|const|let|var|public|"
        r"private|protected|static|void|return|if|for|while|switch|try|"
        r"catch)\b[^\n]*[\(:;{]"
    ),
    re.compile(r"\b(?:print|console\.log|System\.out\.println|printf|echo)\s*\("),
    re.compile(
        r"\b(?:SELECT|INSERT|UPDATE|DELETE)\b[\s\S]{0,80}"
        r"\b(?:FROM|INTO|SET|WHERE)\b",
        re.IGNORECASE,
    ),
    re.compile(r"#include\s*[<\"]"),
    re.compile(r"</?[a-zA-Z][\w-]*(?:\s[^>]*)?>"),
)

_CODE_PHRASES = (
    "напиши код",
    "написать код",
    "код на python",
    "код на питоне",
    "напиши программу",
    "написать программу",
    "напиши скрипт",
    "написать скрипт",
    "напиши функцию",
    "напиши класс",
    "напиши приложение",
    "напиши сайт",
    "сделай сайт",
    "на python",
    "на питоне",
    "калькулятор",
    "телеграм-бот",
    "телеграм бот",
    "парсер",
)

_MATH_PHRASES = (
    "реши уравнение",
    "решить уравнение",
    "решите уравнение",
    "найди интеграл",
    "найти интеграл",
    "вычисли интеграл",
    "найди производную",
    "найти производную",
    "докажи теорему",
    "доказать теорему",
    "задача по математике",
    "задачу по математике",
    "реши пример",
    "решить пример",
    "сколько будет",
    "чему равно",
    "вычисли значение",
)

_MATH_EXPRESSION = re.compile(r"\d\s*[+*/^=]\s*\d")

_CHIT_CHAT_EXACT = {
    "привет",
    "приветик",
    "здравствуйте",
    "здравствуй",
    "хай",
    "hello",
    "hi",
    "спасибо",
    "пока",
}

_CHIT_CHAT_PHRASES = (
    "как дела",
    "кто ты",
    "что ты умеешь",
    "как тебя зовут",
    "расскажи анекдот",
    "расскажи шутку",
    "пошути",
    "доброе утро",
    "добрый день",
    "добрый вечер",
    "how are you",
)

_CREATIVE_PHRASES = (
    "напиши стих",
    "написать стих",
    "сочини стих",
    "напиши рассказ",
    "напиши сочинение",
    "напиши эссе",
    "придумай сказку",
    "напиши песню",
    "напиши поздравление",
    "расскажи сказку",
)

_TRANSLATION_PHRASES = (
    "переведи на",
    "перевести на",
    "перевод текста",
    "переведи текст",
    "translate",
)

_VAGUE_EXACT = {
    "сделай лучше",
    "сделай хорошо",
    "сделай красиво",
    "улучши всё",
    "улучшить всё",
    "оптимизируй всё",
    "оптимизировать всё",
    "оптимизируй",
    "оптимизировать",
    "помоги",
    "помогите",
    "реши",
    "реши задачу",
}

_KEYBOARD_ROWS = ("qwerty", "asdf", "zxcv", "йцукен", "фывап", "ячсмит")
_VOWELS = re.compile(r"[аеёиоуыэюяaeiouy]")


@dataclass(frozen=True, slots=True)
class RequestAssessment:
    """Результат L0-проверки одного условия задачи."""

    accepted: bool
    category: str
    reason: str = ""
    suggestion: str = ""

    def to_context(self) -> dict[str, str]:
        return {
            "category": self.category,
            "reason": self.reason,
            "suggestion": self.suggestion,
        }


def _accept() -> RequestAssessment:
    return RequestAssessment(accepted=True, category="accepted")


def _reject(category: str) -> RequestAssessment:
    return RequestAssessment(
        accepted=False,
        category=category,
        reason=CATEGORY_LABELS[category],
        suggestion=CATEGORY_SUGGESTIONS.get(category, DEFAULT_SUGGESTION),
    )


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _contains_any(text: str, phrases: tuple[str, ...]) -> bool:
    return any(phrase in text for phrase in phrases)


def _looks_like_gibberish(text: str) -> bool:
    compact = _compact(text)
    if not compact:
        return True

    letters = sum(ch.isalpha() for ch in compact)
    if letters / len(compact) < 0.5:
        return True

    if re.search(r"(.)\1{4,}", compact):
        return True

    most_common = max(compact.count(ch) for ch in set(compact))
    if most_common / len(compact) > 0.6:
        return True

    if any(row in compact for row in _KEYBOARD_ROWS):
        return True

    for token in re.findall(r"[a-zа-яё]{5,}", compact):
        if not _VOWELS.search(token):
            return True

    return False


def assess_request(task_text: str, desired_result: str = "") -> RequestAssessment:
    """Проверить условие задачи по правилам L0.

    ``desired_result`` принимается для единого интерфейса с пайплайном,
    но правила смотрят только на условие: желаемый результат часто
    короткий и сам по себе не показывает тип запроса.
    """

    normalized = _normalize(task_text)
    if len(normalized) < MIN_TASK_LENGTH:
        return _reject("too_short")

    if _looks_like_gibberish(normalized):
        return _reject("gibberish")

    if _contains_any(normalized, _CODE_PHRASES) or any(
        pattern.search(normalized) for pattern in _CODE_PATTERNS
    ):
        return _reject("code")

    if _contains_any(normalized, _MATH_PHRASES) or _MATH_EXPRESSION.search(normalized):
        return _reject("math")

    if normalized.strip(" !?.,;:") in _CHIT_CHAT_EXACT:
        return _reject("chit_chat")

    if _contains_any(normalized, _CHIT_CHAT_PHRASES):
        return _reject("chit_chat")

    if _contains_any(normalized, _CREATIVE_PHRASES):
        return _reject("creative")

    if _contains_any(normalized, _TRANSLATION_PHRASES):
        return _reject("translation")

    if normalized.strip(" !?.,;:") in _VAGUE_EXACT:
        return _reject("vague")

    return _accept()

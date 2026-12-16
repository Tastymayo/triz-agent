# streamlit_app/utils/methods.py
"""Локальный справочник методов ТРИЗ.

Копия каталожных названий из ``backend/core/constants.py``. Streamlit
работает отдельно от backend, поэтому не импортирует его. Ключи должны
совпадать с API: сервер валидирует ``methods`` по своему словарю.
"""

TRIZ_METHODS = {
    "contradiction_matrix": "Таблица технических противоречий",
    "principles_40": "40 приёмов устранения противоречий",
    "ariz": "АРИЗ",
    "ifr": "Идеальный конечный результат (ИКР)",
    "su_field": "Вепольный анализ",
    "standards": "Стандарты решения изобретательских задач",
    "resource_analysis": "Ресурсный анализ",
    "functional_analysis": "Функциональный анализ",
    "cause_effect": "Причинно-следственный анализ",
    "morphological": "Морфологический анализ",
    "focal_objects": "Метод фокальных объектов",
    "system_operator": "Системный оператор",
    "size_time_cost": "Оператор РВС",
    "fantogram": "Фантограмма",
    "little_men": "Моделирование маленькими человечками",
}

EVAL_MODES = ["baseline", "methods", "rag", "full"]
ENGINES = ["auto", "ollama", "huggingface"]
DOMAINS = ["general", "mechanical", "electrical", "chemical", "software", "process"]

# Перевод: коды и режимы совпадают с backend/core/languages.py.
LANGUAGES = {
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
TARGET_LANGUAGES = {code: name for code, name in LANGUAGES.items() if code != "auto"}
TRANSLATION_MODES = {
    "basic": "Базовый — только LLM",
    "glossary": "С глоссарием",
    "hybrid": "Гибридный — глоссарий и TM",
    "full": "Полный — TM, глоссарий и повторные попытки",
}
DEFAULT_SOURCE_LANGUAGE = "auto"
DEFAULT_TARGET_LANGUAGE = "ru"
DEFAULT_TRANSLATION_MODELS = ["qwen2.5:7b", "llama3.1:8b"]

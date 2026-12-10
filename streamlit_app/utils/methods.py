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

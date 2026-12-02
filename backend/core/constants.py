# backend/core/constants.py
"""
Константы проекта ТРИЗ-Агент.

Здесь собраны неизменяемые данные: каталог методов ТРИЗ,
их категории и связи между методами (для резервного подбора).
"""

from typing import Dict, List


# ============================================================================
# Каталог методов ТРИЗ
# ============================================================================
# Ключ — машинное имя метода, значение — человекочитаемое название.
TRIZ_METHODS: Dict[str, str] = {
    "contradiction_matrix": "Таблица технических противоречий",
    "principles_40": "40 приёмов устранения технических противоречий",
    "ariz": "АРИЗ — алгоритм решения изобретательских задач",
    "ifr": "Идеальный конечный результат (ИКР)",
    "su_field": "Вепольный анализ",
    "standards": "Стандарты решения изобретательских задач",
    "resource_analysis": "Ресурсный анализ",
    "functional_analysis": "Функциональный анализ",
    "cause_effect": "Причинно-следственный анализ (ПСА)",
    "morphological": "Морфологический анализ",
    "focal_objects": "Метод фокальных объектов",
    "system_operator": "Системный оператор (9 экранов)",
    "size_time_cost": "Оператор РВС (размер — время — стоимость)",
    "fantogram": "Фантограмма",
    "little_men": "Моделирование маленькими человечками (ММЧ)",
}


# ============================================================================
# Категории методов
# ============================================================================
METHOD_CATEGORIES: Dict[str, str] = {
    "analysis": "Анализ задачи",
    "contradiction": "Работа с противоречиями",
    "synthesis": "Поиск и синтез решений",
    "forecasting": "Развитие и прогнозирование",
}


# ============================================================================
# Принадлежность метода к категории
# ============================================================================
METHOD_CATEGORY: Dict[str, str] = {
    "contradiction_matrix": "contradiction",
    "principles_40": "contradiction",
    "ariz": "analysis",
    "ifr": "contradiction",
    "su_field": "analysis",
    "standards": "synthesis",
    "resource_analysis": "analysis",
    "functional_analysis": "analysis",
    "cause_effect": "analysis",
    "morphological": "synthesis",
    "focal_objects": "synthesis",
    "system_operator": "forecasting",
    "size_time_cost": "forecasting",
    "fantogram": "forecasting",
    "little_men": "synthesis",
}


# ============================================================================
# Методы, которые локальная модель (Ollama) применяет напрямую
# ============================================================================
# Для сложных методов (АРИЗ, вепольный анализ) локальная модель 7B
# может давать поверхностный результат — их лучше отдавать
# HuggingFace-модели или сопровождать подробным шаблоном.
KNOWN_METHODS: List[str] = [
    "contradiction_matrix",
    "principles_40",
    "ifr",
    "resource_analysis",
    "functional_analysis",
    "cause_effect",
    "morphological",
    "focal_objects",
    "system_operator",
    "size_time_cost",
    "fantogram",
]


# ============================================================================
# Порог качества и бюджет итераций Supervisor
# ============================================================================
# Оценки Critic — по шкале 0..10.
CRITIC_PASS_THRESHOLD: float = 7.0

# Адаптивный бюджет правок Editor:
#   score < 5            -> 3 итерации (решение слабое, есть смысл править);
#   5 <= score < 7       -> 2 итерации;
#   score >= 7           -> 1 итерация, только если есть замечания;
#   всё чисто            -> 0 итераций.
ADAPTIVE_BUDGET_LOW: float = 5.0
ADAPTIVE_BUDGET_MID: float = 7.0


# ============================================================================
# Связанные методы (резервный подбор)
# ============================================================================
# Если основной метод неприменим или не дал результата, можно
# перейти к родственным методам. Например: таблица противоречий
# не помогла — пробуем 40 приёмов и ИКР.
RELATED_METHODS: Dict[str, List[str]] = {
    "contradiction_matrix": ["principles_40", "ifr"],
    "principles_40": ["contradiction_matrix", "ifr"],
    "ariz": ["ifr", "su_field", "resource_analysis"],
    "ifr": ["contradiction_matrix", "resource_analysis"],
    "su_field": ["standards", "little_men"],
    "standards": ["su_field", "principles_40"],
    "resource_analysis": ["ifr", "system_operator"],
    "functional_analysis": ["cause_effect", "resource_analysis"],
    "cause_effect": ["functional_analysis", "ariz"],
    "morphological": ["focal_objects", "fantogram"],
    "focal_objects": ["morphological", "fantogram"],
    "system_operator": ["size_time_cost", "resource_analysis"],
    "size_time_cost": ["system_operator", "fantogram"],
    "fantogram": ["morphological", "focal_objects"],
    "little_men": ["su_field", "standards"],
}

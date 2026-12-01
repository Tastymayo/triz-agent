# backend/core/exceptions.py
"""
Собственные исключения проекта ТРИЗ-Агент.

Иерархия:
    TRIZException (базовое)
    ├── MethodSelectionError   — не удалось подобрать метод под задачу
    ├── TaskAnalysisError      — ошибка разбора условия задачи
    ├── RetrievalError         — ошибка при поиске (BM25/Qdrant)
    ├── ValidationError        — ошибка формальной проверки результата
    ├── LLMError               — ошибка при обращении к LLM
    └── ConfigurationError     — ошибка конфигурации
"""


class TRIZException(Exception):
    """Базовое исключение проекта. Все остальные наследуются от него."""

    pass


class MethodSelectionError(TRIZException):
    """Не удалось подобрать ни один метод ТРИЗ под описание задачи."""

    pass


class TaskAnalysisError(TRIZException):
    """Не удалось разобрать условие задачи (нет противоречия, пустое описание и т.п.)."""

    pass


class RetrievalError(TRIZException):
    """Ошибка при поиске по базе знаний (BM25 или Qdrant недоступны, индекс не построен)."""

    pass


class ValidationError(TRIZException):
    """Ошибка формальной проверки результата (минимальная длина, отсутствие метода и т.п.)."""

    pass


class LLMError(TRIZException):
    """Ошибка при обращении к LLM (Ollama или HuggingFace)."""

    pass


class ConfigurationError(TRIZException):
    """Ошибка конфигурации (не задан HF_TOKEN, некорректный DATABASE_URL и т.п.)."""

    pass

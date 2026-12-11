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

Каждое исключение несёт HTTP-статус (``status_code``) и машинный код
(``code``), поэтому FastAPI-обработчик может отдать структурированный
JSON без дополнительных таблиц соответствия.
"""

from typing import Any, Optional


class TRIZException(Exception):
    """Базовое исключение проекта. Все остальные наследуются от него."""

    status_code: int = 500
    code: str = "internal_error"

    def __init__(
        self,
        message: Optional[str] = None,
        *,
        context: Optional[dict[str, Any]] = None,
    ) -> None:
        self.message = message or self.__class__.__name__
        self.context = context or {}
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        """Представление исключения для JSON-ответа."""
        return {
            "detail": self.message,
            "code": self.code,
            "context": self.context,
        }


class MethodSelectionError(TRIZException):
    """Не удалось подобрать ни один метод ТРИЗ под описание задачи."""

    status_code = 422
    code = "method_selection_error"


class TaskAnalysisError(TRIZException):
    """Не удалось разобрать условие задачи (нет противоречия, пустое описание и т.п.)."""

    status_code = 422
    code = "task_analysis_error"


class RequestRejectedError(TRIZException):
    """L0-фильтр отклонил запрос до запуска пайплайна."""

    status_code = 422
    code = "request_rejected"


class RetrievalError(TRIZException):
    """Ошибка при поиске по базе знаний (BM25 или Qdrant недоступны, индекс не построен)."""

    status_code = 503
    code = "retrieval_error"


class ValidationError(TRIZException):
    """Ошибка формальной проверки результата (минимальная длина, отсутствие метода и т.п.)."""

    status_code = 422
    code = "validation_error"


class LLMError(TRIZException):
    """Ошибка при обращении к LLM (Ollama или HuggingFace)."""

    status_code = 502
    code = "llm_error"


class ModelNotLoadedError(LLMError):
    """LLM-движок выбран, но модель не инициализирована в агенте."""

    status_code = 503
    code = "model_not_loaded"


class EngineUnavailableError(LLMError):
    """Запрошенный LLM-движок недоступен, а fallback выключен."""

    status_code = 502
    code = "engine_unavailable"


class EngineFallbackTriggeredError(LLMError):
    """Запрошен строгий Ollama, но фактически выбран HuggingFace.

    ``strict_engine=True`` означает «не подменяй движок молча»: клиент
    получил бы результат другой модели, чем просил, поэтому запрос
    отклоняется, а не выполняется с fallback.
    """

    status_code = 503
    code = "engine_fallback_triggered"


class UnknownEvalModeError(TRIZException):
    """Неизвестный режим ablation-эксперимента."""

    status_code = 400
    code = "unknown_eval_mode"


class ImportFormatError(TRIZException):
    """Файл импорта не соответствует ожидаемому формату."""

    status_code = 400
    code = "import_format_error"


class UncertainExampleNotFoundError(TRIZException):
    """В очереди HITL нет ожидающего примера с таким id."""

    status_code = 404
    code = "uncertain_example_not_found"


class ConfigurationError(TRIZException):
    """Ошибка конфигурации (не задан HF_TOKEN, некорректный DATABASE_URL и т.п.)."""

    status_code = 500
    code = "configuration_error"

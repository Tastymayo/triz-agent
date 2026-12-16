# backend/core/config.py
"""
Конфигурация приложения ТРИЗ-Агент.

Все настройки читаются из .env файла и переменных окружения.
Порядок приоритета:
1. Переменные окружения (заданы в shell)
2. Файл .env в корне проекта
3. Значения по умолчанию (default) в этом классе
"""

from functools import lru_cache
from typing import List, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """
    Все настройки приложения.

    Каждое поле соответствует переменной в .env.
    Если переменная не задана — используется default.
    """

    # ========================================================================
    # Application
    # ========================================================================
    PROJECT_NAME: str = Field(default="TRIZ-Agent", validation_alias="PROJECT_NAME")
    DEBUG: bool = Field(default=True, validation_alias="DEBUG")
    EVAL_MODE: str = Field(default="full", validation_alias="EVAL_MODE")
    ACTIVE_LEARNING_ENABLED: bool = Field(
        default=True, validation_alias="ACTIVE_LEARNING_ENABLED"
    )
    # L0-фильтр запросов до вызова LLM/RAG. Выключается для отладки
    # и для сравнения с исходным поведением пайплайна.
    REQUEST_FILTER_ENABLED: bool = Field(
        default=True, validation_alias="REQUEST_FILTER_ENABLED"
    )

    # ========================================================================
    # TRIZ engine
    # ========================================================================
    TRIZ_ENGINE: str = Field(default="auto", validation_alias="TRIZ_ENGINE")
    FALLBACK_TO_HF_ON_ERROR: bool = Field(
        default=True, validation_alias="FALLBACK_TO_HF_ON_ERROR"
    )

    # ========================================================================
    # Database
    # ========================================================================
    DATABASE_URL: str = Field(
        default="sqlite+aiosqlite:///./triz.db",
        validation_alias="DATABASE_URL",
    )

    # ========================================================================
    # Ollama (локальный LLM-сервер)
    # ========================================================================
    OLLAMA_HOST: str = Field(default="localhost", validation_alias="OLLAMA_HOST")
    OLLAMA_PORT: int = Field(default=11434, validation_alias="OLLAMA_PORT")
    # Явное окно контекста и лимит генерации. Без num_ctx Ollama берёт
    # небольшое окно по умолчанию, и длинный RAG-промпт (методы + термины +
    # кейсы) обрезает ответ на середине списка методов.
    OLLAMA_NUM_CTX: int = Field(default=8192, validation_alias="OLLAMA_NUM_CTX")
    OLLAMA_NUM_PREDICT: int = Field(default=2048, validation_alias="OLLAMA_NUM_PREDICT")

    LLM_MODEL: str = Field(default="qwen2.5:7b", validation_alias="LLM_MODEL")
    ORCHESTRATOR_MODEL: Optional[str] = Field(
        default=None, validation_alias="ORCHESTRATOR_MODEL"
    )
    ANALYST_MODEL: Optional[str] = Field(default=None, validation_alias="ANALYST_MODEL")
    CRITIC_MODEL: Optional[str] = Field(default=None, validation_alias="CRITIC_MODEL")
    EDITOR_MODEL: Optional[str] = Field(default=None, validation_alias="EDITOR_MODEL")
    ENSEMBLE_MODELS: str = Field(
        default="qwen2.5:7b,llama3.1:8b",
        validation_alias="ENSEMBLE_MODELS",
    )

    # ========================================================================
    # HuggingFace (запасной движок)
    # ========================================================================
    HF_TOKEN: Optional[str] = Field(default=None, validation_alias="HF_TOKEN")
    HF_ANALYST_MODEL: Optional[str] = Field(
        default=None, validation_alias="HF_ANALYST_MODEL"
    )
    HF_CRITIC_MODEL: Optional[str] = Field(
        default=None, validation_alias="HF_CRITIC_MODEL"
    )
    HF_EDITOR_MODEL: Optional[str] = Field(
        default=None, validation_alias="HF_EDITOR_MODEL"
    )
    # Модель для первичной генерации решения в пайплайне этапа 9.
    # Пустое значение вместе с пустыми HF_*_MODEL означает, что
    # пайплайн работает только через Ollama.
    HF_SOLVER_MODEL: Optional[str] = Field(
        default=None, validation_alias="HF_SOLVER_MODEL"
    )
    HF_EMBEDDING_MODEL: str = Field(
        default="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        validation_alias="HF_EMBEDDING_MODEL",
    )

    # ========================================================================
    # Qdrant (векторная БД)
    # ========================================================================
    QDRANT_HOST: str = Field(default="localhost", validation_alias="QDRANT_HOST")
    QDRANT_PORT: int = Field(default=6333, validation_alias="QDRANT_PORT")
    QDRANT_COLLECTION_NAME: str = Field(
        default="triz_knowledge", validation_alias="QDRANT_COLLECTION_NAME"
    )
    QDRANT_API_KEY: Optional[str] = Field(
        default=None, validation_alias="QDRANT_API_KEY"
    )

    # ========================================================================
    # Redis (брокер для Celery)
    # ========================================================================
    REDIS_URL: str = Field(
        default="redis://localhost:6379/0", validation_alias="REDIS_URL"
    )

    # ========================================================================
    # Security (JWT)
    # ========================================================================
    JWT_SECRET_KEY: str = Field(
        default="change-me-in-production",
        validation_alias="JWT_SECRET_KEY",
    )
    JWT_ALGORITHM: str = Field(default="HS256", validation_alias="JWT_ALGORITHM")
    JWT_EXPIRATION_MINUTES: int = Field(
        default=60 * 24 * 7, validation_alias="JWT_EXPIRATION_MINUTES"
    )

    # ========================================================================
    # Properties (вычисляемые поля)
    # ========================================================================

    @property
    def ASYNC_DATABASE_URL(self) -> str:
        """
        Приводит DATABASE_URL к формату, который понимает SQLAlchemy async.

        Примеры:
        - postgresql://user:pass@host:5432/db  → postgresql+asyncpg://user:pass@host:5432/db
        - sqlite:///./triz.db                  → sqlite+aiosqlite:///./triz.db
        """
        url = self.DATABASE_URL
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+asyncpg://", 1)
        if url.startswith("sqlite:///"):
            return url.replace("sqlite:///", "sqlite+aiosqlite:///", 1)
        return url

    @property
    def ollama_url(self) -> str:
        """Полный URL для API Ollama. Пример: http://localhost:11434/api/generate"""
        return f"http://{self.OLLAMA_HOST}:{self.OLLAMA_PORT}/api/generate"

    @property
    def qdrant_url(self) -> str:
        """Полный URL Qdrant. Пример: http://localhost:6333"""
        return f"http://{self.QDRANT_HOST}:{self.QDRANT_PORT}"

    @property
    def ensemble_models_list(self) -> List[str]:
        """
        Список моделей для ансамбля, распарсенный из ENSEMBLE_MODELS.

        ENSEMBLE_MODELS="qwen2.5:7b,llama3.1:8b"
        → ["qwen2.5:7b", "llama3.1:8b"]
        """
        if not self.ENSEMBLE_MODELS:
            return []
        return [
            item.strip() for item in self.ENSEMBLE_MODELS.split(",") if item.strip()
        ]

    # ========================================================================
    # Validators
    # ========================================================================

    @field_validator("TRIZ_ENGINE")
    @classmethod
    def validate_triz_engine(cls, v: str) -> str:
        """Проверяет, что TRIZ_ENGINE — одно из допустимых значений."""
        allowed = {"auto", "ollama", "huggingface"}
        if v not in allowed:
            raise ValueError(
                f"TRIZ_ENGINE должен быть одним из {allowed}, получено: {v!r}"
            )
        return v

    @field_validator("EVAL_MODE")
    @classmethod
    def validate_eval_mode(cls, v: str) -> str:
        """Проверяет, что EVAL_MODE — одно из допустимых значений."""
        allowed = {"baseline", "methods", "rag", "full"}
        if v not in allowed:
            raise ValueError(
                f"EVAL_MODE должен быть одним из {allowed}, получено: {v!r}"
            )
        return v

    # ========================================================================
    # Pydantic config
    # ========================================================================

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": True,
        "extra": "ignore",
    }


@lru_cache()
def get_settings() -> Settings:
    """
    Возвращает singleton-экземпляр настроек.

    @lru_cache гарантирует, что .env будет прочитан один раз,
    а последующие вызовы вернут уже созданный объект.
    """
    return Settings()

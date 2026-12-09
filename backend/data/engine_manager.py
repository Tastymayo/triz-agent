# backend/data/engine_manager.py
"""Выбор движка LLM во время выполнения: Ollama или HuggingFace.

Аналог ``translator_manager`` из методички. В ТРИЗ-домене нет языковых
пар, поэтому менеджер решает только один вопрос: доступна ли Ollama и
есть ли настроенная HF-модель для конкретного агента.

Доступность Ollama кэшируется на 30 секунд: ``/health`` и пайплайн
ходят сюда часто, а лёгкий GET ``/api/tags`` не должен выполняться на
каждый запрос.

Важно: ``Agent._resolve_engine`` (этап 5) разрешает ``TRIZ_ENGINE``
статически, без сетевого probe. Этот менеджер — для слоя сервисов
(этап 9), где нужен именно runtime-выбор с деградацией.
"""

from __future__ import annotations

import logging
import time
from typing import Optional

from backend.core.config import get_settings
from backend.core.exceptions import EngineUnavailableError
from backend.utils.http_client import get_ollama_client

logger = logging.getLogger(__name__)

_PROBE_TIMEOUT = 2.0
_PROBE_TTL = 30.0


class EngineManager:
    """Синглтон с TTL-кэшем доступности Ollama."""

    def __init__(self) -> None:
        self._ollama_available: Optional[bool] = None
        self._cache_time = 0.0

    def invalidate(self) -> None:
        """Сбрасывает кэш (тесты, смена настроек)."""

        self._ollama_available = None
        self._cache_time = 0.0

    async def is_ollama_available(self) -> bool:
        """Проверяет Ollama через ``/api/tags`` не чаще раза в 30 с."""

        now = time.monotonic()
        if self._ollama_available is not None and now - self._cache_time < _PROBE_TTL:
            return self._ollama_available

        settings = get_settings()
        tags_url = settings.ollama_url.replace("/api/generate", "/api/tags")
        try:
            client = get_ollama_client()
            response = await client.get(tags_url, timeout=_PROBE_TIMEOUT)
            self._ollama_available = response.status_code == 200
        except Exception as exc:  # noqa: BLE001 - probe не должен падать
            logger.debug("Ollama probe failed: %s", exc)
            self._ollama_available = False

        self._cache_time = now
        return self._ollama_available

    async def get_engine(
        self,
        requested: str,
        hf_model: Optional[str] = None,
    ) -> str:
        """Возвращает ``"ollama"`` или ``"huggingface"``.

        ``hf_model`` — имя HF-модели конкретного агента (например,
        ``settings.HF_CRITIC_MODEL``). Пустое значение означает, что
        HF-движок для этого агента не настроен.
        """

        requested = (requested or "").lower()
        settings = get_settings()
        hf_configured = bool(hf_model and str(hf_model).strip())
        ollama_available = await self.is_ollama_available()

        if requested == "huggingface":
            if hf_configured:
                return "huggingface"
            logger.warning(
                "engine=huggingface but no HF model configured — using Ollama"
            )
            return "ollama"

        if requested == "ollama":
            if ollama_available:
                return "ollama"
            if settings.FALLBACK_TO_HF_ON_ERROR and hf_configured:
                logger.warning("Ollama unavailable — falling back to HuggingFace")
                return "huggingface"
            raise EngineUnavailableError(
                "Ollama requested but unavailable",
                context={
                    "engine": "ollama",
                    "ollama_available": ollama_available,
                    "hf_configured": hf_configured,
                    "fallback_enabled": settings.FALLBACK_TO_HF_ON_ERROR,
                },
            )

        if requested == "auto":
            if ollama_available:
                return "ollama"
            if hf_configured:
                logger.warning("Ollama unavailable — auto falls back to HuggingFace")
                return "huggingface"
            return "ollama"

        logger.warning("Unknown engine '%s', using auto", requested)
        return await self.get_engine("auto", hf_model)


engine_manager = EngineManager()

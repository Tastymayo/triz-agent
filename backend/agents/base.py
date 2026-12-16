# backend/agents/base.py
"""
Базовые классы агентов.

``BaseAgent`` — контракт «агент»: ``process(state)`` и результат
последнего прогона. ``Agent`` — база для агентов, которым нужна LLM:
разрешает движок, ходит в Ollama или HuggingFace, повторяет сбойные
вызовы и всегда фиксирует ``seed=42`` для воспроизводимости.
"""

import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

from backend.core.config import get_settings
from backend.core.exceptions import ModelNotLoadedError
from backend.utils.async_utils import retry
from backend.utils.http_client import get_ollama_client
from backend.utils.ollama_options import DEFAULT_SEED, build_ollama_options

logger = logging.getLogger(__name__)

_DEFAULT_SEED = DEFAULT_SEED


class BaseAgent(ABC):
    """Абстрактный агент пайплайна."""

    def __init__(self, name: Optional[str] = None):
        self.name = name or self.__class__.__name__
        self._last_result: Any = None

    @abstractmethod
    async def process(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """Обрабатывает состояние и возвращает обновлённое состояние."""

    def get_last_result(self) -> Any:
        return self._last_result


class Agent(BaseAgent):
    """
    База для LLM-агентов.

    Подкласс объявляет, в каких полях ``Settings`` лежат имена моделей:
    ``hf_model_setting`` и ``ollama_model_setting``. ``None`` означает,
    что движок не поддерживается.

    ``TRIZ_ENGINE`` — это политика (``auto | ollama | huggingface``);
    в ``__init__`` она разрешается в конкретный движок.
    """

    hf_model_setting: Optional[str] = None
    ollama_model_setting: Optional[str] = None

    model_name: Optional[str] = None
    hf_llm: Any = None
    temperature: float = 0.0
    max_new_tokens: int = 512

    def __init__(self, name: Optional[str] = None, engine: Optional[str] = None):
        super().__init__(name=name)
        self.settings = get_settings()
        requested = engine or self.settings.TRIZ_ENGINE
        self.engine = self._resolve_engine(requested)

    def _hf_model_name(self) -> Optional[str]:
        if not self.hf_model_setting:
            return None
        value = getattr(self.settings, self.hf_model_setting, None)
        if not value or not str(value).strip():
            return None
        return str(value).replace("ollama/", "")

    def _ollama_model_name(self) -> Optional[str]:
        if not self.ollama_model_setting:
            return None
        value = getattr(self.settings, self.ollama_model_setting, None)
        if not value or not str(value).strip():
            return None
        return str(value).replace("ollama/", "")

    def _resolve_engine(self, requested: str) -> str:
        requested = (requested or "").lower()

        if requested == "huggingface":
            if self._hf_model_name():
                return "huggingface"
            logger.warning(
                "[%s] engine=huggingface but %s is empty — falling back to ollama",
                self.name,
                self.hf_model_setting,
            )
            return "ollama"

        if requested == "auto":
            return "huggingface" if self._hf_model_name() else "ollama"

        if requested in ("", "ollama"):
            return "ollama"

        logger.warning("[%s] unknown engine='%s', using ollama", self.name, requested)
        return "ollama"

    @retry(max_attempts=3, delay=1.0)
    async def _call_llm(self, prompt: str) -> str:
        if self.engine == "huggingface":
            if self.hf_llm is None:
                raise ModelNotLoadedError(
                    f"[{self.name}] engine='huggingface' but hf_llm is not "
                    "initialized. Subclasses must set self.hf_llm in __init__.",
                    context={
                        "agent": self.name,
                        "engine": self.engine,
                        "hf_model_setting": self.hf_model_setting,
                    },
                )
            return await self.hf_llm.generate(
                prompt,
                max_new_tokens=self.max_new_tokens,
                temperature=self.temperature,
                seed=_DEFAULT_SEED,
            )

        payload = {
            "model": self.model_name,
            "prompt": prompt,
            "stream": False,
            "options": build_ollama_options(
                temperature=self.temperature,
                seed=_DEFAULT_SEED,
            ),
        }
        client = get_ollama_client()
        response = await client.post(self.settings.ollama_url, json=payload)
        response.raise_for_status()
        data = response.json()
        return data.get("response", "").strip()

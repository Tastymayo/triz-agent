"""Единые опции генерации Ollama для пайплайна и агентов.

Явные ``num_ctx`` и ``num_predict`` защищают ответ от обрыва: при
небольшом окне по умолчанию длинный промпт с RAG-контекстом оставляет
модели слишком мало токенов на ответ, и список методов обрывается.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from backend.core.config import get_settings

DEFAULT_SEED = 42


def build_ollama_options(
    temperature: float = 0.3,
    seed: Optional[int] = DEFAULT_SEED,
) -> Dict[str, Any]:
    """Собирает словарь ``options`` для ``/api/generate``."""

    settings = get_settings()
    options: Dict[str, Any] = {"temperature": temperature}
    if seed is not None:
        options["seed"] = seed

    num_ctx = getattr(settings, "OLLAMA_NUM_CTX", 8192)
    if num_ctx and int(num_ctx) > 0:
        options["num_ctx"] = int(num_ctx)

    num_predict = getattr(settings, "OLLAMA_NUM_PREDICT", 2048)
    if num_predict is not None and int(num_predict) != 0:
        options["num_predict"] = int(num_predict)

    return options

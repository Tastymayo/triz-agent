# backend/utils/llm_client.py
"""Прямой вызов Ollama с щедрым retry.

``Agent._call_llm`` работает внутри агентов: Ollama уже держит модель
в памяти, поэтому ему хватает retry 3×1 с. Этот модуль — для вызовов
вне агентов (pipeline этапа 9, ансамбль моделей), где Ollama может
загружать модель с нуля: 3 попытки с паузой 5 с.

Ответ по умолчанию очищается ``clean_solution`` — модель часто
возвращает JSON-обёртку или префикс «Решение:».
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from backend.core.config import get_settings
from backend.utils.http_client import get_ollama_client
from backend.utils.llm_processing import clean_solution
from backend.utils.ollama_options import DEFAULT_SEED, build_ollama_options

logger = logging.getLogger(__name__)

settings = get_settings()

_DEFAULT_SEED = DEFAULT_SEED


async def call_ollama_with_model(
    prompt: str,
    model_name: str,
    temperature: float = 0.3,
    max_retries: int = 3,
    retry_delay: float = 5.0,
    clean: bool = True,
    seed: int | None = _DEFAULT_SEED,
) -> str:
    """Отправляет ``prompt`` в Ollama и возвращает текст ответа.

    ``model_name`` может содержать префикс ``ollama/`` — Ollama API его
    не понимает, поэтому префикс снимается. Пустой ответ не повторяется:
    это не сетевой сбой, а «модель ничего не сгенерировала».
    """

    if model_name.startswith("ollama/"):
        model_name = model_name.replace("ollama/", "")

    options = build_ollama_options(temperature=temperature, seed=seed)

    payload = {
        "model": model_name,
        "prompt": prompt,
        "stream": False,
        "options": options,
    }

    client = get_ollama_client()

    for attempt in range(max_retries):
        try:
            response = await client.post(settings.ollama_url, json=payload)
            response.raise_for_status()
            data = response.json()
            raw = data.get("response", "")
            if not raw:
                logger.warning("Empty response from Ollama for model %s", model_name)
                return ""
            result = clean_solution(raw) if clean else raw
            logger.debug("Ollama response from %s: '%s...'", model_name, result[:50])
            return result
        except (
            httpx.TimeoutException,
            httpx.HTTPStatusError,
            httpx.ConnectError,
        ) as exc:
            if attempt < max_retries - 1:
                logger.warning(
                    "Ollama error (attempt %d/%d) for model %s: %s. "
                    "Retrying in %ss...",
                    attempt + 1,
                    max_retries,
                    model_name,
                    exc,
                    retry_delay,
                )
                await asyncio.sleep(retry_delay)
            else:
                logger.error(
                    "All %d attempts failed for model %s",
                    max_retries,
                    model_name,
                )
                raise

    raise RuntimeError(f"Failed to get response from Ollama for model {model_name}")

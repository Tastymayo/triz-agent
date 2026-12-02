# tests/conftest.py
"""Общие фикстуры тестов."""

import pytest


@pytest.fixture(autouse=True)
def clean_hf_models():
    """Сбрасывает singleton'ы HuggingFace после каждого теста.

    Без этого ``Critic(engine="huggingface")`` оставит загруженную модель
    в ``_instances``, и следующий тест получит ту же модель — pytest съест RAM.
    """
    yield
    from backend.utils.hf_llm import unload_hf_llm

    unload_hf_llm()

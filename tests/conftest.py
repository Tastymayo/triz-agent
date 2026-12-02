# tests/conftest.py
"""Общие фикстуры тестов."""

import pytest


@pytest.fixture(autouse=True)
def clean_hf_models():
    """Сбрасывает singleton'ы HuggingFace и эмбеддингов после каждого теста.

    Без этого ``Critic(engine="huggingface")`` оставит загруженную модель
    в ``_instances``, а ``EmbeddingModel`` — 470 МБ весов; pytest съест RAM.
    """
    yield
    from backend.data.embeddings import unload_embedding_model
    from backend.retrieval.vector_index import reset_vector_index
    from backend.utils.hf_llm import unload_hf_llm

    unload_hf_llm()
    unload_embedding_model()
    reset_vector_index()

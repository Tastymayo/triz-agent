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


@pytest.fixture(autouse=True)
def enqueued_reindex(monkeypatch):
    """Не даём тестам подключаться к Redis.

    Пополнение базы знаний из HITL ставит ``index_knowledge`` в Celery.
    В тестах брокер недоступен, поэтому подменяем постановку задачи
    счётчиком. Тест, которому нужна связка, подменяет свою функцию сам.
    """

    from backend.worker import enqueue

    calls = []

    def _fake() -> bool:
        calls.append(True)
        return True

    monkeypatch.setattr(enqueue, "enqueue_knowledge_reindex", _fake)
    return calls

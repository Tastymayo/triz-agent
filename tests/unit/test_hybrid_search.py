# tests/unit/test_hybrid_search.py
"""Гибридный поиск: BM25 + Qdrant, деградация при сбое."""

import pytest

from backend.core.models import KIND_CASE, KnowledgeEntry


def make(id_, title, text):
    return KnowledgeEntry(
        id=id_,
        kind=KIND_CASE,
        title=title,
        text=text,
        solution="решение",
        industry="energy",
    )


BM25 = [make("case|1", "Нагрев", "Корпус нагревается.")]
VECTOR = [make("case|2", "Вибрация", "Опора вибрирует.")]


class FakeManager:
    def __init__(self, results):
        self.results = results
        self.calls = []

    async def search(self, query, kind=KIND_CASE, top_n=5):
        self.calls.append((query, kind, top_n))
        return self.results


class FakeVector:
    def __init__(self, results=None, error=None):
        self.results = results or []
        self.error = error

    def search(self, query, kind=KIND_CASE, top_n=5):
        if self.error:
            raise self.error
        return self.results


@pytest.fixture
def hybrid_module():
    import backend.retrieval.hybrid_retriever as module

    return module


class TestHybridSearch:
    async def test_merges_both_sources(self, hybrid_module, monkeypatch):
        monkeypatch.setattr(hybrid_module, "knowledge_manager", FakeManager(BM25))
        monkeypatch.setattr(
            hybrid_module, "get_vector_index", lambda: FakeVector(VECTOR)
        )

        results = await hybrid_module.hybrid_search("задача", top_n=5)

        assert {entry.title for entry in results} == {"Нагрев", "Вибрация"}

    async def test_vector_failure_degrades_to_bm25(self, hybrid_module, monkeypatch):
        monkeypatch.setattr(hybrid_module, "knowledge_manager", FakeManager(BM25))
        monkeypatch.setattr(
            hybrid_module,
            "get_vector_index",
            lambda: FakeVector(error=ConnectionError("qdrant down")),
        )

        results = await hybrid_module.hybrid_search("задача", top_n=5)

        assert [entry.title for entry in results] == ["Нагрев"]

    async def test_empty_sources_return_empty(self, hybrid_module, monkeypatch):
        monkeypatch.setattr(hybrid_module, "knowledge_manager", FakeManager([]))
        monkeypatch.setattr(hybrid_module, "get_vector_index", lambda: FakeVector([]))

        assert await hybrid_module.hybrid_search("задача") == []

    async def test_top_n_is_applied_after_fusion(self, hybrid_module, monkeypatch):
        monkeypatch.setattr(hybrid_module, "knowledge_manager", FakeManager(BM25))
        monkeypatch.setattr(
            hybrid_module, "get_vector_index", lambda: FakeVector(VECTOR)
        )

        results = await hybrid_module.hybrid_search("задача", top_n=1)

        assert len(results) == 1

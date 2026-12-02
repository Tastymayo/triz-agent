# tests/unit/test_vector_index.py
"""Qdrant-индекс: детерминированные id и устойчивость к недоступности."""

import time

import pytest

from backend.core.models import KIND_CASE, KIND_TERM, KnowledgeEntry
from backend.retrieval.vector_index import VectorIndex, _point_id


class FakePoint:
    def __init__(self, id_, score, payload):
        self.id = id_
        self.score = score
        self.payload = payload


class FakeResponse:
    def __init__(self, points):
        self.points = points


class FakeCount:
    def __init__(self, count):
        self.count = count


class FakeClient:
    def __init__(self):
        self.upserts = []
        self.deletes = []
        self.queries = []
        self._count = 0

    def upsert(self, collection_name, points):
        self.upserts.append((collection_name, points))
        self._count += len(points)

    def query_points(self, **kwargs):
        self.queries.append(kwargs)
        return FakeResponse(
            [
                FakePoint(
                    id_="p1",
                    score=0.87,
                    payload={
                        "id": "case|1",
                        "kind": KIND_CASE,
                        "title": "Нагрев",
                        "text": "Корпус нагревается.",
                        "solution": "Тепловая трубка",
                        "methods": "effects",
                        "industry": "energy",
                    },
                )
            ]
        )

    def delete(self, collection_name, points_selector):
        self.deletes.append((collection_name, points_selector))

    def count(self, collection_name, count_filter=None, exact=True):
        return FakeCount(self._count)


ENTRY = KnowledgeEntry(
    id="case|1",
    kind=KIND_CASE,
    title="Нагрев корпуса",
    text="Корпус прибора нагревается.",
    solution="Применить тепловую трубку.",
    methods="effects",
    industry="energy",
)


class TestPointId:
    def test_is_deterministic(self):
        assert _point_id(ENTRY) == _point_id(ENTRY)

    def test_depends_on_kind(self):
        term = KnowledgeEntry(
            id="case|1",
            kind=KIND_TERM,
            title="Нагрев корпуса",
            text="Корпус прибора нагревается.",
        )
        assert _point_id(ENTRY) != _point_id(term)

    def test_depends_on_id(self):
        other = KnowledgeEntry(
            id="case|2",
            kind=KIND_CASE,
            title=ENTRY.title,
            text=ENTRY.text,
        )
        assert _point_id(ENTRY) != _point_id(other)

    def test_without_id_uses_content(self):
        first = KnowledgeEntry(
            id=None,
            kind=KIND_CASE,
            title="Нагрев",
            text="Корпус нагревается.",
        )
        second = KnowledgeEntry(
            id=None,
            kind=KIND_CASE,
            title="Нагрев",
            text="Корпус нагревается.",
        )
        assert _point_id(first) == _point_id(second)


class TestAddEntries:
    def test_upserts_deterministic_points(self, monkeypatch):
        client = FakeClient()
        index = VectorIndex(client=client)
        monkeypatch.setattr(
            "backend.retrieval.vector_index.embedding_model.encode",
            lambda texts, normalize=True: [[0.1, 0.2, 0.3] for _ in texts],
        )

        assert index.add_entries([ENTRY, ENTRY]) == 2

        _, points = client.upserts[0]
        assert len(points) == 2
        assert points[0].id == points[1].id
        assert points[0].payload["kind"] == KIND_CASE
        assert points[0].payload["solution"] == "Применить тепловую трубку."

    def test_empty_list_is_noop(self):
        index = VectorIndex(client=FakeClient())
        assert index.add_entries([]) == 0


class TestSearch:
    def test_returns_knowledge_entries_with_score(self, monkeypatch):
        client = FakeClient()
        index = VectorIndex(client=client)
        monkeypatch.setattr(
            "backend.retrieval.vector_index.embedding_model.encode_one",
            lambda text: [0.1, 0.2, 0.3],
        )

        results = index.search("нагрев", kind=KIND_CASE, top_n=3)

        assert len(results) == 1
        assert results[0].title == "Нагрев"
        assert results[0].solution == "Тепловая трубка"
        assert results[0].score == pytest.approx(0.87)

        query = client.queries[0]
        assert query["limit"] == 3
        assert query["query_filter"] is not None

    def test_empty_query_returns_nothing(self):
        index = VectorIndex(client=FakeClient())
        assert index.search("   ") == []


class TestDeleteAndCount:
    def test_delete_builds_filter(self):
        client = FakeClient()
        index = VectorIndex(client=client)

        index.delete_by_filter("case|1", KIND_CASE)

        _, points_filter = client.deletes[0]
        assert len(points_filter.must) == 2

    def test_count_returns_client_count(self):
        client = FakeClient()
        client._count = 5
        index = VectorIndex(client=client)

        assert index.count() == 5


class TestUnavailable:
    def test_all_operations_degrade_gracefully(self):
        index = VectorIndex()
        index._unavailable_until = time.monotonic() + 3600

        assert index.add_entries([ENTRY]) == 0
        assert index.search("нагрев") == []
        assert index.count() == 0
        index.delete_by_filter("case|1")  # не бросает

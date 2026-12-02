# tests/unit/test_bm25.py
"""BM25-индекс базы знаний ТРИЗ."""

import pytest

from backend.core.models import KIND_CASE, KnowledgeEntry
from backend.retrieval.bm25_index import BM25Index, tokenize

ENTRIES = [
    KnowledgeEntry(
        id="case|1",
        kind=KIND_CASE,
        title="Нагрев корпуса",
        text="Корпус прибора нагревается, вентилятор использовать нельзя.",
        solution="Применить тепловую трубку.",
        industry="energy",
    ),
    KnowledgeEntry(
        id="case|2",
        kind=KIND_CASE,
        title="Вибрация опоры",
        text="Опора вибрирует при работе двигателя.",
        solution="Ввести демпфер.",
        industry="kinematics",
    ),
    KnowledgeEntry(
        id="case|3",
        kind=KIND_CASE,
        title="Прочность кронштейна",
        text="Кронштейн трескается под нагрузкой.",
        solution="Изменить форму и материал.",
        industry="force",
    ),
]


class TestTokenize:
    def test_strips_punctuation_and_lowercases(self):
        assert tokenize("Противоречие, РЕШЕНИЕ!") == ["противоречие", "решение"]

    def test_keeps_digits(self):
        assert tokenize("Стандарт 1.1.1") == ["стандарт", "1", "1", "1"]


class TestBM25Index:
    def test_empty_index_returns_nothing(self):
        index = BM25Index()
        index.initialize([])
        assert index.search("нагрев") == []

    def test_finds_relevant_entry_with_score(self):
        index = BM25Index()
        index.initialize(ENTRIES)

        results = index.search("нагрев корпуса", top_n=3)

        assert results
        assert results[0].title == "Нагрев корпуса"
        assert isinstance(results[0].score, float)
        assert results[0].score > 0

    def test_returns_only_positive_scores(self):
        index = BM25Index()
        index.initialize(ENTRIES)

        assert index.search("совершенно неизвестное слово") == []

    def test_empty_query(self):
        index = BM25Index()
        index.initialize(ENTRIES)

        assert index.search("") == []
        assert index.search("   ") == []

    def test_top_n_limits_results(self):
        index = BM25Index()
        index.initialize(ENTRIES)

        results = index.search("корпус опора кронштейн", top_n=2)

        assert len(results) <= 2

    def test_original_entries_are_not_mutated(self):
        index = BM25Index()
        index.initialize(ENTRIES)
        index.search("нагрев")

        assert all(entry.score is None for entry in ENTRIES)

    def test_single_document_corpus_falls_back_to_overlap(self):
        index = BM25Index()
        index.initialize([ENTRIES[0]])

        results = index.search("нагрев")

        assert results
        assert results[0].title == "Нагрев корпуса"
        # Единственный токен запроса есть в документе — доля совпадения 1.0.
        assert results[0].score == pytest.approx(1.0)

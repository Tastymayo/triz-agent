# tests/unit/test_rrf.py
"""Reciprocal Rank Fusion для ТРИЗ-кейсов."""

import pytest

from backend.core.models import KIND_CASE, KnowledgeEntry
from backend.retrieval.hybrid_retriever import reciprocal_rank_fusion


def make(id_, title, text, solution="решение", industry="energy", score=None):
    return KnowledgeEntry(
        id=id_,
        kind=KIND_CASE,
        title=title,
        text=text,
        solution=solution,
        industry=industry,
        score=score,
    )


E1 = make("case|1", "Нагрев", "Корпус нагревается.")
E2 = make("case|2", "Вибрация", "Опора вибрирует.")
E3 = make("case|3", "Прочность", "Кронштейн трескается.")


class TestRRF:
    def test_empty_lists(self):
        assert reciprocal_rank_fusion([], []) == []

    def test_single_bm25_result_score(self):
        fused = reciprocal_rank_fusion([E1], [])

        assert len(fused) == 1
        assert fused[0].title == "Нагрев"
        assert fused[0].score == pytest.approx(1 / 61)

    def test_single_vector_result_score(self):
        fused = reciprocal_rank_fusion([], [E2])

        assert len(fused) == 1
        assert fused[0].score == pytest.approx(1 / 61)

    def test_same_entry_get_double_score(self):
        fused = reciprocal_rank_fusion([E1], [E1])

        assert len(fused) == 1
        assert fused[0].score == pytest.approx(2 / 61)

    def test_entry_found_by_both_goes_first(self):
        fused = reciprocal_rank_fusion([E1, E2], [E2, E3])

        assert [entry.title for entry in fused] == [
            "Вибрация",
            "Нагрев",
            "Прочность",
        ]

    def test_id_is_taken_from_bm25(self):
        bm25 = make("case|from-bm25", "Нагрев", "Корпус нагревается.")
        vector = make("case|from-qdrant", "Нагрев", "Корпус нагревается.")

        fused = reciprocal_rank_fusion([bm25], [vector])

        assert len(fused) == 1
        assert fused[0].id == "case|from-bm25"

    def test_fusion_without_ids_still_deduplicates(self):
        bm25 = make(None, "Нагрев", "Корпус нагревается.")
        vector = make(None, "Нагрев", "Корпус нагревается.")

        fused = reciprocal_rank_fusion([bm25], [vector])

        assert len(fused) == 1
        assert fused[0].id is None

    def test_solution_is_preserved_from_bm25(self):
        bm25 = make("case|1", "Нагрев", "Корпус нагревается.", "Тепловая трубка")
        vector = make("case|1", "Нагрев", "Корпус нагревается.", "")

        fused = reciprocal_rank_fusion([bm25], [vector])

        assert fused[0].solution == "Тепловая трубка"

    def test_custom_k_changes_scores(self):
        fused = reciprocal_rank_fusion([E1], [], k=0)

        assert fused[0].score == pytest.approx(1.0)

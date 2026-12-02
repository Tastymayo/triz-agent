# tests/unit/test_data_ids.py
"""Детерминированные id базы знаний."""

from backend.data.ids import make_case_id, make_term_id, normalize_key


class TestNormalizeKey:
    def test_collapses_spaces_and_case(self):
        assert normalize_key("  Дробление   объекта ") == "дробление объекта"

    def test_keeps_yo(self):
        assert normalize_key("Матрёшка") == "матрёшка"


class TestMakeId:
    def test_term_id_is_stable(self):
        first = make_term_id("principle", "1. Дробление")
        second = make_term_id("principle", " 1.   ДРОБЛЕНИЕ ")
        assert first == second
        assert first.startswith("principle|")
        assert len(first.split("|")[1]) == 16

    def test_term_id_depends_on_category(self):
        assert make_term_id("principle", "Дробление") != make_term_id(
            "effect", "Дробление"
        )

    def test_case_id_is_stable(self):
        first = make_case_id("geometry", "Противоречие 1→3")
        second = make_case_id("geometry", "противоречие 1→3")
        assert first == second
        assert first.startswith("geometry|")

    def test_empty_prefix_falls_back_to_general(self):
        assert make_case_id("", "x").startswith("general|")

# tests/unit/test_data_builtin.py
"""Проверка объёмов и целостности встроенной базы знаний."""

from collections import Counter

from backend.data.glossary import prepare_glossary_entry
from backend.data.solution_cases import prepare_case_entry
from backend.data.triz_builtin import (
    CASE_SETS,
    GLOSSARY_SETS,
    list_builtin,
    load_case_entries,
    load_glossary_entries,
)


class TestBuiltinVolume:
    def test_glossary_meets_full_target(self):
        entries = load_glossary_entries()
        assert len(entries) >= 500

    def test_cases_meet_full_target(self):
        entries = load_case_entries()
        assert len(entries) >= 1000

    def test_matrix_is_complete(self):
        entries = load_case_entries("contradiction_matrix")
        assert len(entries) == 1190

    def test_standard_and_principle_counts(self):
        assert len(load_glossary_entries("principles_40")) == 40
        assert len(load_glossary_entries("parameters_39")) == 39
        assert len(load_glossary_entries("standards_67")) == 67
        assert len(load_case_entries("standards_67")) == 67

    def test_list_builtin_reports_all_sets(self):
        summary = list_builtin()
        assert {item["name"] for item in summary if item["kind"] == "glossary"} == set(
            GLOSSARY_SETS
        )
        assert {item["name"] for item in summary if item["kind"] == "cases"} == set(
            CASE_SETS
        )
        assert all(item["count"] > 0 for item in summary)


class TestBuiltinIntegrity:
    def test_every_glossary_entry_is_valid(self):
        entries = load_glossary_entries()
        assert all(prepare_glossary_entry(row) is not None for row in entries)

    def test_glossary_ids_are_unique(self):
        entries = load_glossary_entries()
        ids = [row["id"] for row in entries]
        assert len(ids) == len(set(ids))

    def test_every_case_is_valid(self):
        entries = load_case_entries()
        assert all(prepare_case_entry(row) is not None for row in entries)

    def test_case_ids_are_unique(self):
        entries = load_case_entries()
        ids = [row["id"] for row in entries]
        assert len(ids) == len(set(ids))

    def test_categories_cover_the_knowledge_base(self):
        categories = Counter(row["category"] for row in load_glossary_entries())
        assert categories["principle"] == 40
        assert categories["parameter"] == 39
        assert categories["standard"] == 67
        assert categories["effect"] >= 900

    def test_case_industries_are_balanced(self):
        industries = Counter(row["industry"] for row in load_case_entries())
        assert industries["geometry"] >= 100
        assert industries["reliability"] >= 100

    def test_russian_content_is_present(self):
        entries = load_glossary_entries("core")
        assert any("ТРИЗ" in row["term"] for row in entries)
        cases = load_case_entries("standards_67")
        assert any("Стандарт" in row["title"] for row in cases)

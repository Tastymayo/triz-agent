# tests/unit/test_data_importers.py
"""Чтение CSV/JSON для импорта глоссария и кейсов."""

import json

import pytest

from backend.data.importers import read_entries


class TestGlossaryCsv:
    def test_reads_utf8_bom_and_russian_headers(self, tmp_path):
        path = tmp_path / "terms.csv"
        path.write_text(
            "\ufeffтермин,определение,категория,источник\n"
            "Дробление,Разделить объект на части,principle,test\n",
            encoding="utf-8",
        )

        rows = read_entries(path, "glossary")

        assert rows == [
            {
                "term": "Дробление",
                "definition": "Разделить объект на части",
                "category": "principle",
                "source": "test",
            }
        ]


class TestCasesJson:
    def test_reads_entries_wrapper(self, tmp_path):
        path = tmp_path / "cases.json"
        path.write_text(
            json.dumps(
                {
                    "entries": [
                        {
                            "title": "Кейс",
                            "problem_text": "Условие задачи",
                            "solution_text": "Решение задачи",
                            "methods": ["ifr"],
                            "industry": "general",
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        rows = read_entries(path, "cases")

        assert rows[0]["title"] == "Кейс"
        assert rows[0]["problem_text"] == "Условие задачи"
        assert rows[0]["methods"] == ["ifr"]

    def test_reads_plain_list(self, tmp_path):
        path = tmp_path / "cases.json"
        path.write_text(
            json.dumps(
                [
                    {
                        "title": "Кейс",
                        "задача": "Условие",
                        "решение": "Решение",
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        rows = read_entries(path, "cases")

        assert rows[0]["problem_text"] == "Условие"
        assert rows[0]["solution_text"] == "Решение"


class TestErrors:
    def test_unknown_extension(self, tmp_path):
        path = tmp_path / "data.txt"
        path.write_text("x", encoding="utf-8")

        with pytest.raises(ValueError):
            read_entries(path, "glossary")

    def test_json_object_without_list(self, tmp_path):
        path = tmp_path / "data.json"
        path.write_text(json.dumps({"foo": "bar"}), encoding="utf-8")

        with pytest.raises(ValueError):
            read_entries(path, "glossary")

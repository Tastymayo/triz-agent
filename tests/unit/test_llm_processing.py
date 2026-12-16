# tests/unit/test_llm_processing.py
"""Юнит-тесты очистки ответа LLM."""

import pytest

from backend.utils.llm_processing import clean_solution


class TestCleanSolution:
    def test_empty_input(self):
        assert clean_solution("") == ""

    def test_plain_text_unchanged(self):
        text = "Применить тепловую трубку и радиатор."
        assert clean_solution(text) == text

    def test_json_solution_key(self):
        raw = '{"solution": "Применить тепловую трубку."}'
        assert clean_solution(raw) == "Применить тепловую трубку."

    def test_json_answer_key(self):
        raw = '{"answer": "Использовать ресурсный анализ."}'
        assert clean_solution(raw) == "Использовать ресурсный анализ."

    def test_json_unknown_key_keeps_raw(self):
        raw = '{"foo": "bar"}'
        assert clean_solution(raw) == raw

    def test_json_array_keeps_raw(self):
        raw = '["a", "b"]'
        assert clean_solution(raw) == raw

    def test_json_code_fence(self):
        raw = '```json\n{"solution": "Решение в блоке"}\n```'
        assert clean_solution(raw) == "Решение в блоке"

    def test_xml_wrapper(self):
        raw = "<solution>Привет мир</solution>"
        assert clean_solution(raw) == "Привет мир"

    @pytest.mark.parametrize(
        "prefix",
        ["Решение: ", "Ответ: ", "Solution: ", "Result: ", "Исправленное решение: "],
    )
    def test_prefixes_removed(self, prefix):
        assert clean_solution(prefix + "Текст решения") == "Текст решения"

    def test_meta_line_removed(self):
        raw = "Конечно, вот решение.\nПрименить ИКР."
        assert clean_solution(raw) == "Применить ИКР."

    def test_surrounding_quotes_removed(self):
        assert clean_solution("«Привет»") == "Привет"

    def test_cjk_characters_removed(self):
        raw = "Привет 世界 мир"
        cleaned = clean_solution(raw)
        assert "世" not in cleaned
        assert "Привет" in cleaned
        assert "мир" in cleaned

    def test_cjk_punctuation_removed(self):
        raw = "Привет， мир。"
        assert clean_solution(raw) == "Привет мир"

    def test_tokenizer_artefact_removed(self):
        raw = "Текст LBLBLB_XYZ ответ"
        cleaned = clean_solution(raw)
        assert "LBLBLB" not in cleaned
        assert "Текст" in cleaned

    def test_whitespace_only(self):
        assert clean_solution("   ") == ""

    def test_raw_method_ids_are_humanized(self):
        cleaned = clean_solution(
            "Применение методов:\n"
            "1. ifr — Идеальный конечный результат (ИКР): без искр.\n"
            "2. principles_40: приём 4."
        )
        assert "ifr" not in cleaned
        assert "principles_40" not in cleaned
        assert "Идеальный конечный результат (ИКР): без искр" in cleaned
        assert "40 приёмов устранения технических противоречий: приём 4" in cleaned

    def test_method_id_inside_word_is_not_touched(self):
        assert clean_solution("Идентификатор iframe и слово gift.") == (
            "Идентификатор iframe и слово gift."
        )

# tests/unit/test_validator.py
"""Юнит-тесты rule-based Validator."""

from backend.agents.validator import MIN_SOLUTION_CHARS, Validator

VALID_SOLUTION = (
    "Применить ресурсный анализ: тепло отводится через тепловую трубку "
    "и радиатор, что реализует идеальный конечный результат (ИКР) "
    "без вентилятора."
)


def make_state(**overrides):
    state = {
        "task_text": "Снизить нагрев корпуса прибора без вентилятора",
        "proposed_solution": VALID_SOLUTION,
        "recommended_methods": ["resource_analysis", "ifr"],
    }
    state.update(overrides)
    return state


async def run_validator(**overrides):
    validator = Validator()
    state = await validator.process(make_state(**overrides))
    return state, validator


class TestChecks:
    def test_empty_solution(self):
        assert Validator._check_empty("  ") == ["Solution is empty"]

    def test_short_solution(self):
        short = "x" * (MIN_SOLUTION_CHARS - 1)
        errors = Validator._check_length(short)
        assert len(errors) == 1
        assert "too short" in errors[0]

    def test_long_enough_solution(self):
        assert Validator._check_length("x" * MIN_SOLUTION_CHARS) == []

    def test_echo_detected(self):
        text = "Одна и та же задача"
        assert Validator._check_echo(text, text)

    def test_echo_ignores_case_and_spaces(self):
        assert Validator._check_echo("Задача  одна", "  задача одна ")

    def test_different_text_is_not_echo(self):
        assert Validator._check_echo("Задача", "Решение задачи") == []

    def test_placeholder_braces(self):
        assert Validator._check_placeholders("Вставьте {значение} сюда")

    def test_placeholder_todo(self):
        assert Validator._check_placeholders("TODO: описать решение")

    def test_placeholder_question_marks(self):
        assert Validator._check_placeholders("Решение: ???")

    def test_placeholder_absent(self):
        assert Validator._check_placeholders("Обычный текст решения") == []

    def test_raw_json_object(self):
        errors = Validator._check_placeholders('{"solution": "текст"}')
        assert any("JSON" in error for error in errors)

    def test_meta_refusal_ru(self):
        assert Validator._check_meta("Извините, но я не могу это решить")

    def test_meta_refusal_en(self):
        assert Validator._check_meta("As an AI, I cannot solve this")

    def test_meta_absent(self):
        assert Validator._check_meta("Применить ИКР") == []

    def test_unknown_method_is_error(self):
        errors, _ = Validator._check_methods(["unknown_method"], VALID_SOLUTION)
        assert any("Unknown TRIZ method" in error for error in errors)

    def test_no_methods_is_warning(self):
        errors, warnings = Validator._check_methods([], VALID_SOLUTION)
        assert errors == []
        assert any("No TRIZ methods" in warning for warning in warnings)

    def test_method_not_mentioned_is_warning(self):
        errors, warnings = Validator._check_methods(
            ["morphological"], "Совершенно другой текст решения"
        )
        assert errors == []
        assert any("does not mention" in warning for warning in warnings)

    def test_method_title_counts_as_mention(self):
        errors, warnings = Validator._check_methods(
            ["resource_analysis"], "Использован ресурсный анализ."
        )
        assert errors == []
        assert warnings == []

    def test_repeated_content_word(self):
        warnings = Validator._check_repetitions("Решение решение задачи")
        assert warnings and "решение" in warnings[0]

    def test_short_repetition_ignored(self):
        assert Validator._check_repetitions("и и в в") == []


class TestProcess:
    async def test_valid_solution_passes(self):
        state, validator = await run_validator()
        assert state["validation_passed"] is True
        assert state["validator_errors"] == []
        assert state["validator_warnings"] == []
        assert validator.get_last_result()["passed"] is True

    async def test_invalid_solution_fails(self):
        state, validator = await run_validator(proposed_solution="")
        assert state["validation_passed"] is False
        assert "Solution is empty" in state["validator_errors"]
        assert validator.get_last_result()["passed"] is False

    async def test_warnings_do_not_fail(self):
        state, _ = await run_validator(recommended_methods=[])
        assert state["validation_passed"] is True
        assert state["validator_warnings"]

    async def test_appends_reasoning_log(self):
        state, _ = await run_validator()
        assert state["reasoning_log"][0]["agent"] == "Validator"
        assert state["reasoning_log"][0]["step"] == "validation"

    async def test_does_not_require_all_state_keys(self):
        validator = Validator()
        state = await validator.process({"proposed_solution": VALID_SOLUTION})
        assert state["validation_passed"] is True

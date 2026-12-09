# tests/unit/test_editor.py
"""Юнит-тесты Editor."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from backend.agents import base
from backend.agents.editor import Editor

SOLUTION = (
    "Применить тепловую трубку и увеличить площадь радиатора, "
    "чтобы отводить тепло без вентилятора."
)


def make_settings(**overrides) -> SimpleNamespace:
    data = {
        "TRIZ_ENGINE": "ollama",
        "HF_EDITOR_MODEL": "",
        "EDITOR_MODEL": "qwen2.5:7b",
        "LLM_MODEL": "qwen2.5:7b",
        "ollama_url": "http://localhost:11434/api/generate",
    }
    data.update(overrides)
    return SimpleNamespace(**data)


@pytest.fixture
def editor(monkeypatch):
    monkeypatch.setattr(base, "get_settings", lambda: make_settings())
    return Editor(engine="ollama")


def make_state(**overrides):
    state = {
        "project_name": "Test",
        "task_text": "Снизить нагрев корпуса",
        "desired_result": "Корпус не греется",
        "proposed_solution": SOLUTION,
        "recommended_methods": ["resource_analysis"],
        "validator_errors": ["Solution is too short"],
        "validator_warnings": [],
        "critic_suggestions": ["Добавить расчёт"],
        "reasoning_log": [],
    }
    state.update(overrides)
    return state


class TestSkips:
    async def test_skips_when_critic_failed(self, editor, monkeypatch):
        call = AsyncMock(return_value="не должно вызваться")
        monkeypatch.setattr(editor, "_call_llm", call)

        state = await editor.process(make_state(critic_failed=True))

        assert state["editor_changed"] is False
        assert state["editor_failed"] is False
        assert state["reasoning_log"][-1]["note"] == "Skipped: critic_failed"
        call.assert_not_awaited()

    async def test_skips_without_issues(self, editor, monkeypatch):
        call = AsyncMock(return_value="не должно вызваться")
        monkeypatch.setattr(editor, "_call_llm", call)

        state = await editor.process(
            make_state(
                validator_errors=[],
                validator_warnings=[],
                critic_suggestions=[],
            )
        )

        assert state["editor_changed"] is False
        assert state["editor_failed"] is False
        assert state["reasoning_log"][-1]["note"] == "No issues to fix"
        call.assert_not_awaited()


class TestEditing:
    async def test_applies_correction(self, editor, monkeypatch):
        monkeypatch.setattr(
            editor,
            "_call_llm",
            AsyncMock(return_value="Исправленное решение с расчётом."),
        )

        state = await editor.process(make_state())

        assert state["editor_changed"] is True
        assert state["editor_failed"] is False
        assert state["proposed_solution"] == "Исправленное решение с расчётом."
        assert state["editor_original"] == SOLUTION
        assert state["editor_iterations"] == 1

    async def test_cleans_json_wrapper(self, editor, monkeypatch):
        monkeypatch.setattr(
            editor,
            "_call_llm",
            AsyncMock(return_value='{"solution": "Решение из JSON."}'),
        )

        state = await editor.process(make_state())

        assert state["proposed_solution"] == "Решение из JSON."
        assert state["editor_changed"] is True

    async def test_empty_correction_keeps_original(self, editor, monkeypatch):
        monkeypatch.setattr(editor, "_call_llm", AsyncMock(return_value=""))

        state = await editor.process(make_state())

        assert state["editor_failed"] is True
        assert state["editor_changed"] is False
        assert state["proposed_solution"] == SOLUTION
        assert state["editor_corrected"] == SOLUTION

    async def test_llm_error_keeps_original(self, editor, monkeypatch):
        monkeypatch.setattr(
            editor,
            "_call_llm",
            AsyncMock(side_effect=httpx.TimeoutException("timeout")),
        )

        state = await editor.process(make_state())

        assert state["editor_failed"] is True
        assert state["proposed_solution"] == SOLUTION

    async def test_identical_text_is_not_change(self, editor, monkeypatch):
        monkeypatch.setattr(editor, "_call_llm", AsyncMock(return_value=SOLUTION))

        state = await editor.process(make_state())

        assert state["editor_changed"] is False
        assert state["editor_failed"] is False

    async def test_iterations_accumulate(self, editor, monkeypatch):
        calls = AsyncMock(side_effect=["Правка один.", "Правка два."])
        monkeypatch.setattr(editor, "_call_llm", calls)

        state = await editor.process(make_state())
        state = await editor.process(state)

        assert state["editor_iterations"] == 2
        assert state["proposed_solution"] == "Правка два."


class TestPrompt:
    def test_editor_uses_real_agent_call_after_stub_removal(self):
        from backend.agents.base import Agent

        assert Editor._call_llm is Agent._call_llm

    def test_prompt_contains_issues_and_solution(self, editor):
        prompt = editor._build_prompt(
            project_name="Proj",
            task_text="Task",
            desired_result="Goal",
            solution=SOLUTION,
            recommended=["resource_analysis"],
            errors=["ошибка"],
            warnings=["предупреждение"],
            suggestions=["замечание"],
        )
        assert SOLUTION in prompt
        assert "[ошибка] ошибка" in prompt
        assert "[предупреждение] предупреждение" in prompt
        assert "[замечание критика] замечание" in prompt
        assert "Ресурсный анализ" in prompt

    def test_format_issues_empty(self, editor):
        assert editor._format_issues([], [], []) == "- нет"


class TestModelSelection:
    def test_ollama_prefix_stripped(self, monkeypatch):
        monkeypatch.setattr(
            base,
            "get_settings",
            lambda: make_settings(EDITOR_MODEL="ollama/qwen2.5:7b"),
        )
        assert Editor(engine="ollama").model_name == "qwen2.5:7b"

    def test_temperature_for_creativity(self, editor):
        assert editor.temperature == 0.3

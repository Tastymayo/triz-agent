# tests/unit/test_critic.py
"""Юнит-тесты Critic."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from backend.agents import base
from backend.agents import critic as critic_module
from backend.agents.critic import Critic


def make_settings(**overrides) -> SimpleNamespace:
    data = {
        "TRIZ_ENGINE": "ollama",
        "HF_CRITIC_MODEL": "",
        "CRITIC_MODEL": "qwen2.5:7b",
        "LLM_MODEL": "qwen2.5:7b",
        "ollama_url": "http://localhost:11434/api/generate",
    }
    data.update(overrides)
    return SimpleNamespace(**data)


@pytest.fixture
def critic(monkeypatch):
    monkeypatch.setattr(base, "get_settings", lambda: make_settings())
    return Critic(engine="ollama")


def make_state(**overrides):
    state = {
        "project_name": "Test",
        "task_text": "Снизить нагрев корпуса",
        "desired_result": "Корпус не греется",
        "proposed_solution": "Применить тепловую трубку и радиатор.",
        "recommended_methods": ["resource_analysis", "ifr"],
        "problem_domain": "technical",
        "reasoning_log": [],
    }
    state.update(overrides)
    return state


class TestJsonSpans:
    def test_simple_object(self):
        assert len(Critic._extract_json_spans('{"a": 1}')) == 1

    def test_nested_object(self):
        spans = Critic._extract_json_spans('{"a": {"b": 1}}')
        assert spans == ['{"a": {"b": 1}}']

    def test_two_objects(self):
        assert len(Critic._extract_json_spans('{"a": 1} {"b": 2}')) == 2

    def test_braces_inside_string(self):
        spans = Critic._extract_json_spans('{"reasoning": "with {braces}"}')
        assert len(spans) == 1

    def test_escaped_quotes_inside_string(self):
        raw = '{"reasoning": "with \\"escaped\\" quotes"}'
        spans = Critic._extract_json_spans(raw)
        assert len(spans) == 1

    def test_no_objects(self):
        assert Critic._extract_json_spans("no json here") == []


class TestParseResponse:
    def test_valid_object(self, critic):
        raw = (
            '{"relevance": 8, "feasibility": 7, "triz_grounding": 9, '
            '"clarity": 8, "overall_score": 8, "reasoning": "ok", '
            '"suggestions": [], "missing_methods": []}'
        )
        parsed = critic._parse_json_response(raw)
        assert parsed["overall_score"] == 8
        assert parsed["triz_grounding"] == 9

    def test_fenced_json(self, critic):
        raw = '```json\n{"relevance": 8, "feasibility": 7, "triz_grounding": 9, "clarity": 8, "overall_score": 8}\n```'
        parsed = critic._parse_json_response(raw)
        assert parsed["relevance"] == 8

    def test_json_surrounded_by_text(self, critic):
        raw = (
            'Вот оценка: {"relevance": 8, "feasibility": 7, '
            '"triz_grounding": 9, "clarity": 8, "overall_score": 8} готово'
        )
        parsed = critic._parse_json_response(raw)
        assert parsed["overall_score"] == 8

    def test_invalid_json_uses_fallback(self, critic):
        parsed = critic._parse_json_response("не json и без оценок")
        assert parsed["failed"] is True
        assert parsed["overall_score"] is None

    def test_object_without_expected_keys_returns_first(self, critic):
        parsed = critic._parse_json_response('{"overall_score": 5, "note": "x"}')
        assert parsed["overall_score"] == 5

    def test_failed_key_removed(self, critic):
        raw = (
            '{"relevance": 8, "feasibility": 7, "triz_grounding": 9, '
            '"clarity": 8, "overall_score": 8, "failed": true}'
        )
        parsed = critic._parse_json_response(raw)
        assert "failed" not in parsed

    def test_prefers_complete_object(self, critic):
        raw = (
            '{"overall_score": 1}'
            '{"relevance": 8, "feasibility": 7, "triz_grounding": 9, '
            '"clarity": 8, "overall_score": 8}'
        )
        parsed = critic._parse_json_response(raw)
        assert parsed["overall_score"] == 8


class TestFallback:
    def test_textual_scores(self, critic):
        raw = (
            "RELEVANCE: 8\nFEASIBILITY: 6\nTRIZ_GROUNDING: 7\n"
            "CLARITY: 9\nOVERALL_SCORE: 7\nREASONING: hey\n"
            "SUGGESTIONS:\n- добавить расчёт\n"
        )
        parsed = critic._fallback_extract(raw)
        assert parsed["relevance"] == 8.0
        assert parsed["overall_score"] == 7.0
        assert parsed["failed"] is True
        assert parsed["suggestions"] == ["добавить расчёт"]

    def test_fallback_evaluation(self, critic):
        evaluation = critic._get_fallback_evaluation("boom")
        assert evaluation["overall_score"] is None
        assert evaluation["failed"] is True
        assert "boom" in evaluation["reasoning"]

    def test_list_block_stops_at_blank_line(self, critic):
        text = "SUGGESTIONS:\n- first\n- second\n\nMISSING: x"
        assert critic._extract_list_block(text, "SUGGESTIONS") == [
            "first",
            "second",
        ]


class TestProcess:
    async def test_llm_evaluation_fills_state(self, critic, monkeypatch):
        monkeypatch.setattr(
            critic,
            "_call_llm",
            AsyncMock(
                return_value=(
                    '{"relevance": 5.0, "feasibility": 5.0, '
                    '"triz_grounding": 5.0, "clarity": 5.0, '
                    '"overall_score": 5.0, "reasoning": "ok", '
                    '"suggestions": [], "missing_methods": []}'
                )
            ),
        )

        state = await critic.process(make_state())
        assert state["critic_score"] == 5.0
        assert state["critic_failed"] is False
        assert state["critic_passed"] is False
        assert state["critic_suggestions"] == []
        assert state["reasoning_log"][-1]["agent"] == "Critic"

    async def test_uses_real_agent_call_after_stub_removal(self):
        from backend.agents.base import Agent

        assert Critic._call_llm is Agent._call_llm

    async def test_timeout_marks_failed(self, critic, monkeypatch):
        monkeypatch.setattr(
            critic,
            "_call_llm",
            AsyncMock(side_effect=httpx.TimeoutException("timeout")),
        )
        state = await critic.process(make_state())
        assert state["critic_failed"] is True
        assert state["critic_score"] is None

    async def test_http_error_marks_failed(self, critic, monkeypatch):
        request = httpx.Request("POST", "http://localhost:11434/api/generate")
        response = httpx.Response(500, request=request)
        error = httpx.HTTPStatusError("boom", request=request, response=response)
        monkeypatch.setattr(critic, "_call_llm", AsyncMock(side_effect=error))

        state = await critic.process(make_state())
        assert state["critic_failed"] is True
        assert state["critic_score"] is None

    async def test_unexpected_error_marks_failed(self, critic, monkeypatch):
        monkeypatch.setattr(
            critic, "_call_llm", AsyncMock(side_effect=RuntimeError("boom"))
        )
        state = await critic.process(make_state())
        assert state["critic_failed"] is True

    async def test_llm_response_is_parsed(self, critic, monkeypatch):
        raw = (
            '{"relevance": 9, "feasibility": 8, "triz_grounding": 9, '
            '"clarity": 8, "overall_score": 9, "reasoning": "good", '
            '"suggestions": ["add numbers"], "missing_methods": ["ariz"]}'
        )
        monkeypatch.setattr(critic, "_call_llm", AsyncMock(return_value=raw))

        state = await critic.process(make_state())
        assert state["critic_score"] == 9
        assert state["critic_passed"] is True
        assert state["critic_suggestions"] == ["add numbers"]
        assert state["critic_missing_methods"] == ["ariz"]
        assert critic.get_last_result()["overall_score"] == 9


class TestPrompt:
    def test_prompt_contains_inputs(self, critic):
        prompt = critic._build_prompt(
            project_name="Proj",
            task_text="Task",
            desired_result="Goal",
            solution="Solution",
            recommended=["resource_analysis"],
            domain="technical",
        )
        assert "Proj" in prompt
        assert "Task" in prompt
        assert "Goal" in prompt
        assert "Solution" in prompt
        assert "Ресурсный анализ" in prompt
        assert "Домен: техника" in prompt

    def test_scoring_rules_include_domain(self, critic):
        rules = critic._build_scoring_rules("it")
        assert "IT" in rules or "ПО" in rules

    def test_unknown_domain_uses_general(self, critic):
        rules = critic._build_scoring_rules("unknown")
        assert "Домен не указан" in rules

    def test_few_shot_is_universal(self, critic):
        assert critic._build_few_shot("technical") == critic_module._UNIVERSAL_FEWSHOT


class TestModelSelection:
    def test_ollama_prefix_stripped(self, monkeypatch):
        monkeypatch.setattr(
            base,
            "get_settings",
            lambda: make_settings(CRITIC_MODEL="ollama/qwen2.5:7b"),
        )
        assert Critic(engine="ollama").model_name == "qwen2.5:7b"

    def test_falls_back_to_llm_model(self, monkeypatch):
        monkeypatch.setattr(
            base,
            "get_settings",
            lambda: make_settings(CRITIC_MODEL="", LLM_MODEL="llama3"),
        )
        assert Critic(engine="ollama").model_name == "llama3"

    def test_huggingface_engine_creates_wrapper(self, monkeypatch):
        monkeypatch.setattr(
            base,
            "get_settings",
            lambda: make_settings(
                TRIZ_ENGINE="huggingface",
                HF_CRITIC_MODEL="Qwen/Qwen2.5-7B-Instruct",
            ),
        )
        critic = Critic(engine="huggingface")
        assert critic.hf_llm is not None
        assert critic.model_name == "Qwen/Qwen2.5-7B-Instruct"

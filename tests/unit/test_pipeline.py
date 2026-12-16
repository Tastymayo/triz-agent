# tests/unit/test_pipeline.py
"""Тесты сервисного пайплайна: режимы, промпт, ансамбль, кэш."""

import pytest

from backend.core.exceptions import (
    EngineFallbackTriggeredError,
    UnknownEvalModeError,
)
from backend.core.models import KIND_CASE, KIND_TERM, EnsembleVariant, KnowledgeEntry
from backend.services import pipeline

TASK = "Снизить вибрацию насоса без роста стоимости"
DESIRED = "вибрация в норме, цена не выше"

TERM = KnowledgeEntry(
    id="t1",
    kind=KIND_TERM,
    title="Идеальный конечный результат",
    text="ИКР: полезное действие выполняется само, без затрат.",
)

CASE = KnowledgeEntry(
    id="c1",
    kind=KIND_CASE,
    title="Вибрация насоса",
    text="Насос вибрировал на резонансе.",
    solution="Изменили собственную частоту рамы.",
    methods="principles_40",
    score=0.87,
)

SOLUTION = (
    "Техническое противоречие: жёсткость рамы повышает массу. "
    "ИКР: рама сама гасит колебания. Применяем принцип динамичности "
    "и ресурсный анализ: используем демпфер из отходов производства."
)


class FakeCache:
    def __init__(self, hit=None):
        self.hit = hit
        self.saved = []

    async def get_cached(self, *args, **kwargs):
        return self.hit

    async def save_cache(self, *args, **kwargs):
        self.saved.append((args, kwargs))


class FakeKnowledgeManager:
    def __init__(self):
        self.queries = []

    async def search_terms(self, query, top_n=5):
        self.queries.append(query)
        return [TERM]


class FakeSupervisor:
    instances = []

    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs
        self.state = None
        FakeSupervisor.instances.append(self)

    async def process(self, state):
        self.state = dict(state)
        updated = dict(state)
        updated["proposed_solution"] = state["proposed_solution"] + " (уточнено)"
        updated["validation_passed"] = True
        updated["critic_score"] = 9.0
        updated["critic_relevance"] = 9
        updated["critic_feasibility"] = 8
        updated["critic_triz_grounding"] = 9
        updated["critic_clarity"] = 9
        updated["critic_reasoning"] = "Хорошо"
        updated["critic_suggestions"] = []
        updated["critic_missing_methods"] = []
        updated["editor_changed"] = True
        updated["supervisor_iterations"] = 1
        updated["reasoning_log"] = [{"agent": "critic"}]
        return updated


@pytest.fixture
def patched(monkeypatch):
    cache = FakeCache()
    km = FakeKnowledgeManager()
    calls = {"generate": [], "hybrid": [], "recommend": []}

    async def fake_generate(prompt, engine_used, model_name, temperature=0.3):
        calls["generate"].append(
            {"prompt": prompt, "engine": engine_used, "model": model_name}
        )
        return SOLUTION

    async def fake_hybrid(query, kind=None, top_n=5):
        calls["hybrid"].append({"query": query, "kind": kind})
        return [CASE]

    def fake_recommend(task_text, desired_result="", cases=(), forced=None, limit=4):
        calls["recommend"].append({"forced": forced})
        if forced:
            return list(forced)
        return ["ifr", "principles_40"]

    async def fake_get_engine(requested, hf_model=None):
        return "ollama"

    monkeypatch.setattr(pipeline, "cache_manager", cache)
    monkeypatch.setattr(pipeline, "knowledge_manager", km)
    monkeypatch.setattr(pipeline, "hybrid_search", fake_hybrid)
    monkeypatch.setattr(pipeline, "recommend_methods", fake_recommend)
    monkeypatch.setattr(pipeline, "_generate", fake_generate)
    monkeypatch.setattr(pipeline.engine_manager, "get_engine", fake_get_engine)
    monkeypatch.setattr(pipeline, "Supervisor", FakeSupervisor)

    return {"cache": cache, "km": km, "calls": calls}


class TestPrompt:
    def test_includes_all_sections(self):
        prompt = pipeline.build_solution_prompt(
            TASK,
            desired_result=DESIRED,
            methods=["ifr", "principles_40"],
            terms=[TERM],
            cases=[CASE],
            domain="mechanical",
        )
        assert TASK in prompt
        assert DESIRED in prompt
        assert "Идеальный конечный результат (ИКР)" in prompt
        assert "40 приёмов устранения технических противоречий" in prompt
        assert "ifr" not in prompt
        assert "principles_40" not in prompt
        assert "Насос вибрировал на резонансе" in prompt
        assert "Изменили собственную частоту" in prompt
        assert "mechanical" in prompt
        assert "ИКР" in prompt

    def test_method_ids_are_humanized_everywhere(self):
        prompt = pipeline.build_solution_prompt(
            TASK,
            methods=["ifr", "principles_40"],
            cases=[CASE],
        )
        for raw_id in ("ifr", "principles_40", "resource_analysis", "su_field"):
            assert raw_id not in prompt

    def test_long_rag_entries_are_clipped(self):
        long_term = KnowledgeEntry(
            id="t2",
            kind=KIND_TERM,
            title="Длинный термин",
            text="а" * 2000,
        )
        long_case = KnowledgeEntry(
            id="c2",
            kind=KIND_CASE,
            title="Длинный кейс",
            text="б" * 2000,
            solution="в" * 2000,
        )
        prompt = pipeline.build_solution_prompt(
            TASK,
            terms=[long_term],
            cases=[long_case],
        )
        assert len(prompt) < 4000
        assert "…" in prompt

    def test_minimal_prompt_has_no_optional_sections(self):
        prompt = pipeline.build_solution_prompt(TASK)
        assert "Рекомендованные методы" not in prompt
        assert "Справочные понятия" not in prompt
        assert "Похожие решённые задачи" not in prompt


class TestModes:
    async def test_baseline_has_no_methods_or_cases(self, patched):
        result = await pipeline.perform_solution(TASK, DESIRED, eval_mode="baseline")
        prompt = patched["calls"]["generate"][0]["prompt"]
        assert "Рекомендованные методы" not in prompt
        assert "Похожие решённые задачи" not in prompt
        assert patched["calls"]["hybrid"] == []
        assert result["eval_mode"] == "baseline"

    async def test_methods_mode_adds_methods_but_no_cases(self, patched):
        result = await pipeline.perform_solution(TASK, DESIRED, eval_mode="methods")
        prompt = patched["calls"]["generate"][0]["prompt"]
        assert "Рекомендованные методы" in prompt
        assert "Справочные понятия ТРИЗ" in prompt
        assert "Похожие решённые задачи" not in prompt
        assert result["recommended_methods"] == ["ifr", "principles_40"]
        assert result["cases_used"] == []

    async def test_rag_mode_adds_cases(self, patched):
        result = await pipeline.perform_solution(TASK, DESIRED, eval_mode="rag")
        prompt = patched["calls"]["generate"][0]["prompt"]
        assert "Похожие решённые задачи" in prompt
        assert result["cases_used"] == [CASE]
        assert patched["calls"]["hybrid"][0]["kind"] == KIND_CASE

    async def test_full_mode_runs_supervisor(self, patched):
        FakeSupervisor.instances.clear()
        result = await pipeline.perform_solution(TASK, DESIRED, eval_mode="full")

        assert len(FakeSupervisor.instances) == 1
        supervised = FakeSupervisor.instances[0].state
        assert supervised["use_critic"] is True
        assert supervised["use_editor"] is True
        assert result["critic_score"] == 9.0
        assert result["iterations"] == 1
        assert result["editor_changed"] is True
        assert result["solution"].endswith("(уточнено)")

    async def test_unknown_mode_raises(self, patched):
        with pytest.raises(UnknownEvalModeError):
            await pipeline.perform_solution(TASK, eval_mode="nope")

    async def test_forced_methods_replace_autodetect(self, patched):
        await pipeline.perform_solution(
            TASK, eval_mode="methods", forced_methods=["ariz"]
        )
        assert patched["calls"]["recommend"][0]["forced"] == ["ariz"]


class TestCacheFlow:
    async def test_cache_hit_skips_generation(self, patched):
        from backend.data.cache import CacheHit

        patched["cache"].hit = CacheHit(
            solution="Готовое решение из кэша",
            engine_used="ollama",
            model_used="qwen2.5:7b",
            recommended_methods=["ifr"],
        )

        result = await pipeline.perform_solution(TASK, DESIRED, eval_mode="full")

        assert result["cached"] is True
        assert result["solution"] == "Готовое решение из кэша"
        assert patched["calls"]["generate"] == []

    async def test_cache_hit_humanizes_legacy_method_ids(self, patched):
        from backend.data.cache import CacheHit

        patched["cache"].hit = CacheHit(
            solution="1. ifr: без искр.\n2. principles_40: приём 4.",
            engine_used="ollama",
            model_used="qwen2.5:7b",
            recommended_methods=["ifr", "principles_40"],
        )

        result = await pipeline.perform_solution(TASK, DESIRED, eval_mode="full")

        assert "ifr" not in result["solution"]
        assert "principles_40" not in result["solution"]
        assert "Идеальный конечный результат (ИКР): без искр." in result["solution"]

    async def test_cache_miss_saves_solution(self, patched):
        await pipeline.perform_solution(TASK, DESIRED, eval_mode="full")
        assert len(patched["cache"].saved) == 1

    async def test_non_default_domain_is_not_cached(self, patched):
        await pipeline.perform_solution(
            TASK, DESIRED, eval_mode="full", domain="mechanical"
        )
        assert patched["cache"].saved == []

    async def test_forced_methods_are_not_cached(self, patched):
        await pipeline.perform_solution(
            TASK, DESIRED, eval_mode="methods", forced_methods=["ifr"]
        )
        assert patched["cache"].saved == []


class TestEngineResolution:
    async def test_strict_ollama_raises_on_fallback(self, patched, monkeypatch):
        async def fake_get_engine(requested, hf_model=None):
            return "huggingface"

        monkeypatch.setattr(pipeline.engine_manager, "get_engine", fake_get_engine)

        with pytest.raises(EngineFallbackTriggeredError):
            await pipeline.perform_solution(
                TASK, eval_mode="baseline", engine="ollama", strict_engine=True
            )

    async def test_non_strict_allows_fallback(self, patched, monkeypatch):
        async def fake_get_engine(requested, hf_model=None):
            return "huggingface"

        monkeypatch.setattr(pipeline.engine_manager, "get_engine", fake_get_engine)

        result = await pipeline.perform_solution(
            TASK, eval_mode="baseline", engine="ollama"
        )
        assert result["engine_used"] == "huggingface"


class TestActiveLearningLink:
    async def test_low_critic_score_queues_example(self, patched, monkeypatch):
        queued = {}

        class LowScoreSupervisor:
            def __init__(self, *args, **kwargs):
                pass

            async def process(self, state):
                updated = dict(state)
                updated["proposed_solution"] = state["proposed_solution"]
                updated["validation_passed"] = True
                updated["critic_score"] = 5.0
                updated["supervisor_iterations"] = 1
                updated["reasoning_log"] = []
                return updated

        class FakeActiveLearning:
            async def add_uncertain_example(self, **kwargs):
                queued.update(kwargs)
                return "example-id"

        monkeypatch.setattr(pipeline, "Supervisor", LowScoreSupervisor)
        monkeypatch.setattr(pipeline, "active_learning_manager", FakeActiveLearning())

        await pipeline.perform_solution(
            TASK, DESIRED, eval_mode="full", project_name="p1"
        )

        assert queued["critic_score"] == 5.0
        assert queued["task_text"] == TASK
        assert queued["project_name"] == "p1"

    async def test_high_score_is_not_queued(self, patched, monkeypatch):
        queued = []

        class FakeActiveLearning:
            async def add_uncertain_example(self, **kwargs):
                queued.append(kwargs)

        monkeypatch.setattr(pipeline, "active_learning_manager", FakeActiveLearning())

        await pipeline.perform_solution(TASK, DESIRED, eval_mode="full")

        assert queued == []

    async def test_queue_failure_does_not_break_solution(self, patched, monkeypatch):
        class FailingActiveLearning:
            async def add_uncertain_example(self, **kwargs):
                raise RuntimeError("queue down")

        class LowScoreSupervisor:
            def __init__(self, *args, **kwargs):
                pass

            async def process(self, state):
                updated = dict(state)
                updated["validation_passed"] = False
                updated["critic_score"] = 4.0
                updated["supervisor_iterations"] = 1
                updated["reasoning_log"] = []
                return updated

        monkeypatch.setattr(pipeline, "Supervisor", LowScoreSupervisor)
        monkeypatch.setattr(
            pipeline, "active_learning_manager", FailingActiveLearning()
        )

        result = await pipeline.perform_solution(TASK, eval_mode="full")
        assert result["solution"]


class TestSelectBestVariant:
    def test_picks_max_score(self):
        variants = [
            EnsembleVariant(model="a", solution="x", critic_score=6.0),
            EnsembleVariant(model="b", solution="yy", critic_score=9.0),
            EnsembleVariant(model="c", solution="zzz", critic_score=7.0),
        ]
        assert pipeline.select_best_variant(variants).model == "b"

    def test_tie_broken_by_length(self):
        variants = [
            EnsembleVariant(model="short", solution="x", critic_score=8.0),
            EnsembleVariant(model="long", solution="x" * 20, critic_score=8.0),
        ]
        assert pipeline.select_best_variant(variants).model == "long"

    def test_all_unscored_returns_first(self):
        variants = [
            EnsembleVariant(model="a", solution="x"),
            EnsembleVariant(model="b", solution="y"),
        ]
        assert pipeline.select_best_variant(variants).model == "a"


class TestHelpers:
    def test_empty_result_has_all_details_keys(self):
        result = pipeline.empty_result()
        for key in (
            "recommended_methods",
            "terms_used",
            "cases_used",
            "validation_passed",
            "critic_score",
            "critic_relevance",
            "critic_feasibility",
            "critic_triz_grounding",
            "critic_clarity",
            "critic_reasoning",
            "critic_suggestions",
            "critic_missing_methods",
            "editor_changed",
            "iterations",
            "reasoning_log",
            "solution",
            "model_used",
            "engine_used",
            "eval_mode",
            "cached",
        ):
            assert key in result

    def test_entry_to_ref(self):
        ref = pipeline.entry_to_ref(CASE)
        assert ref["id"] == "c1"
        assert ref["title"] == "Вибрация насоса"
        assert ref["score"] == 0.87

    async def test_safe_perform_solution_swallows_errors(self, monkeypatch, patched):
        async def boom(*args, **kwargs):
            raise RuntimeError("LLM down")

        monkeypatch.setattr(pipeline, "perform_solution", boom)

        ok, result = await pipeline.safe_perform_solution(TASK)
        assert ok is False
        assert "LLM down" in result["critic_reasoning"]

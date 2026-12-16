# backend/services/pipeline.py
"""Центральный пайплайн решения изобретательских задач.

Аналог ``perform_translation`` из методички. Здесь в одном месте
собираются все компоненты сервиса:

- подбор методов ТРИЗ (``method_selector``);
- RAG по терминам и кейсам (BM25 + Qdrant);
- вызов LLM (Ollama или HuggingFace);
- multi-agent слой (Validator → Critic → Editor);
- кэш и очередь HITL.

Модуль намеренно не зависит от FastAPI: его вызывают роуты (этап 9),
Celery-задачи (этап 11) и eval-скрипты (этап 12).

Ablation-режимы (``EVAL_MODE``) — четыре, по числу компонентов:

============  ==========  ==========  ========
режим         методы      RAG-кейсы   агенты
============  ==========  ==========  ========
baseline      нет         нет         нет
methods       да          нет         нет
rag           да          да          нет
full          да          да          да
============  ==========  ==========  ========
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.agents.supervisor import Supervisor
from backend.agents.validator import Validator
from backend.core.config import get_settings
from backend.core.constants import CRITIC_PASS_THRESHOLD, TRIZ_METHODS
from backend.core.exceptions import (
    EngineFallbackTriggeredError,
    UnknownEvalModeError,
)
from backend.core.models import KIND_CASE, EnsembleVariant, KnowledgeEntry
from backend.data.cache import cache_manager
from backend.data.engine_manager import engine_manager
from backend.data.knowledge_manager import knowledge_manager
from backend.hitl.active_learning import active_learning_manager
from backend.retrieval.hybrid_retriever import hybrid_search
from backend.services.method_selector import recommend_methods
from backend.utils.llm_client import call_ollama_with_model
from backend.utils.llm_processing import clean_solution, humanize_method_ids

logger = logging.getLogger(__name__)

settings = get_settings()

CACHEABLE_DOMAIN = "general"

_MODE_CONFIG: Dict[str, Dict[str, Any]] = {
    "baseline": {
        "use_methods": False,
        "use_terms": False,
        "retrieval": None,
        "use_critic": False,
        "use_editor": False,
    },
    "methods": {
        "use_methods": True,
        "use_terms": True,
        "retrieval": None,
        "use_critic": False,
        "use_editor": False,
    },
    "rag": {
        "use_methods": True,
        "use_terms": True,
        "retrieval": "hybrid",
        "use_critic": False,
        "use_editor": False,
    },
    "full": {
        "use_methods": True,
        "use_terms": True,
        "retrieval": "hybrid",
        "use_critic": True,
        "use_editor": True,
    },
}

_ALL_MODES: Tuple[str, ...] = tuple(_MODE_CONFIG.keys())


def _normalize_model_name(name: Optional[str]) -> str:
    return (name or "").replace("ollama/", "").strip() or "unknown"


def _mode_config(mode: str) -> Dict[str, Any]:
    if mode not in _MODE_CONFIG:
        raise UnknownEvalModeError(
            f"Unknown eval_mode='{mode}'",
            context={"mode": mode, "supported_modes": list(_ALL_MODES)},
        )
    return _MODE_CONFIG[mode]


# ---------------------------------------------------------------------------
# Промпт
# ---------------------------------------------------------------------------
# Ограничиваем длину каждой записи RAG-контекста: промпт должен
# помещаться в окно модели вместе с ответом, иначе генерация обрывается.
_MAX_TERM_CHARS = 600
_MAX_CASE_PROBLEM_CHARS = 500
_MAX_CASE_SOLUTION_CHARS = 700


def _clip(text: str, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _format_methods(methods: Sequence[str]) -> str:
    # Только человекочитаемые названия: машинные id модель часто
    # копирует в ответ как обычный текст (``ifr``, ``principles_40``).
    return "\n".join(f"- {TRIZ_METHODS.get(method, method)}" for method in methods)


def _format_terms(terms: Sequence[KnowledgeEntry]) -> str:
    return "\n".join(
        f"- {entry.title}: {_clip(entry.text, _MAX_TERM_CHARS)}" for entry in terms
    )


def _format_cases(cases: Sequence[KnowledgeEntry]) -> str:
    blocks = []
    for entry in cases:
        score = getattr(entry, "score", None)
        score_suffix = f" (релевантность: {score:.2f})" if score is not None else ""
        block = (
            f"Задача: {_clip(entry.text, _MAX_CASE_PROBLEM_CHARS)}\n"
            f"Решение: {_clip(entry.solution, _MAX_CASE_SOLUTION_CHARS)}"
        )
        if entry.methods:
            method_titles = [
                TRIZ_METHODS.get(item.strip(), item.strip())
                for item in str(entry.methods).split(",")
                if item.strip()
            ]
            block += "\nМетоды: " + ", ".join(method_titles)
        blocks.append(block + score_suffix)
    return "\n\n".join(blocks)


def build_solution_prompt(
    task_text: str,
    desired_result: str = "",
    methods: Optional[Sequence[str]] = None,
    terms: Optional[Sequence[KnowledgeEntry]] = None,
    cases: Optional[Sequence[KnowledgeEntry]] = None,
    domain: str = "general",
) -> str:
    """Собирает промпт первичной генерации решения."""

    prompt = (
        "Ты — инженер-изобретатель и эксперт по ТРИЗ. "
        "Предложи конкретное решение задачи.\n\n"
        f"Задача: {task_text}\n"
    )
    if desired_result:
        prompt += f"Желаемый результат: {desired_result}\n"
    if domain and domain != "general":
        prompt += f"Домен: {domain}. Учитывай ограничения этого домена.\n"

    if methods:
        prompt += (
            "\nРекомендованные методы ТРИЗ (используй их явно):\n"
            f"{_format_methods(methods)}\n"
        )
    if terms:
        prompt += f"\nСправочные понятия ТРИЗ:\n{_format_terms(terms)}\n"
    if cases:
        prompt += f"\nПохожие решённые задачи:\n{_format_cases(cases)}\n"

    prompt += (
        "\nТребования к ответу:\n"
        "- сформулируй техническое противоречие и идеальный конечный результат;\n"
        "- опиши, как именно применены рекомендованные методы, называя их по-русски;\n"
        "- не выводи служебные латинские идентификаторы методов;\n"
        "- решение должно быть конкретным, проверяемым и завершённым;\n"
        "- не добавляй факты, которых нет в условии;\n"
        "- верни только текст решения, без JSON, заголовков и пояснений.\n"
        "\nРешение:"
    )
    return prompt


async def generate_with_model(
    prompt: str,
    model_name: str,
    temperature: float = 0.3,
) -> str:
    """Первичная генерация через Ollama.

    Отдельная функция нужна ансамблю: там модель задаётся на каждый
    вариант, а не берётся из настроек.
    """

    return await call_ollama_with_model(
        prompt,
        model_name,
        temperature=temperature,
    )


async def _generate(
    prompt: str,
    engine_used: str,
    model_name: str,
    temperature: float = 0.3,
) -> str:
    if engine_used == "huggingface":
        from backend.utils.hf_llm import get_hf_llm

        return await get_hf_llm(model_name).generate(
            prompt,
            max_new_tokens=512,
            temperature=temperature if temperature > 0 else 0.0,
            seed=42,
        )
    return await generate_with_model(prompt, model_name, temperature=temperature)


# ---------------------------------------------------------------------------
# Ансамбль
# ---------------------------------------------------------------------------
def select_best_variant(variants: List[EnsembleVariant]) -> EnsembleVariant:
    """Выбирает лучший вариант: max score, при равенстве — длиннее."""

    max_score = max((variant.critic_score or 0.0) for variant in variants)

    if max_score == 0.0 and all(v.critic_score is None for v in variants):
        logger.warning("Ensemble: no variant was scored by the critic; using first")
        return variants[0]

    tied = [
        variant for variant in variants if (variant.critic_score or 0.0) == max_score
    ]
    if len(tied) == 1:
        return tied[0]

    logger.info(
        "Ensemble: %d variants tied at score %s; breaking tie by length",
        len(tied),
        max_score,
    )
    return max(tied, key=lambda variant: len(variant.solution or ""))


# ---------------------------------------------------------------------------
# Результат
# ---------------------------------------------------------------------------
def empty_result(
    engine: Optional[str] = None,
    translator: str = "cache",
    model: Optional[str] = None,
    eval_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Пустой результат с полным набором ключей.

    Используется для кэш-попадания и для ошибок: роут не должен падать
    на ``KeyError`` из-за отсутствующего поля.
    """

    return {
        "solution": "",
        "solution_raw": "",
        "solution_after_agents": None,
        "recommended_methods": [],
        "terms_used": [],
        "cases_used": [],
        "validation_passed": None,
        "critic_score": None,
        "critic_relevance": None,
        "critic_feasibility": None,
        "critic_triz_grounding": None,
        "critic_clarity": None,
        "critic_reasoning": None,
        "critic_suggestions": [],
        "critic_missing_methods": [],
        "editor_changed": False,
        "iterations": 0,
        "cached": False,
        "translator": translator,
        "engine_used": engine,
        "model_used": model,
        "eval_mode": eval_mode or settings.EVAL_MODE,
        "reasoning_log": [],
    }


def entry_to_ref(entry: KnowledgeEntry) -> Dict[str, Any]:
    """Плоское представление записи базы знаний для ответа API."""

    return {
        "id": entry.id,
        "title": entry.title,
        "text": entry.text,
        "solution": entry.solution or None,
        "methods": entry.methods or None,
        "industry": entry.industry,
        "source": entry.source,
        "score": entry.score,
    }


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------
async def _retrieve_context(
    task_text: str,
    desired_result: str,
    mode_config: Dict[str, Any],
    forced_methods: Optional[Sequence[str]] = None,
) -> Tuple[List[KnowledgeEntry], List[KnowledgeEntry], List[str]]:
    terms: List[KnowledgeEntry] = []
    cases: List[KnowledgeEntry] = []
    query = f"{task_text} {desired_result}".strip()

    if mode_config["use_terms"]:
        terms = await knowledge_manager.search_terms(query, top_n=5)

    if mode_config["retrieval"] == "hybrid":
        cases = await hybrid_search(query, kind=KIND_CASE, top_n=5)

    methods: List[str] = []
    if mode_config["use_methods"]:
        methods = recommend_methods(
            task_text,
            desired_result,
            cases=cases,
            forced=forced_methods,
        )

    return terms, cases, methods


async def collect_retrieval_context(
    task_text: str,
    desired_result: str = "",
    mode: Optional[str] = None,
) -> Tuple[List[KnowledgeEntry], List[KnowledgeEntry], List[str]]:
    """Публичная обёртка для ансамбля: режим → конфигурация."""

    mode_config = _mode_config(mode or settings.EVAL_MODE)
    return await _retrieve_context(task_text, desired_result, mode_config)


# ---------------------------------------------------------------------------
# Движок
# ---------------------------------------------------------------------------
async def _resolve_engine(
    requested: Optional[str],
    strict_engine: bool,
) -> Tuple[str, str]:
    """Возвращает ``(engine_used, model_used)``.

    ``strict_engine=True`` запрещает тихий откат с Ollama на HF:
    клиент просил конкретный движок и должен получить его или ошибку.
    """

    requested_engine = (requested or settings.TRIZ_ENGINE or "auto").lower()
    hf_model = settings.HF_SOLVER_MODEL
    engine_used = await engine_manager.get_engine(requested_engine, hf_model)

    if strict_engine and requested_engine == "ollama" and engine_used != "ollama":
        raise EngineFallbackTriggeredError(
            "Strict engine='ollama' requested but HuggingFace fallback was selected",
            context={
                "requested_engine": requested_engine,
                "engine_used": engine_used,
            },
        )

    model_used = _normalize_model_name(
        hf_model if engine_used == "huggingface" else settings.LLM_MODEL
    )
    return engine_used, model_used


# ---------------------------------------------------------------------------
# Основной сценарий
# ---------------------------------------------------------------------------
async def perform_solution(
    task_text: str,
    desired_result: str = "",
    engine: Optional[str] = None,
    eval_mode: Optional[str] = None,
    domain: str = "general",
    project_name: str = "",
    strict_engine: bool = False,
    forced_methods: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Решает задачу и возвращает полный результат пайплайна."""

    mode = eval_mode or settings.EVAL_MODE
    mode_config = _mode_config(mode)

    engine_used, model_used = await _resolve_engine(engine, strict_engine)

    # Для /solve/multi кэш отключаем: ключ кэша не содержит метода, и
    # решение, полученное одним методом, не должно выдаваться как
    # решение другого.
    cache_allowed = domain == CACHEABLE_DOMAIN and not forced_methods
    if cache_allowed:
        cached = await cache_manager.get_cached(
            task_text,
            desired_result,
            engine=engine_used,
            eval_mode=mode,
            model=model_used,
        )
        if cached is not None:
            result = empty_result(
                engine=cached.engine_used,
                translator="cache",
                model=cached.model_used,
                eval_mode=mode,
            )
            # Старые записи кэша могли сохранить машинные id методов —
            # приводим их к человекочитаемому виду и на выдаче.
            result["solution"] = humanize_method_ids(cached.solution)
            result["recommended_methods"] = cached.recommended_methods
            result["critic_reasoning"] = "Cached solution"
            result["cached"] = True
            return result

    terms, cases, methods = await _retrieve_context(
        task_text,
        desired_result,
        mode_config,
        forced_methods=forced_methods,
    )

    prompt = build_solution_prompt(
        task_text,
        desired_result=desired_result,
        methods=methods,
        terms=terms,
        cases=cases,
        domain=domain,
    )

    try:
        raw_solution = await _generate(prompt, engine_used, model_used)
    except Exception as exc:  # noqa: BLE001 - логируем и пробрасываем
        logger.error("Solution generation error: %s", exc, exc_info=True)
        raise

    use_agents = mode_config["use_critic"] or mode_config["use_editor"]
    state: Dict[str, Any] = {}

    if use_agents:
        supervisor = Supervisor(max_iterations=3, engine=engine_used)
        state = {
            "project_name": project_name,
            "task_text": task_text,
            "desired_result": desired_result,
            "proposed_solution": raw_solution,
            "recommended_methods": methods,
            "problem_domain": domain,
            "use_critic": mode_config["use_critic"],
            "use_editor": mode_config["use_editor"],
        }
        state = await supervisor.process(state)

        final_solution = state.get("proposed_solution", raw_solution)
        validation_passed = state.get("validation_passed")
        critic_score = state.get("critic_score")
        iterations = state.get("supervisor_iterations", 0)
        reasoning_log = state.get("reasoning_log", [])

        if (
            settings.ACTIVE_LEARNING_ENABLED
            and critic_score is not None
            and (critic_score < CRITIC_PASS_THRESHOLD or not validation_passed)
        ):
            # Очередь HITL — вспомогательный механизм: сбой записи не
            # должен лишать пользователя уже полученного решения.
            try:
                await active_learning_manager.add_uncertain_example(
                    task_text=task_text,
                    desired_result=desired_result,
                    proposed_solution=final_solution,
                    project_name=project_name,
                    recommended_methods=methods,
                    critic_score=critic_score,
                    validation_passed=validation_passed,
                )
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "Failed to queue uncertain solution: %s",
                    exc,
                    exc_info=True,
                )
    else:
        validator = Validator(engine=engine_used)
        validated = await validator.process(
            {
                "task_text": task_text,
                "desired_result": desired_result,
                "proposed_solution": raw_solution,
                "recommended_methods": methods,
            }
        )
        final_solution = raw_solution
        validation_passed = validated.get("validation_passed")
        critic_score = None
        iterations = 0
        reasoning_log = []

    cleaned = clean_solution(final_solution)
    if cleaned and len(cleaned) > 1:
        solution_to_return = cleaned
    else:
        solution_to_return = final_solution

    if cache_allowed:
        await cache_manager.save_cache(
            task_text,
            solution_to_return,
            desired_result=desired_result,
            model_used=model_used,
            engine=engine_used,
            eval_mode=mode,
            recommended_methods=methods,
        )

    return {
        "solution": solution_to_return,
        "solution_raw": raw_solution,
        "solution_after_agents": final_solution if use_agents else None,
        "recommended_methods": methods,
        "terms_used": terms,
        "cases_used": cases,
        "validation_passed": validation_passed,
        "critic_score": critic_score,
        "critic_relevance": state.get("critic_relevance"),
        "critic_feasibility": state.get("critic_feasibility"),
        "critic_triz_grounding": state.get("critic_triz_grounding"),
        "critic_clarity": state.get("critic_clarity"),
        "critic_reasoning": state.get("critic_reasoning"),
        "critic_suggestions": state.get("critic_suggestions") or [],
        "critic_missing_methods": state.get("critic_missing_methods") or [],
        "editor_changed": state.get("editor_changed"),
        "iterations": iterations,
        "cached": False,
        "translator": engine_used,
        "engine_used": engine_used,
        "model_used": model_used,
        "eval_mode": mode,
        "reasoning_log": reasoning_log,
    }


async def safe_perform_solution(
    *args: Any,
    **kwargs: Any,
) -> Tuple[bool, Dict[str, Any]]:
    """``perform_solution`` без исключений: ``(ok, result)``."""

    try:
        result = await perform_solution(*args, **kwargs)
        return True, result
    except Exception as exc:  # noqa: BLE001 - ошибка одного элемента пачки
        task_preview = str(args[0])[:50] if args else ""
        logger.error(
            "Solution failed for '%s...': %s",
            task_preview,
            exc,
            exc_info=True,
        )
        placeholder = empty_result(translator="error")
        placeholder["critic_reasoning"] = f"Solution failed: {exc}"
        return False, placeholder

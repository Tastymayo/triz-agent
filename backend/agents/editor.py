# backend/agents/editor.py
"""
Editor — LLM-редактор ТРИЗ-решения.

Получает текущее решение, ошибки Validator и замечания Critic,
просит модель переписать решение. Не вызывается, если Critic упал
или исправлять нечего.

ВАЖНО (Этап 5): ``_call_llm`` временно переопределён заглушкой.
Реальный вызов появится на Этапе 8.
"""

import logging
from typing import Any, Dict, List, Optional

from backend.agents.base import Agent
from backend.core.constants import TRIZ_METHODS
from backend.utils.hf_llm import get_hf_llm
from backend.utils.llm_processing import clean_solution

logger = logging.getLogger(__name__)

_PROMPT_TEMPLATE = """Ты — редактор решений изобретательских задач по ТРИЗ.

Проект: {project_name}
Задача: {task_text}
Желаемый результат: {desired_result}
Рекомендованные методы: {methods}

Текущее решение:
{solution}

Проблемы, которые нужно исправить:
{issues}

Перепиши решение так, чтобы:
- оно отвечало на задачу и приближало желаемый результат;
- явно опиралось на рекомендованные методы ТРИЗ;
- было конкретным и проверяемым;
- не добавляло фактов, которых нет в условии.

Если решение уже хорошее, верни его без изменений: NO-CHANGE лучше,
чем сломанная правка. Верни только текст решения, без JSON и пояснений.
"""


class Editor(Agent):
    """LLM-редактор решения."""

    hf_model_setting = "HF_EDITOR_MODEL"
    ollama_model_setting = "EDITOR_MODEL"

    def __init__(self, model_name: Optional[str] = None, engine: Optional[str] = None):
        super().__init__(name="Editor", engine=engine)

        if self.engine == "huggingface":
            self.model_name = model_name or self._hf_model_name()
            self.hf_llm = get_hf_llm(self.model_name)
        else:
            self.model_name = (
                model_name or self._ollama_model_name() or self.settings.LLM_MODEL
            ).replace("ollama/", "")
            self.hf_llm = None

        self.temperature = 0.3

    async def process(self, state: Dict[str, Any]) -> Dict[str, Any]:
        logger.info("[%s] Starting...", self.name)

        if state.get("critic_failed"):
            logger.info("[%s] Critic failed, skipping edit.", self.name)
            state["editor_changed"] = False
            state["editor_failed"] = False
            state.setdefault("reasoning_log", []).append(
                {
                    "agent": self.name,
                    "step": "editing",
                    "changed": False,
                    "note": "Skipped: critic_failed",
                }
            )
            return state

        solution = state.get("proposed_solution", "") or ""
        errors = state.get("validator_errors", []) or []
        warnings = state.get("validator_warnings", []) or []
        suggestions = state.get("critic_suggestions", []) or []
        project_name = state.get("project_name", "") or ""
        task_text = state.get("task_text", "") or ""
        desired_result = state.get("desired_result", "") or ""
        recommended = state.get("recommended_methods", []) or []

        if not errors and not warnings and not suggestions:
            state["editor_changed"] = False
            state["editor_failed"] = False
            state.setdefault("reasoning_log", []).append(
                {
                    "agent": self.name,
                    "step": "editing",
                    "changed": False,
                    "note": "No issues to fix",
                }
            )
            return state

        prompt = self._build_prompt(
            project_name=project_name,
            task_text=task_text,
            desired_result=desired_result,
            solution=solution,
            recommended=recommended,
            errors=errors,
            warnings=warnings,
            suggestions=suggestions,
        )

        editor_failed = False
        try:
            raw_corrected = await self._call_llm(prompt)
            corrected = clean_solution(raw_corrected)
        except Exception as e:  # noqa: BLE001 - любой сбой = failed, откат
            logger.error("[%s] LLM call failed: %s", self.name, e, exc_info=True)
            corrected = solution
            editor_failed = True

        if not corrected or not corrected.strip():
            logger.warning("[%s] Empty correction, keeping original.", self.name)
            corrected = solution
            editor_failed = True

        changed = corrected != solution

        state["editor_failed"] = editor_failed
        state["editor_changed"] = changed
        state["editor_original"] = solution
        state["editor_corrected"] = corrected
        state["editor_iterations"] = state.get("editor_iterations", 0) + 1

        if changed:
            state["proposed_solution"] = corrected

        self._last_result = {
            "changed": changed,
            "failed": editor_failed,
            "original": solution,
            "corrected": corrected,
        }

        state.setdefault("reasoning_log", []).append(
            {
                "agent": self.name,
                "step": "editing",
                "original": solution,
                "corrected": corrected,
                "changed": changed,
                "failed": editor_failed,
            }
        )
        return state

    def _build_prompt(
        self,
        project_name: str,
        task_text: str,
        desired_result: str,
        solution: str,
        recommended: List[str],
        errors: List[str],
        warnings: List[str],
        suggestions: List[str],
    ) -> str:
        return _PROMPT_TEMPLATE.format(
            project_name=project_name or "(не указан)",
            task_text=task_text or "(не указана)",
            desired_result=desired_result or "(не указан)",
            methods=self._format_methods(recommended) or "(не выбраны)",
            solution=solution or "(пусто)",
            issues=self._format_issues(errors, warnings, suggestions),
        )

    @staticmethod
    def _format_methods(recommended: List[str]) -> str:
        parts = []
        for method in recommended:
            title = TRIZ_METHODS.get(method)
            parts.append(f"{method} ({title})" if title else method)
        return ", ".join(parts)

    @staticmethod
    def _format_issues(
        errors: List[str], warnings: List[str], suggestions: List[str]
    ) -> str:
        lines: List[str] = []
        for error in errors:
            lines.append(f"- [ошибка] {error}")
        for warning in warnings:
            lines.append(f"- [предупреждение] {warning}")
        for suggestion in suggestions:
            lines.append(f"- [замечание критика] {suggestion}")
        return "\n".join(lines) if lines else "- нет"

    # ------------------------------------------------------------------
    # ВРЕМЕННО (убрать на Этапе 8)
    # ------------------------------------------------------------------
    async def _call_llm(self, prompt: str) -> str:
        """Заглушка Этапа 5: реальный вызов LLM будет на Этапе 8."""
        return "Заглушка: решение не изменено"

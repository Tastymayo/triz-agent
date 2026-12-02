# backend/agents/validator.py
"""
Rule-based проверка предложенного ТРИЗ-решения.

LLM не вызывается: это дешёвый формальный фильтр перед Critic.
Семь проверок ловят пустое решение, шаблонные заглушки, meta-ответы
модели, неизвестные методы и явные повторы.
"""

import json
import logging
import re
from typing import Any, Dict, List

from backend.agents.base import BaseAgent
from backend.core.constants import TRIZ_METHODS

logger = logging.getLogger(__name__)

MIN_SOLUTION_CHARS = 40
_MIN_CONTENT_WORD_LEN = 4
_MAX_REPEAT_REPORTED = 5

_PLACEHOLDER_RE = re.compile(
    r"\{[^{}]*\}|\[[^\[\]]*\]|<[^<>]*>|\bTODO\b|\bFIXME\b|\bXXX\b|\?\?\?",
    re.IGNORECASE,
)

_META_RE = re.compile(
    r"(As an AI|I'm sorry|I am sorry|I cannot|I can't|"
    r"Как ИИ|Я не могу|Извините, но|К сожалению, я не)",
    re.IGNORECASE,
)

_WORD_RE = re.compile(r"\w+", re.UNICODE)


def _normalize(text: str) -> str:
    return " ".join((text or "").lower().split())


class Validator(BaseAgent):
    """Формальная проверка решения. LLM не использует."""

    def __init__(self, engine: str | None = None):
        # engine принимается для единообразной сборки в Supervisor,
        # но rule-based агенту он не нужен.
        super().__init__(name="Validator")

    async def process(self, state: Dict[str, Any]) -> Dict[str, Any]:
        logger.info("[%s] Starting...", self.name)

        task_text = state.get("task_text", "") or ""
        solution = state.get("proposed_solution", "") or ""
        recommended = state.get("recommended_methods", []) or []

        errors: List[str] = []
        warnings: List[str] = []

        errors.extend(self._check_empty(solution))
        errors.extend(self._check_length(solution))
        errors.extend(self._check_echo(task_text, solution))
        errors.extend(self._check_placeholders(solution))
        errors.extend(self._check_meta(solution))
        method_errors, method_warnings = self._check_methods(recommended, solution)
        errors.extend(method_errors)
        warnings.extend(method_warnings)
        warnings.extend(self._check_repetitions(solution))

        state["validator_errors"] = errors
        state["validator_warnings"] = warnings
        state["validation_passed"] = len(errors) == 0

        self._last_result = {
            "passed": state["validation_passed"],
            "errors": errors,
            "warnings": warnings,
        }

        state.setdefault("reasoning_log", []).append(
            {
                "agent": self.name,
                "step": "validation",
                "errors": errors,
                "warnings": warnings,
                "passed": state["validation_passed"],
            }
        )
        return state

    # ------------------------------------------------------------------
    # Проверки
    # ------------------------------------------------------------------
    @staticmethod
    def _check_empty(solution: str) -> List[str]:
        if not solution.strip():
            return ["Solution is empty"]
        return []

    @staticmethod
    def _check_length(solution: str) -> List[str]:
        stripped = solution.strip()
        if stripped and len(stripped) < MIN_SOLUTION_CHARS:
            return [
                f"Solution is too short ({len(stripped)} < "
                f"{MIN_SOLUTION_CHARS} characters)"
            ]
        return []

    @staticmethod
    def _check_echo(task_text: str, solution: str) -> List[str]:
        if not task_text.strip() or not solution.strip():
            return []
        if _normalize(task_text) == _normalize(solution):
            return ["Solution just repeats the task text"]
        return []

    @staticmethod
    def _check_placeholders(solution: str) -> List[str]:
        errors: List[str] = []

        if _PLACEHOLDER_RE.search(solution):
            errors.append("Solution contains placeholders or template markers")

        stripped = solution.strip()
        if stripped.startswith("{"):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                pass
            else:
                if isinstance(parsed, dict):
                    errors.append("Solution is a raw JSON object, not text")

        return errors

    @staticmethod
    def _check_meta(solution: str) -> List[str]:
        if _META_RE.search(solution):
            return ["Solution contains an AI refusal or meta phrase"]
        return []

    @staticmethod
    def _check_methods(
        recommended: List[str], solution: str
    ) -> tuple[List[str], List[str]]:
        errors: List[str] = []
        warnings: List[str] = []

        known = set(TRIZ_METHODS)

        for method in recommended:
            if method not in known:
                errors.append(f"Unknown TRIZ method: {method}")

        if not recommended:
            warnings.append("No TRIZ methods recommended for the solution")
            return errors, warnings

        lowered = solution.lower()
        mentioned = any(
            method.lower() in lowered
            or TRIZ_METHODS.get(method, "").lower() in lowered
            for method in recommended
            if method in known
        )
        if not mentioned:
            warnings.append(
                "Solution does not mention any of the recommended TRIZ methods"
            )

        return errors, warnings

    @staticmethod
    def _check_repetitions(solution: str) -> List[str]:
        words = [w.lower() for w in _WORD_RE.findall(solution)]
        repeated: List[str] = []
        for i in range(1, len(words)):
            if (
                words[i] == words[i - 1]
                and len(words[i]) >= _MIN_CONTENT_WORD_LEN
            ):
                repeated.append(words[i])
                if len(repeated) >= _MAX_REPEAT_REPORTED:
                    break
        if repeated:
            return [f"Repeated words: {', '.join(repeated)}"]
        return []

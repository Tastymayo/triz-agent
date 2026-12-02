# backend/agents/critic.py
"""
Critic — LLM-as-a-Judge для ТРИЗ-решений.

Оценивает предложенное решение по четырём критериям (релевантность,
осуществимость, опора на ТРИЗ, ясность) и общую оценку 0..10.
Ответ модели парсится сканером JSON с балансировкой скобок: reasoning
может содержать фигурные скобки и кавычки, regex здесь ненадёжен.

ВАЖНО (Этап 5): ``_call_llm`` временно переопределён заглушкой.
Реальный вызов появится на Этапе 8.
"""

import json
import logging
import re
from typing import Any, Dict, List, Optional

import httpx

from backend.agents.base import Agent
from backend.core.constants import CRITIC_PASS_THRESHOLD, TRIZ_METHODS
from backend.utils.hf_llm import get_hf_llm

logger = logging.getLogger(__name__)

_EXPECTED_KEYS = frozenset(
    {"relevance", "feasibility", "triz_grounding", "clarity", "overall_score"}
)

_BULLET_PREFIX_RE = r"^\s*(?:[-\*•]|\d+[\.\)])(?:\s+|$)"

_COMMON_RULES = """
Правила выставления оценок:
1. Если решение не отвечает на задачу — relevance <= 3.
2. Если решение физически или экономически невыполнимо — feasibility <= 4.
3. Если решение не использует заявленные методы ТРИЗ — triz_grounding <= 4.
4. Если решение противоречит желаемому результату — overall_score <= 5.
5. Максимум 8, если есть хотя бы одно существенное замечание.
6. Не ставь 10 без идеального, проверяемого решения.
7. Если решение пустое или является отказом модели — все оценки 0.
"""

_DOMAIN_RULES: Dict[str, str] = {
    "technical": (
        "Домен: техника. Проверяй, учтены ли ограничения по массе, "
        "прочности, энергии и ресурсам."
    ),
    "it": (
        "Домен: IT/ПО. Проверяй, учтены ли нагрузка, надёжность, "
        "безопасность и стоимость эксплуатации."
    ),
    "household": (
        "Домен: бытовые задачи. Проверяй доступность материалов, "
        "безопасность и простоту внедрения."
    ),
    "general": "Домен не указан: оценивай решение по общим критериям.",
}

_UNIVERSAL_FEWSHOT = """
Пример 1.
Задача: «Снизить нагрев корпуса прибора без вентилятора».
Решение: «Применить тепловую трубку и увеличить площадь радиатора; "
использован ресурсный анализ и ИКР».
Оценка: {"relevance": 9, "feasibility": 8, "triz_grounding": 8,
"clarity": 9, "overall_score": 8.5, "reasoning": "Решение отвечает задаче
и опирается на ТРИЗ, но нет расчёта теплового сопротивления.",
"suggestions": ["Добавить оценку теплового сопротивления"],
"missing_methods": []}

Пример 2.
Задача: «Ускорить поиск дефектов на конвейере».
Решение: «Нужно лучше работать».
Оценка: {"relevance": 1, "feasibility": 1, "triz_grounding": 0,
"clarity": 2, "overall_score": 1, "reasoning": "Ответ не содержит
конкретного решения и методов ТРИЗ.", "suggestions": ["Сформулировать
измеримое решение"], "missing_methods": ["functional_analysis"]}
"""

_PROMPT_TEMPLATE = """Ты — критик решений изобретательских задач по ТРИЗ.

Проект: {project_name}
Задача: {task_text}
Желаемый результат: {desired_result}
Рекомендованные методы ТРИЗ: {methods}

Предложенное решение:
{solution}

{rules}

{few_shot}

Верни СТРОГО один JSON-объект без пояснений вокруг:
{{
  "relevance": <0..10>,
  "feasibility": <0..10>,
  "triz_grounding": <0..10>,
  "clarity": <0..10>,
  "overall_score": <0..10>,
  "reasoning": "<краткое обоснование>",
  "suggestions": ["<что улучшить>"],
  "missing_methods": ["<какой метод ТРИЗ стоило применить>"]
}}
"""


class Critic(Agent):
    """LLM-судья качества ТРИЗ-решения."""

    hf_model_setting = "HF_CRITIC_MODEL"
    ollama_model_setting = "CRITIC_MODEL"

    def __init__(self, model_name: Optional[str] = None, engine: Optional[str] = None):
        super().__init__(name="Critic", engine=engine)

        if self.engine == "huggingface":
            self.model_name = model_name or self._hf_model_name()
            self.hf_llm = get_hf_llm(self.model_name)
        else:
            self.model_name = (
                model_name or self._ollama_model_name() or self.settings.LLM_MODEL
            ).replace("ollama/", "")
            self.hf_llm = None

        self.temperature = 0.0

    async def process(self, state: Dict[str, Any]) -> Dict[str, Any]:
        logger.info("[%s] Starting...", self.name)

        project_name = state.get("project_name", "") or ""
        task_text = state.get("task_text", "") or ""
        desired_result = state.get("desired_result", "") or ""
        solution = state.get("proposed_solution", "") or ""
        recommended = state.get("recommended_methods", []) or []
        domain = state.get("problem_domain", "general") or "general"

        prompt = self._build_prompt(
            project_name=project_name,
            task_text=task_text,
            desired_result=desired_result,
            solution=solution,
            recommended=recommended,
            domain=domain,
        )

        failed = False
        try:
            response = await self._call_llm(prompt)
            evaluation = self._parse_json_response(response)
        except httpx.TimeoutException:
            logger.error("[%s] LLM timeout", self.name)
            evaluation = self._get_fallback_evaluation("Timeout error")
            failed = True
        except httpx.HTTPStatusError as e:
            logger.error("[%s] LLM HTTP error: %s", self.name, e.response.status_code)
            evaluation = self._get_fallback_evaluation(
                f"HTTP error: {e.response.status_code}"
            )
            failed = True
        except Exception as e:  # noqa: BLE001 - любой сбой = failed
            logger.error("[%s] Unexpected error: %s", self.name, e, exc_info=True)
            evaluation = self._get_fallback_evaluation("Unexpected error")
            failed = True

        if evaluation.get("failed"):
            failed = True

        suggestions = evaluation.get("suggestions") or []
        missing_methods = evaluation.get("missing_methods") or []
        overall_score = evaluation.get("overall_score")

        state["critic_relevance"] = evaluation.get("relevance")
        state["critic_feasibility"] = evaluation.get("feasibility")
        state["critic_triz_grounding"] = evaluation.get("triz_grounding")
        state["critic_clarity"] = evaluation.get("clarity")
        state["critic_score"] = overall_score
        state["critic_reasoning"] = evaluation.get("reasoning")
        state["critic_suggestions"] = suggestions
        state["critic_missing_methods"] = missing_methods
        state["critic_failed"] = failed
        state["critic_passed"] = (
            overall_score is not None
            and overall_score >= CRITIC_PASS_THRESHOLD
            and not failed
        )

        self._last_result = {
            "relevance": evaluation.get("relevance"),
            "feasibility": evaluation.get("feasibility"),
            "triz_grounding": evaluation.get("triz_grounding"),
            "clarity": evaluation.get("clarity"),
            "overall_score": overall_score,
            "reasoning": evaluation.get("reasoning"),
            "suggestions": suggestions,
            "missing_methods": missing_methods,
            "failed": failed,
        }

        state.setdefault("reasoning_log", []).append(
            self._last_result | {"agent": self.name, "step": "critique"}
        )
        return state

    def _get_fallback_evaluation(self, reason: str) -> Dict[str, Any]:
        return {
            "relevance": None,
            "feasibility": None,
            "triz_grounding": None,
            "clarity": None,
            "overall_score": None,
            "reasoning": f"Evaluation failed: {reason}",
            "suggestions": [],
            "missing_methods": [],
            "failed": True,
        }

    # ------------------------------------------------------------------
    # Prompt
    # ------------------------------------------------------------------
    def _build_prompt(
        self,
        project_name: str,
        task_text: str,
        desired_result: str,
        solution: str,
        recommended: List[str],
        domain: str,
    ) -> str:
        logger.debug("[%s] Active tiers: %s", self.name, self._describe_active_tiers(domain))
        return _PROMPT_TEMPLATE.format(
            project_name=project_name or "(не указан)",
            task_text=task_text or "(не указана)",
            desired_result=desired_result or "(не указан)",
            methods=self._format_methods(recommended) or "(не выбраны)",
            solution=solution or "(пусто)",
            rules=self._build_scoring_rules(domain),
            few_shot=self._build_few_shot(domain),
        )

    def _build_scoring_rules(self, domain: str) -> str:
        extra = _DOMAIN_RULES.get(domain, _DOMAIN_RULES["general"])
        return f"{_COMMON_RULES}\n{extra}"

    def _build_few_shot(self, domain: str) -> str:
        # Домен-специфичных примеров пока нет: универсальных достаточно.
        return _UNIVERSAL_FEWSHOT

    @staticmethod
    def _describe_active_tiers(domain: str) -> str:
        tiers = ["common"]
        if domain and domain != "general":
            tiers.append(f"domain={domain}")
        return ", ".join(tiers)

    @staticmethod
    def _format_methods(recommended: List[str]) -> str:
        parts = []
        for method in recommended:
            title = TRIZ_METHODS.get(method)
            parts.append(f"{method} ({title})" if title else method)
        return ", ".join(parts)

    # ------------------------------------------------------------------
    # Парсинг ответа
    # ------------------------------------------------------------------
    @staticmethod
    def _extract_json_spans(text: str) -> List[str]:
        """Извлекает все сбалансированные ``{...}`` с учётом строк."""
        spans: List[str] = []
        i = 0
        n = len(text)
        while i < n:
            if text[i] != "{":
                i += 1
                continue
            depth = 0
            in_string = False
            escaped = False
            j = i
            while j < n:
                ch = text[j]
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = not in_string
                elif not in_string:
                    if ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            spans.append(text[i : j + 1])
                            break
                j += 1
            i = j + 1
        return spans

    def _parse_json_response(self, response: str) -> Dict[str, Any]:
        candidates = self._extract_json_spans(response)
        if not candidates:
            logger.error("No JSON object found in response")
            return self._fallback_extract(response)

        parsed_candidates: List[Dict[str, Any]] = []
        for candidate in candidates:
            try:
                parsed = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if not isinstance(parsed, dict):
                continue
            parsed.pop("failed", None)
            parsed_candidates.append(parsed)

        if not parsed_candidates:
            logger.error("All JSON candidates failed to parse")
            return self._fallback_extract(response)

        for parsed in parsed_candidates:
            if _EXPECTED_KEYS.issubset(parsed.keys()):
                return parsed

        logger.warning("No candidate had all expected keys; using first parsed object")
        return parsed_candidates[0]

    def _fallback_extract(self, response: str) -> Dict[str, Any]:
        """Последний шанс: вытащить числа из текстового ответа."""
        mapping = {
            "relevance": r"RELEVANCE\s*:\s*([\d.]+)",
            "feasibility": r"FEASIBILITY\s*:\s*([\d.]+)",
            "triz_grounding": r"TRIZ_GROUNDING\s*:\s*([\d.]+)",
            "clarity": r"CLARITY\s*:\s*([\d.]+)",
            "overall_score": r"(?:OVERALL_)?SCORE\s*:\s*([\d.]+)",
        }
        result: Dict[str, Any] = {}
        for key, pattern in mapping.items():
            match = re.search(pattern, response, re.IGNORECASE)
            result[key] = float(match.group(1)) if match else None

        if all(value is None for value in result.values()):
            return self._get_fallback_evaluation("No JSON and no SCORE fields")

        reasoning_match = re.search(
            r"REASONING\s*:\s*(.+)", response, re.IGNORECASE
        )
        result["reasoning"] = (
            reasoning_match.group(1).strip()
            if reasoning_match
            else "Parsed from non-JSON response"
        )
        result["suggestions"] = self._extract_list_block(response, "SUGGESTIONS")
        result["missing_methods"] = self._extract_list_block(
            response, "MISSING_METHODS"
        )
        result["failed"] = True
        return result

    @staticmethod
    def _extract_list_block(text: str, header: str) -> List[str]:
        lines = text.splitlines()
        collecting = False
        items: List[str] = []
        for line in lines:
            stripped = line.strip()
            if stripped.upper().startswith(header.upper()):
                collecting = True
                continue
            if collecting:
                if not stripped:
                    break
                if re.match(_BULLET_PREFIX_RE, line):
                    items.append(re.sub(_BULLET_PREFIX_RE, "", line).strip())
                elif items:
                    break
        return items

    # ------------------------------------------------------------------
    # ВРЕМЕННО (убрать на Этапе 8)
    # ------------------------------------------------------------------
    async def _call_llm(self, prompt: str) -> str:
        """Заглушка Этапа 5: возвращает валидный JSON без обращения к LLM."""
        return (
            '{"relevance": 5.0, "feasibility": 5.0, "triz_grounding": 5.0, '
            '"clarity": 5.0, "overall_score": 5.0, '
            '"reasoning": "Stub LLM: real call in stage 8.", '
            '"suggestions": [], "missing_methods": []}'
        )

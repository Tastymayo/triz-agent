# backend/core/models.py
"""Модели предметной области, не привязанные к БД.

``KnowledgeEntry`` — единица базы знаний ТРИЗ для поиска. В эталонной
методичке эту роль играла пара перевода (TMEntry); в ТРИЗ-домене
запись может быть термином глоссария или разобранным кейсом, поэтому
вместо языковой пары хранится ``kind`` (``term`` / ``case``).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field, field_validator

from backend.core.constants import TRIZ_METHODS

KIND_TERM = "term"
KIND_CASE = "case"
KNOWN_KINDS = (KIND_TERM, KIND_CASE)

# Ключ дедупликации RRF: id, если он есть, иначе содержимое.
EntryKey = Tuple[object, ...]


@dataclass(slots=True)
class KnowledgeEntry:
    """Термин глоссария или кейс решения."""

    id: Optional[str]
    kind: str
    title: str
    text: str
    solution: str = ""
    methods: str = ""
    industry: str = "general"
    source: Optional[str] = None
    score: Optional[float] = None

    def __post_init__(self) -> None:
        if self.kind not in KNOWN_KINDS:
            raise ValueError(
                f"unknown knowledge kind {self.kind!r}; "
                f"expected one of {KNOWN_KINDS}"
            )
        self.title = (self.title or "").strip()
        self.text = (self.text or "").strip()
        if not self.title:
            raise ValueError("knowledge entry title must not be empty")
        if not self.text:
            raise ValueError("knowledge entry text must not be empty")

    @property
    def searchable_text(self) -> str:
        """Текст, который индексируют BM25 и эмбеддинги.

        Для кейса решение намеренно не входит в поисковый текст: мы ищем
        кейс по условию задачи, а не по готовому ответу. Для термина
        ``text`` — это определение.
        """

        return f"{self.title}. {self.text}"

    @property
    def key(self) -> EntryKey:
        """Ключ дедупликации для RRF.

        Строится по содержимому, а не по id: Qdrant может вернуть точку
        без id (старая запись), и тогда она всё равно должна слиться с
        BM25-результатом. ``industry`` разделяет одноимённые термины из
        разных категорий.
        """

        return (self.kind, self.title, self.text, self.industry)

    def with_score(self, score: float) -> "KnowledgeEntry":
        return replace(self, score=float(score))

    def to_payload(self) -> dict:
        """Payload точки Qdrant."""

        payload: dict = {
            "kind": self.kind,
            "title": self.title,
            "text": self.text,
            "solution": self.solution,
            "methods": self.methods,
            "industry": self.industry,
        }
        if self.id is not None:
            payload["id"] = self.id
        if self.source:
            payload["source"] = self.source
        return payload

    @classmethod
    def from_payload(
        cls,
        payload: dict,
        score: Optional[float] = None,
    ) -> "KnowledgeEntry":
        return cls(
            id=payload.get("id"),
            kind=payload.get("kind") or KIND_CASE,
            title=payload.get("title") or "",
            text=payload.get("text") or "",
            solution=payload.get("solution") or "",
            methods=payload.get("methods") or "",
            industry=payload.get("industry") or "general",
            source=payload.get("source"),
            score=score,
        )


KnowledgeEntryLike = Union[KnowledgeEntry, dict]


# ---------------------------------------------------------------------------
# API-модели этапа 9: /solve, /solve/multi, /solve/batch, /solve/ensemble
# ---------------------------------------------------------------------------
# Роль «языковой пары» из методички играет пара
# ``task_text`` (условие задачи) + ``desired_result`` (желаемый результат):
# именно она образует ключ кэша и контекст для LLM.

EngineName = Literal["auto", "ollama", "huggingface"]


class KnowledgeRef(BaseModel):
    """Ссылка на использованный термин или кейс базы знаний."""

    id: Optional[str] = None
    title: str
    text: str
    solution: Optional[str] = None
    methods: Optional[str] = None
    industry: str = "general"
    source: Optional[str] = None
    score: Optional[float] = None


class SolveDetails(BaseModel):
    """Общая часть ответа: что нашлось, как оценено, что делали агенты."""

    recommended_methods: List[str] = Field(default_factory=list)
    terms_used: List[KnowledgeRef] = Field(default_factory=list)
    cases_used: List[KnowledgeRef] = Field(default_factory=list)
    validation_passed: Optional[bool] = None
    critic_score: Optional[float] = None
    critic_relevance: Optional[float] = None
    critic_feasibility: Optional[float] = None
    critic_triz_grounding: Optional[float] = None
    critic_clarity: Optional[float] = None
    critic_reasoning: Optional[str] = None
    critic_suggestions: List[str] = Field(default_factory=list)
    critic_missing_methods: List[str] = Field(default_factory=list)
    editor_changed: Optional[bool] = None
    iterations: int = 0
    reasoning_log: Optional[List[Dict[str, Any]]] = None


class SolveRequest(BaseModel):
    task_text: str = Field(min_length=3, max_length=8000)
    desired_result: str = Field(default="", max_length=2000)
    domain: str = "general"
    project_name: str = ""
    # None — взять политику из настроек (TRIZ_ENGINE).
    engine: Optional[EngineName] = None
    # None — взять режим из настроек (EVAL_MODE).
    eval_mode: Optional[str] = None
    # Запрет тихого отката Ollama → HuggingFace для этого запроса.
    strict_engine: bool = False


class SolveResponse(SolveDetails):
    task_text: str
    desired_result: str = ""
    solution: str
    model_used: str
    engine_used: Optional[str] = None
    eval_mode: str = "full"
    cached: bool = False


class SolveMultiRequest(BaseModel):
    task_text: str = Field(min_length=3, max_length=8000)
    desired_result: str = Field(default="", max_length=2000)
    # Обязательный список: запрос «реши всеми методами» без методов
    # бессмыслен, поэтому дефолта нет.
    methods: List[str] = Field(min_length=1, max_length=15)
    domain: str = "general"
    project_name: str = ""
    engine: Optional[EngineName] = None
    strict_engine: bool = False

    @field_validator("methods")
    @classmethod
    def validate_methods(cls, value: List[str]) -> List[str]:
        for method in value:
            if method not in TRIZ_METHODS:
                raise ValueError(
                    f"Unknown TRIZ method: {method}. "
                    f"Supported: {sorted(TRIZ_METHODS)}"
                )
        return value


class SolveMultiResponse(BaseModel):
    task_text: str
    desired_result: str = ""
    solutions: Dict[str, str]
    details: Dict[str, SolveDetails]


class SolveBatchRequest(BaseModel):
    tasks: List[str] = Field(min_length=1, max_length=50)
    desired_result: str = Field(default="", max_length=2000)
    domain: str = "general"
    project_name: str = ""
    engine: Optional[EngineName] = None
    strict_engine: bool = False

    @field_validator("tasks")
    @classmethod
    def validate_tasks(cls, value: List[str]) -> List[str]:
        cleaned = [item.strip() for item in value]
        if any(len(item) < 3 for item in cleaned):
            raise ValueError("Each task must contain at least 3 characters")
        return cleaned


class SolveBatchResponse(BaseModel):
    solutions: List[str]
    details: List[SolveDetails]


class EnsembleRequest(BaseModel):
    task_text: str = Field(min_length=3, max_length=8000)
    desired_result: str = Field(default="", max_length=2000)
    domain: str = "general"
    project_name: str = ""
    # None — взять список из ENSEMBLE_MODELS.
    models: Optional[List[str]] = None

    @field_validator("models")
    @classmethod
    def validate_models(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        if value is None:
            return value
        cleaned = [name.strip() for name in value if name and name.strip()]
        if not cleaned:
            raise ValueError("models must contain at least one model name")
        return cleaned


class EnsembleVariant(BaseModel):
    """Успешный вариант от одной модели."""

    model: str
    solution: str
    critic_score: Optional[float] = None
    critic_relevance: Optional[float] = None
    critic_feasibility: Optional[float] = None
    critic_triz_grounding: Optional[float] = None
    critic_clarity: Optional[float] = None
    critic_reasoning: Optional[str] = None


class EnsembleResponse(BaseModel):
    task_text: str
    desired_result: str = ""
    best_solution: str
    best_model: str
    best_critic_score: float
    variants: List[EnsembleVariant]

# backend/core/models.py
"""Модели предметной области, не привязанные к БД.

``KnowledgeEntry`` — единица базы знаний ТРИЗ для поиска. В эталонной
методичке эту роль играла пара перевода (TMEntry); в ТРИЗ-домене
запись может быть термином глоссария или разобранным кейсом, поэтому
вместо языковой пары хранится ``kind`` (``term`` / ``case``).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional, Tuple, Union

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

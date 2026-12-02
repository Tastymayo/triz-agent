# backend/retrieval/bm25_index.py
"""In-memory BM25-индекс по базе знаний ТРИЗ.

BM25 — лексический поиск: он хорошо находит точные термины, названия
приёмов и редкие слова, но не перефразировки. В гибридном поиске он
дополняет векторный индекс.
"""

from __future__ import annotations

import logging
import re
from typing import List, Sequence

import numpy as np
from rank_bm25 import BM25Okapi

from backend.core.models import KnowledgeEntry

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def tokenize(text: str) -> List[str]:
    """Unicode-токенизация: буквы и цифры, без пунктуации.

    ``str.split()`` оставлял бы запятые и кавычки приклеенными к словам
    («противоречие,»), из-за чего BM25 не находил бы термин. Регулярное
    выражение работает одинаково для русского, английского и немецкого.
    """

    return _TOKEN_RE.findall((text or "").casefold())


class BM25Index:
    """BM25-индекс над записями одного вида (термины или кейсы)."""

    def __init__(self) -> None:
        self.bm25: BM25Okapi | None = None
        self._entries: List[KnowledgeEntry] = []
        self._corpus_tokens: List[set[str]] = []
        self._initialized = False

    def initialize(self, entries: Sequence[KnowledgeEntry]) -> None:
        entries = list(entries)
        if not entries:
            self._initialized = False
            self._entries = []
            self._corpus_tokens = []
            self.bm25 = None
            logger.debug("BM25 index cleared (no entries)")
            return

        self._entries = entries
        corpus = [tokenize(entry.searchable_text) for entry in entries]
        self._corpus_tokens = [set(tokens) for tokens in corpus]
        self.bm25 = BM25Okapi(corpus)
        self._initialized = True
        logger.info("BM25 index initialized with %d entries", len(entries))

    @property
    def size(self) -> int:
        return len(self._entries)

    def search(self, query: str, top_n: int = 10) -> List[KnowledgeEntry]:
        if not self._initialized or not self._entries or self.bm25 is None:
            return []
        if top_n <= 0:
            return []

        query = (query or "").strip()
        if not query:
            return []

        try:
            query_tokens = tokenize(query)
            scores = np.asarray(
                self.bm25.get_scores(query_tokens),
                dtype=float,
            )
            # На очень маленьком корпусе (1–2 документа) IDF BM25Okapi
            # может обнулиться. Тогда используем долю совпавших токенов,
            # чтобы точное лексическое совпадение всё равно находилось.
            if not np.any(scores > 0):
                scores = self._overlap_scores(query_tokens)

            top_indices = np.argsort(scores)[::-1][:top_n]

            results: List[KnowledgeEntry] = []
            for idx in top_indices:
                score = float(scores[idx])
                if score > 0:
                    results.append(self._entries[int(idx)].with_score(score))
            logger.debug(
                "BM25 search returned %d results for %r",
                len(results),
                query[:50],
            )
            return results
        except Exception as exc:  # noqa: BLE001 - поиск не должен ронять API
            logger.error("BM25 search error: %s", exc)
            return []

    def _overlap_scores(self, query_tokens: List[str]) -> np.ndarray:
        """Fallback для крошечных корпусов: доля совпавших токенов."""

        query = set(query_tokens)
        if not query:
            return np.zeros(len(self._entries), dtype=float)
        return np.asarray(
            [len(query & document) / len(query) for document in self._corpus_tokens],
            dtype=float,
        )

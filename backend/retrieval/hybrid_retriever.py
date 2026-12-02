# backend/retrieval/hybrid_retriever.py
"""Гибридный поиск: BM25 + Qdrant + Reciprocal Rank Fusion.

BM25 и векторный поиск возвращают разные списки. RRF объединяет их по
позициям в рейтинге: запись, найденная обоими источниками, поднимается
наверх. Если Qdrant недоступен, поиск деградирует до BM25.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Dict, List

from backend.core.models import KIND_CASE, KnowledgeEntry, EntryKey
from backend.data.knowledge_manager import knowledge_manager
from backend.retrieval.vector_index import get_vector_index

logger = logging.getLogger(__name__)


def reciprocal_rank_fusion(
    bm25_results: List[KnowledgeEntry],
    vector_results: List[KnowledgeEntry],
    k: int = 60,
) -> List[KnowledgeEntry]:
    """Суммирует ``1/(k + rank + 1)`` и дедуплицирует записи.

    Полные данные (решение, методы) берутся из первого источника, где
    встретилась запись: BM25 приходит первым и содержит все поля из БД.
    """

    scores: Dict[EntryKey, float] = {}
    entries: Dict[EntryKey, KnowledgeEntry] = {}

    for source in (bm25_results, vector_results):
        for rank, entry in enumerate(source):
            key = entry.key
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank + 1)
            entries.setdefault(key, entry)

    ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    return [entries[key].with_score(score) for key, score in ordered]


async def hybrid_search(
    query: str,
    kind: str | None = KIND_CASE,
    top_n: int = 5,
) -> List[KnowledgeEntry]:
    """Ищет BM25 и вектора параллельно и объединяет результаты."""

    bm25_results = await knowledge_manager.search(
        query,
        kind=kind,
        top_n=top_n * 2,
    )

    try:
        vector_results = await asyncio.to_thread(
            get_vector_index().search,
            query,
            kind,
            top_n * 2,
        )
    except Exception as exc:  # noqa: BLE001 - деградируем до BM25
        logger.warning("Vector search failed, using BM25 only: %s", exc)
        vector_results = []

    fused = reciprocal_rank_fusion(bm25_results, vector_results)
    return fused[:top_n]

# backend/retrieval/vector_index.py
"""Векторный индекс Qdrant для базы знаний ТРИЗ.

Point id детерминирован (``uuid5``), поэтому повторная индексация
перезаписывает ту же точку, а не создаёт дубликат. Если Qdrant
недоступен, методы логируют warning и возвращают пустой результат —
гибридный поиск деградирует до BM25.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import List, Optional

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PointStruct,
    VectorParams,
)

from backend.core.config import get_settings
from backend.core.models import KnowledgeEntry
from backend.data.embeddings import embedding_model

logger = logging.getLogger(__name__)

_DELETE_RETRIES = 3
_DELETE_RETRY_DELAY = 1
_CONNECTION_COOLDOWN = 60.0

# uuid.NAMESPACE_DNS: фиксированный namespace на весь проект.
_POINT_NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


def _point_id(entry: KnowledgeEntry) -> str:
    """Детерминированный UUID точки Qdrant."""

    if entry.id:
        key = f"{entry.kind}|{entry.id}"
    else:
        key = f"{entry.kind}|{entry.title}|{entry.text}"
    return str(uuid.uuid5(_POINT_NAMESPACE, key))


class VectorIndex:
    """Обёртка над ``QdrantClient`` для семантического поиска."""

    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        collection_name: Optional[str] = None,
        client: Optional[QdrantClient] = None,
    ) -> None:
        settings = get_settings()
        self.host = host or settings.QDRANT_HOST
        self.port = port or settings.QDRANT_PORT
        self.collection_name = collection_name or settings.QDRANT_COLLECTION_NAME
        self.api_key = settings.QDRANT_API_KEY
        self.client = client
        self._unavailable_until = 0.0

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------
    def _ensure_connection_and_collection(
        self,
        retries: int = 5,
        delay: int = 2,
    ) -> None:
        if self.client is not None:
            return

        now = time.monotonic()
        if now < self._unavailable_until:
            return

        url = f"http://{self.host}:{self.port}"
        logger.info("Connecting to Qdrant at %s", url)

        client_kwargs = {
            "url": url,
            "timeout": 10.0,
            "check_compatibility": False,
        }
        if self.api_key:
            client_kwargs["api_key"] = self.api_key

        for attempt in range(1, retries + 1):
            try:
                client = QdrantClient(**client_kwargs)
                client.get_collections()
                self.client = client
                logger.info("Connected to Qdrant at %s", url)
                self._ensure_collection()
                logger.info("Qdrant collection '%s' ready", self.collection_name)
                return
            except Exception as exc:  # noqa: BLE001 - Qdrant optional
                logger.warning(
                    "Qdrant connection failed (attempt %d/%d): %s",
                    attempt,
                    retries,
                    exc,
                )
                self.client = None
                if attempt < retries:
                    time.sleep(delay)

        self._unavailable_until = time.monotonic() + _CONNECTION_COOLDOWN
        logger.error("Could not connect to Qdrant after %d attempts", retries)

    def _ensure_collection(self) -> None:
        assert self.client is not None
        try:
            self.client.get_collection(self.collection_name)
            logger.debug("Collection '%s' already exists", self.collection_name)
        except Exception:  # noqa: BLE001 - отсутствие коллекции — норма
            logger.info("Creating Qdrant collection '%s'", self.collection_name)
            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(
                    size=embedding_model.dimension,
                    distance=Distance.COSINE,
                ),
            )
            logger.info("Collection '%s' created", self.collection_name)

    def recreate_collection(self) -> None:
        self._ensure_connection_and_collection()
        if self.client is None:
            logger.warning("Qdrant unavailable; skipping collection recreation")
            return

        try:
            self.client.delete_collection(self.collection_name)
            logger.info("Deleted Qdrant collection '%s'", self.collection_name)
        except Exception as exc:  # noqa: BLE001 - коллекции могло не быть
            logger.warning("Delete collection failed: %s", exc)

        self._ensure_collection()

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------
    def add_entries(self, entries: List[KnowledgeEntry]) -> int:
        if not entries:
            return 0

        self._ensure_connection_and_collection()
        if self.client is None:
            logger.warning("Qdrant unavailable; skipping vector addition")
            return 0

        try:
            texts = [entry.searchable_text for entry in entries]
            vectors = embedding_model.encode(texts, normalize=True)

            points = [
                PointStruct(
                    id=_point_id(entry),
                    vector=vector,
                    payload=entry.to_payload(),
                )
                for entry, vector in zip(entries, vectors)
            ]
            self.client.upsert(
                collection_name=self.collection_name,
                points=points,
            )
            logger.info("Added %d vectors to '%s'", len(points), self.collection_name)
            return len(points)
        except Exception as exc:  # noqa: BLE001 - деградируем до BM25
            logger.error("Failed to add vectors to Qdrant: %s", exc)
            return 0

    def delete_by_filter(
        self,
        entry_id: str,
        kind: Optional[str] = None,
    ) -> None:
        self._ensure_connection_and_collection()
        if self.client is None:
            logger.warning("Qdrant unavailable; skipping vector deletion")
            return

        conditions = [FieldCondition(key="id", match=MatchValue(value=entry_id))]
        if kind:
            conditions.append(FieldCondition(key="kind", match=MatchValue(value=kind)))
        points_filter = Filter(must=conditions)

        for attempt in range(1, _DELETE_RETRIES + 1):
            try:
                self.client.delete(
                    collection_name=self.collection_name,
                    points_selector=points_filter,
                )
                logger.info("Deleted vector for entry %s", entry_id)
                return
            except Exception as exc:  # noqa: BLE001 - повторяем
                logger.warning(
                    "Qdrant delete failed (attempt %d/%d): %s",
                    attempt,
                    _DELETE_RETRIES,
                    exc,
                )
                if attempt < _DELETE_RETRIES:
                    time.sleep(_DELETE_RETRY_DELAY)

        logger.error(
            "Failed to delete vector from Qdrant after %d attempts",
            _DELETE_RETRIES,
        )

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------
    def count(self, kind: Optional[str] = None) -> int:
        self._ensure_connection_and_collection()
        if self.client is None:
            return 0

        try:
            count_filter = None
            if kind:
                count_filter = Filter(
                    must=[FieldCondition(key="kind", match=MatchValue(value=kind))]
                )
            result = self.client.count(
                collection_name=self.collection_name,
                count_filter=count_filter,
                exact=True,
            )
            return int(result.count)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Qdrant count failed: %s", exc)
            return 0

    def search(
        self,
        query: str,
        kind: Optional[str] = None,
        top_n: int = 5,
    ) -> List[KnowledgeEntry]:
        self._ensure_connection_and_collection()
        if self.client is None:
            logger.warning("Qdrant unavailable; returning empty results")
            return []
        if not (query or "").strip() or top_n <= 0:
            return []

        try:
            query_vector = embedding_model.encode_one(query)
            must = []
            if kind:
                must.append(FieldCondition(key="kind", match=MatchValue(value=kind)))
            search_filter = Filter(must=must) if must else None

            response = self.client.query_points(
                collection_name=self.collection_name,
                query=query_vector,
                limit=top_n,
                query_filter=search_filter,
            )
            results: List[KnowledgeEntry] = []
            for hit in response.points:
                payload = hit.payload or {}
                try:
                    results.append(
                        KnowledgeEntry.from_payload(
                            payload,
                            score=float(hit.score) if hit.score is not None else None,
                        )
                    )
                except ValueError as exc:
                    logger.warning(
                        "Skipping malformed Qdrant payload %s: %s",
                        hit.id,
                        exc,
                    )
            logger.debug("Vector search returned %d results", len(results))
            return results
        except Exception as exc:  # noqa: BLE001 - деградируем до BM25
            logger.error("Vector search failed: %s", exc)
            return []


_vector_index: Optional[VectorIndex] = None


def get_vector_index() -> VectorIndex:
    global _vector_index
    if _vector_index is None:
        _vector_index = VectorIndex()
    return _vector_index


def reset_vector_index() -> None:
    """Сбрасывает singleton (тесты и переключение настроек)."""

    global _vector_index
    _vector_index = None

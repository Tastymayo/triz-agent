# backend/data/embeddings.py
"""Ленивый singleton модели эмбеддингов.

Модель ``paraphrase-multilingual-MiniLM-L12-v2`` весит около 470 МБ.
Экземпляр создаётся один раз на процесс: иначе каждый ``VectorIndex``
загружал бы свою копию и pytest съел бы всю RAM.
"""

from __future__ import annotations

import logging
import sys
from typing import List, Optional, Union

from backend.core.config import get_settings

logger = logging.getLogger(__name__)

_DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


class EmbeddingModel:
    """Обёртка над ``SentenceTransformer`` с ленивой загрузкой."""

    _model = None
    _dimension: Optional[int] = None
    _loaded_name: Optional[str] = None

    def __init__(self, model_name: Optional[str] = None) -> None:
        self.model_name = model_name

    def _resolve_name(self) -> str:
        if self.model_name:
            return self.model_name
        return get_settings().HF_EMBEDDING_MODEL or _DEFAULT_MODEL

    def _load(self) -> None:
        name = self._resolve_name()
        if EmbeddingModel._model is not None and EmbeddingModel._loaded_name == name:
            return

        # Импорт внутри метода: тесты BM25/RRF не должны тянуть torch.
        from sentence_transformers import SentenceTransformer

        logger.info("Loading embedding model: %s...", name)
        model = SentenceTransformer(name)

        get_dimension = getattr(model, "get_embedding_dimension", None)
        if get_dimension is None:
            get_dimension = model.get_sentence_embedding_dimension

        EmbeddingModel._model = model
        EmbeddingModel._dimension = int(get_dimension())
        EmbeddingModel._loaded_name = name
        logger.info("Embedding model loaded (dim=%d)", EmbeddingModel._dimension)

    @classmethod
    def reset(cls) -> None:
        """Сбрасывает singleton (тесты и смена модели)."""

        cls._model = None
        cls._dimension = None
        cls._loaded_name = None

    @property
    def dimension(self) -> int:
        self._load()
        assert EmbeddingModel._dimension is not None
        return EmbeddingModel._dimension

    def encode(
        self,
        texts: Union[str, List[str]],
        normalize: bool = True,
    ) -> List[List[float]]:
        """Возвращает эмбеддинги в JSON-сериализуемом виде."""

        self._load()
        if isinstance(texts, str):
            texts = [texts]
        if not texts:
            return []

        embeddings = EmbeddingModel._model.encode(
            texts,
            normalize_embeddings=normalize,
            show_progress_bar=sys.stdout.isatty(),
        )
        return embeddings.tolist()

    def encode_one(self, text: str, normalize: bool = True) -> List[float]:
        """Эмбеддинг одной строки."""

        vectors = self.encode([text], normalize=normalize)
        return vectors[0] if vectors else []


embedding_model = EmbeddingModel()


def unload_embedding_model() -> None:
    """Освобождает модель (используется в тестах)."""

    EmbeddingModel.reset()

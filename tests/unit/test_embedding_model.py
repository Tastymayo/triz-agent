# tests/unit/test_embedding_model.py
"""Ленивый singleton модели эмбеддингов (без скачивания весов)."""

import sys
import types

import pytest

from backend.data.embeddings import EmbeddingModel, embedding_model


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def tolist(self):
        return [list(row) for row in self._rows]


class _FakeSentenceTransformer:
    instances = 0

    def __init__(self, name):
        type(self).instances += 1
        self.name = name

    def get_embedding_dimension(self):
        return 4

    def encode(self, texts, normalize_embeddings=True, show_progress_bar=False):
        return _FakeResult([[0.1, 0.2, 0.3, 0.4] for _ in texts])


@pytest.fixture
def fake_st(monkeypatch):
    module = types.SimpleNamespace(SentenceTransformer=_FakeSentenceTransformer)
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)
    _FakeSentenceTransformer.instances = 0
    EmbeddingModel.reset()
    yield module
    EmbeddingModel.reset()


class TestEmbeddingSingleton:
    def test_model_is_loaded_lazily(self, fake_st):
        model = EmbeddingModel("fake/model")
        assert _FakeSentenceTransformer.instances == 0

        assert model.dimension == 4
        assert _FakeSentenceTransformer.instances == 1

    def test_two_instances_share_one_model(self, fake_st):
        first = EmbeddingModel("fake/model")
        second = EmbeddingModel("fake/model")

        first.encode("привет")
        second.encode("мир")

        assert _FakeSentenceTransformer.instances == 1

    def test_encode_str_and_list(self, fake_st):
        model = EmbeddingModel("fake/model")

        one = model.encode("текст")
        many = model.encode(["a", "b"])

        assert len(one) == 1 and len(one[0]) == 4
        assert len(many) == 2 and len(many[1]) == 4
        assert model.encode_one("x") == [0.1, 0.2, 0.3, 0.4]

    def test_reset_allows_reload(self, fake_st):
        model = EmbeddingModel("fake/model")
        model.encode("x")
        EmbeddingModel.reset()

        model.encode("x")

        assert _FakeSentenceTransformer.instances == 2

    def test_module_level_singleton_is_shared(self, fake_st):
        assert embedding_model is not None

# tests/integration/test_translate_api.py
"""/translate*: перевод, TM, глоссарий, HITL, история и метрики."""

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.api.main import app
from backend.api.routes import translate as translate_routes
from backend.db.models import Base, User
from backend.db.session import get_async_session
from backend.services import translation as translation_service
from backend.utils.security import create_access_token

_PASSWORD_HASH = "$2b$12$" + "x" * 53


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "translate_api.db"


@pytest.fixture
def session_factory(db_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path.as_posix()}",
        poolclass=NullPool,
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _create_schema_and_users():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with factory() as session:
            session.add_all(
                [
                    User(
                        id=str(uuid.uuid4()),
                        email="user@example.com",
                        username="user",
                        hashed_password=_PASSWORD_HASH,
                        role="user",
                        is_active=True,
                    ),
                    User(
                        id=str(uuid.uuid4()),
                        email="editor@example.com",
                        username="editor",
                        hashed_password=_PASSWORD_HASH,
                        role="editor",
                        is_active=True,
                    ),
                    User(
                        id=str(uuid.uuid4()),
                        email="other@example.com",
                        username="other",
                        hashed_password=_PASSWORD_HASH,
                        role="user",
                        is_active=True,
                    ),
                ]
            )
            await session.commit()

    asyncio.run(_create_schema_and_users())
    try:
        yield factory
    finally:
        asyncio.run(engine.dispose())


@pytest.fixture
def client(session_factory):
    async def _override_session():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_async_session] = _override_session
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        app.dependency_overrides.clear()


def _headers(session_factory, email: str):
    async def _load():
        from sqlalchemy import select

        async with session_factory() as session:
            return (
                await session.execute(select(User).where(User.email == email))
            ).scalar_one()

    user = asyncio.run(_load())
    return {
        "Authorization": f"Bearer {create_access_token({'sub': user.id, 'role': user.role})}"
    }


def _result(**overrides):
    payload = {
        "source_text": "The pump is noisy",
        "translated_text": "Насос шумит",
        "source_lang": "auto",
        "detected_source_lang": "en",
        "target_lang": "ru",
        "mode": "hybrid",
        "model_used": "qwen2.5:7b",
        "attempts": 1,
        "quality_score": 1.0,
        "passed": True,
        "reasons": [],
        "tm_hit": False,
        "glossary_terms_used": ["pump"],
        "hitl_required": False,
        "hitl_id": None,
        "variants": [],
    }
    payload.update(overrides)
    return payload


class TestTranslateAuthAndOptions:
    def test_requires_token(self, client):
        response = client.post("/translate", json={"text": "Hello"})
        assert response.status_code == 401

    def test_options(self, client, session_factory):
        response = client.get(
            "/translate/options",
            headers=_headers(session_factory, "user@example.com"),
        )
        assert response.status_code == 200
        body = response.json()
        assert "ru" in body["languages"]
        assert "en" in body["target_languages"]
        assert body["default_target"] == "ru"
        assert {mode["code"] for mode in body["modes"]} >= {"basic", "hybrid", "full"}
        assert body["models"]

    def test_validation_rejects_unknown_language_and_mode(
        self, client, session_factory
    ):
        headers = _headers(session_factory, "user@example.com")
        bad_lang = client.post(
            "/translate",
            json={"text": "Hello", "target_lang": "xx"},
            headers=headers,
        )
        assert bad_lang.status_code == 422

        bad_mode = client.post(
            "/translate",
            json={"text": "Hello", "mode": "unknown"},
            headers=headers,
        )
        assert bad_mode.status_code == 422

        empty_batch = client.post(
            "/translate/batch",
            json={"texts": ["   "]},
            headers=headers,
        )
        assert empty_batch.status_code == 422


class TestTranslateFlow:
    def test_single_translate_and_history_isolation(
        self, client, session_factory, monkeypatch
    ):
        async def fake_translate(*args, **kwargs):
            return _result()

        monkeypatch.setattr(
            translate_routes.service, "perform_translation", fake_translate
        )

        user_headers = _headers(session_factory, "user@example.com")
        response = client.post(
            "/translate",
            json={
                "text": "The pump is noisy",
                "source_lang": "auto",
                "target_lang": "ru",
                "mode": "hybrid",
            },
            headers=user_headers,
        )
        assert response.status_code == 200
        body = response.json()
        assert body["translated_text"] == "Насос шумит"
        assert body["glossary_terms_used"] == ["pump"]
        assert body["passed"] is True

        history = client.get("/translate/history", headers=user_headers)
        assert history.status_code == 200
        entries = history.json()["entries"]
        assert len(entries) == 1
        assert entries[0]["source_text"] == "The pump is noisy"

        other_headers = _headers(session_factory, "other@example.com")
        other_history = client.get("/translate/history", headers=other_headers)
        assert other_history.status_code == 200
        assert other_history.json()["entries"] == []

        cleared = client.delete("/translate/history", headers=user_headers)
        assert cleared.status_code == 200
        assert cleared.json()["deleted"] == 1
        assert (
            client.get("/translate/history", headers=user_headers).json()["entries"]
            == []
        )

    def test_batch_translate(self, client, session_factory, monkeypatch):
        async def fake_batch(*args, **kwargs):
            return {
                "items": [
                    _result(),
                    _result(
                        source_text="The valve is stuck",
                        translated_text="Клапан заклинило",
                        tm_hit=True,
                    ),
                ],
                "total": 2,
                "passed": 2,
                "tm_hits": 1,
                "hitl_required": 0,
            }

        monkeypatch.setattr(
            translate_routes.service, "perform_translation_batch", fake_batch
        )

        headers = _headers(session_factory, "user@example.com")
        response = client.post(
            "/translate/batch",
            json={"texts": ["The pump is noisy", "The valve is stuck"]},
            headers=headers,
        )
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 2
        assert body["tm_hits"] == 1
        assert len(body["items"]) == 2

    def test_ensemble_translate(self, client, session_factory, monkeypatch):
        async def fake_ensemble(*args, **kwargs):
            return _result(
                model_used="llama3.1:8b",
                variants=[
                    {
                        "model": "qwen2.5:7b",
                        "translated_text": "Насос шумит",
                        "quality_score": 1.0,
                        "passed": True,
                        "reasons": [],
                    },
                    {
                        "model": "llama3.1:8b",
                        "translated_text": "Насос издаёт шум",
                        "quality_score": 0.9,
                        "passed": True,
                        "reasons": [],
                    },
                ],
            )

        monkeypatch.setattr(
            translate_routes.service, "perform_translation_ensemble", fake_ensemble
        )

        headers = _headers(session_factory, "user@example.com")
        response = client.post(
            "/translate/ensemble",
            json={
                "text": "The pump is noisy",
                "models": ["qwen2.5:7b", "llama3.1:8b"],
            },
            headers=headers,
        )
        assert response.status_code == 200
        body = response.json()
        assert body["model_used"] == "llama3.1:8b"
        assert len(body["variants"]) == 2


class TestTmGlossaryAndHitl:
    def test_tm_crud(self, client, session_factory):
        headers = _headers(session_factory, "user@example.com")
        created = client.post(
            "/translate/memory",
            json={
                "source_lang": "en",
                "target_lang": "ru",
                "source_text": "Hello world",
                "target_text": "Привет мир",
            },
            headers=headers,
        )
        assert created.status_code == 200
        entry_id = created.json()["id"]

        listed = client.get(
            "/translate/memory",
            params={"source_lang": "en", "target_lang": "ru", "query": "ПРИВЕТ"},
            headers=headers,
        )
        assert listed.status_code == 200
        assert listed.json()["total"] == 1

        deleted = client.delete(f"/translate/memory/{entry_id}", headers=headers)
        assert deleted.status_code == 200
        assert client.get("/translate/memory", headers=headers).json()["total"] == 0

    def test_glossary_requires_editor(self, client, session_factory):
        user_headers = _headers(session_factory, "user@example.com")
        editor_headers = _headers(session_factory, "editor@example.com")

        payload = {
            "source_lang": "en",
            "target_lang": "ru",
            "source_term": "pump",
            "target_term": "насос",
            "note": "техника",
        }
        forbidden = client.post(
            "/translate/glossary", json=payload, headers=user_headers
        )
        assert forbidden.status_code == 403

        created = client.post(
            "/translate/glossary", json=payload, headers=editor_headers
        )
        assert created.status_code == 200
        entry_id = created.json()["id"]

        listed = client.get(
            "/translate/glossary",
            params={"query": "НАСОС"},
            headers=user_headers,
        )
        assert listed.status_code == 200
        assert listed.json()["total"] == 1

        delete_forbidden = client.delete(
            f"/translate/glossary/{entry_id}", headers=user_headers
        )
        assert delete_forbidden.status_code == 403
        deleted = client.delete(
            f"/translate/glossary/{entry_id}", headers=editor_headers
        )
        assert deleted.status_code == 200

    def test_hitl_queue_confirm_reject_and_metrics(self, client, session_factory):
        headers = _headers(session_factory, "editor@example.com")

        async def _seed():
            async with session_factory() as session:
                first = await translation_service.queue_uncertain(
                    session,
                    source_text="The pump is noisy",
                    source_lang="en",
                    target_lang="ru",
                    proposed_translation="The pump is noisy",
                    mode="full",
                    model_used="qwen2.5:7b",
                    attempts=3,
                    quality_score=0.2,
                    reasons=["перевод совпадает с исходным текстом"],
                )
                second = await translation_service.queue_uncertain(
                    session,
                    source_text="Open the valve",
                    source_lang="en",
                    target_lang="ru",
                    proposed_translation="Open the valve",
                    mode="full",
                    model_used="qwen2.5:7b",
                    attempts=3,
                    quality_score=0.2,
                    reasons=["перевод совпадает с исходным текстом"],
                )
                return first, second

        first_id, second_id = asyncio.run(_seed())

        queue = client.get("/translate/hitl", headers=headers)
        assert queue.status_code == 200
        assert queue.json()["total"] == 2

        stats = client.get("/translate/hitl/stats", headers=headers)
        assert stats.status_code == 200
        assert stats.json()["pending"] == 2

        confirmed = client.post(
            f"/translate/hitl/{first_id}/confirm",
            json={"corrected_translation": "Насос шумит"},
            headers=headers,
        )
        assert confirmed.status_code == 200

        rejected = client.post(f"/translate/hitl/{second_id}/reject", headers=headers)
        assert rejected.status_code == 200

        stats = client.get("/translate/hitl/stats", headers=headers).json()
        assert stats == {"pending": 0, "confirmed": 1, "rejected": 1}

        # Подтверждённый перевод попал в TM.
        tm = client.get(
            "/translate/memory", params={"query": "Насос"}, headers=headers
        ).json()
        assert tm["total"] == 1

        metrics = client.get("/translate/metrics", headers=headers)
        assert metrics.status_code == 200
        body = metrics.json()
        assert body["tm_entries"] == 1
        assert body["hitl"]["confirmed"] == 1
        assert body["hitl"]["rejected"] == 1

    def test_hitl_requires_editor(self, client, session_factory):
        headers = _headers(session_factory, "user@example.com")
        assert client.get("/translate/hitl", headers=headers).status_code == 403
        assert client.get("/translate/hitl/stats", headers=headers).status_code == 403

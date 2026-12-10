# tests/integration/test_eval_api.py
"""Роут /eval/run: авторизация, валидация длин, метрики."""

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.api.main import app
from backend.db.models import Base, User
from backend.db.session import get_async_session
from backend.utils.security import create_access_token

_PASSWORD_HASH = "$2b$12$" + "x" * 53


@pytest.fixture
def client(tmp_path):
    db_path = tmp_path / "eval_api.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path.as_posix()}",
        poolclass=NullPool,
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _create():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with factory() as session:
            session.add(
                User(
                    id=str(uuid.uuid4()),
                    email="eval@example.com",
                    username="eval",
                    hashed_password=_PASSWORD_HASH,
                    role="user",
                    is_active=True,
                )
            )
            await session.commit()

    asyncio.run(_create())

    async def _override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_async_session] = _override_session
    test_client = TestClient(app)
    try:
        yield test_client, factory
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())


def _headers(factory):
    async def _load():
        from sqlalchemy import select

        async with factory() as session:
            return (
                await session.execute(
                    select(User).where(User.email == "eval@example.com")
                )
            ).scalar_one()

    user = asyncio.run(_load())
    token = create_access_token({"sub": user.id, "role": user.role})
    return {"Authorization": f"Bearer {token}"}


def test_requires_token(client):
    test_client, _ = client
    response = test_client.post("/eval/run", json={"hypotheses": ["а"]})
    assert response.status_code == 401


def test_metrics_with_references(client):
    test_client, factory = client
    response = test_client.post(
        "/eval/run",
        json={
            "hypotheses": ["применить демпфер", "изменить форму"],
            "references": ["применить демпфер", "изменить профиль"],
            "methods": [["ifr"], []],
        },
        headers=_headers(factory),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["method_coverage"] == 0.5
    assert 0.0 < body["token_f1"] <= 1.0
    assert 0.0 < body["char_ngram_f1"] <= 1.0


def test_lengths_mismatch_is_422(client):
    test_client, factory = client
    response = test_client.post(
        "/eval/run",
        json={"hypotheses": ["a", "b"], "references": ["a"]},
        headers=_headers(factory),
    )
    assert response.status_code == 422


def test_empty_hypotheses_is_422(client):
    test_client, factory = client
    response = test_client.post(
        "/eval/run", json={"hypotheses": []}, headers=_headers(factory)
    )
    assert response.status_code == 422

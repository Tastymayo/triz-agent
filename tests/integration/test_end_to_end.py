# tests/integration/test_end_to_end.py
"""Сквозной сценарий: регистрация → логин → решение → кэш → HITL → база.

LLM и сеть не используются: пайплайн подменяется, всё остальное —
настоящие роуты, БД, HITL-менеджер и кэш ответа.
"""

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.api.main import app
from backend.api.routes import admin as admin_routes
from backend.api.routes import solve as solve_routes
from backend.data.knowledge_manager import KnowledgeManager
from backend.db.models import Base, User
from backend.db.session import get_async_session
from backend.hitl import active_learning, feedback
from backend.hitl.active_learning import ActiveLearningManager
from backend.services import pipeline
from backend.utils.security import create_access_token

TASK = "Снизить шум вентилятора без роста энергопотребления"
DESIRED = "шум ниже 40 дБ"
SOLUTION = "Изменили профиль лопастей по закону золотого сечения."
CORRECTED = "Добавили демпфер на стойку и скруглили кромки лопастей."
CONFIRMED = "Уменьшили частоту вращения и добавили виброизоляторы."
PENDING_TASK = "Устранить люфт вала без замены подшипника"

_PASSWORD_HASH = "$2b$12$" + "x" * 53


class FakeVectorIndex:
    def add_entries(self, entries):
        return None


def _result(**overrides):
    result = pipeline.empty_result(
        engine="ollama", translator="ollama", model="qwen2.5:7b", eval_mode="full"
    )
    result["solution"] = SOLUTION
    result["recommended_methods"] = ["ifr"]
    result["critic_score"] = 8.2
    result["validation_passed"] = True
    result.update(overrides)
    return result


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_path = tmp_path / "e2e.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path.as_posix()}",
        poolclass=NullPool,
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _create_schema_and_users():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with factory() as session:
            session.add(
                User(
                    id=str(uuid.uuid4()),
                    email="editor@example.com",
                    username="editor",
                    hashed_password=_PASSWORD_HASH,
                    role="editor",
                    is_active=True,
                )
            )
            session.add(
                User(
                    id=str(uuid.uuid4()),
                    email="admin@example.com",
                    username="admin",
                    hashed_password=_PASSWORD_HASH,
                    role="admin",
                    is_active=True,
                )
            )
            await session.commit()

    asyncio.run(_create_schema_and_users())

    manager = KnowledgeManager(
        session_factory=factory,
        vector_index_factory=FakeVectorIndex,
    )
    monkeypatch.setattr(active_learning, "AsyncSessionLocal", factory)
    monkeypatch.setattr(active_learning, "knowledge_manager", manager)
    monkeypatch.setattr(feedback, "AsyncSessionLocal", factory)
    monkeypatch.setattr(feedback, "knowledge_manager", manager)
    monkeypatch.setattr(admin_routes, "knowledge_manager", manager)

    async def _override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_async_session] = _override_session
    client = TestClient(app)
    try:
        yield {"client": client, "factory": factory, "manager": manager}
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())


def _headers(env, role):
    async def _load():
        async with env["factory"]() as session:
            return (
                await session.execute(select(User).where(User.role == role))
            ).scalar_one()

    user = asyncio.run(_load())
    token = create_access_token({"sub": user.id, "role": user.role})
    return {"Authorization": f"Bearer {token}"}


async def _add_pending(env):
    return await ActiveLearningManager.add_uncertain_example(
        task_text=PENDING_TASK,
        desired_result="люфт устранён",
        proposed_solution=SOLUTION,
        project_name="e2e",
        recommended_methods=["ifr"],
        critic_score=5.5,
        validation_passed=True,
        session_factory=env["factory"],
    )


def test_full_user_journey(env, monkeypatch):
    client = env["client"]
    calls = {"total": 0}

    async def fake_solution(*args, **kwargs):
        calls["total"] += 1
        return _result(cached=calls["total"] > 1)

    monkeypatch.setattr(solve_routes, "perform_solution", fake_solution)

    # 1. Регистрация нового пользователя.
    registration = client.post(
        "/auth/register",
        json={
            "email": "e2e@example.com",
            "username": "e2e_user",
            "password": "TestPass1234",
        },
    )
    assert registration.status_code == 201
    token = registration.json()["access_token"]
    user_headers = {"Authorization": f"Bearer {token}"}

    # 2. Вход с теми же данными.
    login = client.post(
        "/auth/login",
        json={"email": "e2e@example.com", "password": "TestPass1234"},
    )
    assert login.status_code == 200
    assert login.json()["access_token"]

    # 3. Профиль.
    me = client.get("/auth/me", headers=user_headers)
    assert me.status_code == 200
    assert me.json()["email"] == "e2e@example.com"

    # 4. Первое решение — не из кэша.
    first = client.post(
        "/solve",
        json={"task_text": TASK, "desired_result": DESIRED},
        headers=user_headers,
    )
    assert first.status_code == 200
    assert first.json()["solution"] == SOLUTION
    assert first.json()["cached"] is False

    # 5. Повторный запрос — кэш.
    second = client.post(
        "/solve",
        json={"task_text": TASK, "desired_result": DESIRED},
        headers=user_headers,
    )
    assert second.status_code == 200
    assert second.json()["cached"] is True
    assert second.json()["solution"] == SOLUTION

    # 6. Прямое сохранение экспертной правки.
    saved = client.post(
        "/hitl/save-correction",
        json={
            "task_text": TASK,
            "desired_result": DESIRED,
            "corrected_solution": CORRECTED,
            "methods": ["ifr"],
            "industry": "general",
        },
        headers=_headers(env, "editor"),
    )
    assert saved.status_code == 201
    assert saved.json()["status"] == "ok"
    assert saved.json()["message"] == "Correction saved"

    # 7. Очередь HITL: pending-пример и подтверждение.
    example_id = asyncio.run(_add_pending(env))
    queue = client.get("/hitl/uncertain", headers=_headers(env, "editor"))
    assert queue.status_code == 200
    assert queue.json()["stats"]["pending"] == 1

    confirmed = client.post(
        f"/hitl/uncertain/{example_id}/confirm",
        json={"corrected_solution": CONFIRMED, "industry": "general"},
        headers=_headers(env, "editor"),
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["case_inserted"] is True

    stats = client.get("/hitl/uncertain/stats", headers=_headers(env, "editor"))
    assert stats.status_code == 200
    assert stats.json() == {"pending": 0, "confirmed": 1, "rejected": 0}

    # 8. Новые кейсы видны в админском списке базы знаний.
    cases = client.get("/admin/cases/list", headers=_headers(env, "admin"))
    assert cases.status_code == 200
    texts = [entry["text"] for entry in cases.json()["entries"]]
    assert any(TASK in text for text in texts)
    assert any(PENDING_TASK in text for text in texts)
    assert cases.json()["total"] == 2

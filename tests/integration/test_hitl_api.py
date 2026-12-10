# tests/integration/test_hitl_api.py
"""HITL-роуты: роли, очередь, подтверждение, отклонение, статистика."""

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.api.main import app
from backend.data.knowledge_manager import KnowledgeManager
from backend.db.models import Base, User
from backend.db.session import get_async_session
from backend.hitl import active_learning, feedback
from backend.hitl.active_learning import ActiveLearningManager
from backend.utils.security import create_access_token

TASK = "Устранить перегрев подшипника без роста габаритов"
DESIRED = "температура ниже, габариты те же"
SOLUTION = "Добавили каналы охлаждения в корпус подшипника."
CORRECTED = "Использовали пористый вкладыш, пропитанный маслом."

_PASSWORD_HASH = "$2b$12$" + "x" * 53


class FakeVectorIndex:
    def add_entries(self, entries):
        return None


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_path = tmp_path / "hitl_api.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path.as_posix()}",
        poolclass=NullPool,
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _create_schema_and_users():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with factory() as session:
            roles = {"user": "user", "editor": "editor", "admin": "admin"}
            for name, role in roles.items():
                session.add(
                    User(
                        id=str(uuid.uuid4()),
                        email=f"{name}@example.com",
                        username=name,
                        hashed_password=_PASSWORD_HASH,
                        role=role,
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


def _token(env, role):
    async def _load():
        from sqlalchemy import select

        async with env["factory"]() as session:
            return (
                await session.execute(select(User).where(User.role == role))
            ).scalar_one()

    user = asyncio.run(_load())
    return create_access_token({"sub": user.id, "role": user.role})


def _headers(env, role):
    return {"Authorization": f"Bearer {_token(env, role)}"}


async def _add_pending(env, **overrides):
    params = dict(
        task_text=TASK,
        desired_result=DESIRED,
        proposed_solution=SOLUTION,
        project_name="proj",
        recommended_methods=["ifr"],
        critic_score=5.5,
        validation_passed=True,
    )
    params.update(overrides)
    return await ActiveLearningManager.add_uncertain_example(
        session_factory=env["factory"], **params
    )


class TestHitlAuth:
    def test_requires_token(self, env):
        response = env["client"].get("/hitl/uncertain")
        assert response.status_code == 401

    def test_user_forbidden(self, env):
        response = env["client"].get("/hitl/uncertain", headers=_headers(env, "user"))
        assert response.status_code == 403

    def test_editor_allowed(self, env):
        response = env["client"].get("/hitl/uncertain", headers=_headers(env, "editor"))
        assert response.status_code == 200
        body = response.json()
        assert body["examples"] == []
        assert body["stats"] == {"pending": 0, "confirmed": 0, "rejected": 0}
        assert body["total"] == 0
        assert body["limit"] == 10
        assert body["offset"] == 0


class TestSaveCorrection:
    def test_editor_saves_correction(self, env):
        response = env["client"].post(
            "/hitl/save-correction",
            json={
                "task_text": TASK,
                "desired_result": DESIRED,
                "corrected_solution": SOLUTION,
                "methods": ["ifr", "resource_analysis"],
            },
            headers=_headers(env, "editor"),
        )
        assert response.status_code == 201
        assert response.json()["status"] == "ok"

    def test_duplicate_is_skipped(self, env):
        payload = {"task_text": TASK, "corrected_solution": SOLUTION}
        headers = _headers(env, "editor")

        first = env["client"].post(
            "/hitl/save-correction", json=payload, headers=headers
        )
        second = env["client"].post(
            "/hitl/save-correction", json=payload, headers=headers
        )

        assert first.status_code == 201
        assert second.status_code == 201
        assert second.json()["status"] == "skipped"

    def test_empty_task_is_422(self, env):
        response = env["client"].post(
            "/hitl/save-correction",
            json={"task_text": "   ", "corrected_solution": SOLUTION},
            headers=_headers(env, "editor"),
        )
        assert response.status_code == 422

    def test_unknown_method_is_422(self, env):
        response = env["client"].post(
            "/hitl/save-correction",
            json={
                "task_text": TASK,
                "corrected_solution": SOLUTION,
                "methods": ["telepathy"],
            },
            headers=_headers(env, "editor"),
        )
        assert response.status_code == 422


class TestQueue:
    def test_pending_example_is_listed(self, env):
        asyncio.run(_add_pending(env))

        response = env["client"].get("/hitl/uncertain", headers=_headers(env, "editor"))
        body = response.json()

        assert response.status_code == 200
        assert body["total"] == 1
        assert body["stats"]["pending"] == 1
        example = body["examples"][0]
        assert example["task_text"] == TASK
        assert example["recommended_methods"] == ["ifr"]
        assert example["critic_score"] == 5.5

    def test_project_filter(self, env):
        asyncio.run(_add_pending(env, task_text="Задача A", project_name="alpha"))
        asyncio.run(_add_pending(env, task_text="Задача B", project_name="beta"))

        response = env["client"].get(
            "/hitl/uncertain?project_name=alpha",
            headers=_headers(env, "editor"),
        )
        body = response.json()
        assert body["total"] == 1
        assert body["examples"][0]["task_text"] == "Задача A"

    def test_limit_validation(self, env):
        response = env["client"].get(
            "/hitl/uncertain?limit=0", headers=_headers(env, "editor")
        )
        assert response.status_code == 422

    def test_stats_route(self, env):
        asyncio.run(_add_pending(env))

        response = env["client"].get(
            "/hitl/uncertain/stats", headers=_headers(env, "editor")
        )
        assert response.status_code == 200
        assert response.json() == {"pending": 1, "confirmed": 0, "rejected": 0}


class TestConfirmReject:
    def test_confirm_adds_case(self, env):
        example_id = asyncio.run(_add_pending(env))

        response = env["client"].post(
            f"/hitl/uncertain/{example_id}/confirm",
            json={"corrected_solution": CORRECTED},
            headers=_headers(env, "editor"),
        )

        assert response.status_code == 200
        body = response.json()
        assert body["case_inserted"] is True
        assert body["tm_inserted"] is True

        queue = (
            env["client"].get("/hitl/uncertain", headers=_headers(env, "editor")).json()
        )
        assert queue["total"] == 0
        assert queue["stats"] == {"pending": 0, "confirmed": 1, "rejected": 0}

    def test_second_confirm_is_404(self, env):
        example_id = asyncio.run(_add_pending(env))
        headers = _headers(env, "editor")
        payload = {"corrected_solution": CORRECTED}

        first = env["client"].post(
            f"/hitl/uncertain/{example_id}/confirm",
            json=payload,
            headers=headers,
        )
        second = env["client"].post(
            f"/hitl/uncertain/{example_id}/confirm",
            json=payload,
            headers=headers,
        )

        assert first.status_code == 200
        assert second.status_code == 404
        assert second.json()["code"] == "uncertain_example_not_found"

    def test_empty_correction_is_422(self, env):
        example_id = asyncio.run(_add_pending(env))

        response = env["client"].post(
            f"/hitl/uncertain/{example_id}/confirm",
            json={"corrected_solution": "   "},
            headers=_headers(env, "editor"),
        )
        assert response.status_code == 422

    def test_reject_marks_rejected(self, env):
        example_id = asyncio.run(_add_pending(env))

        response = env["client"].post(
            f"/hitl/uncertain/{example_id}/reject",
            headers=_headers(env, "editor"),
        )

        assert response.status_code == 200

        stats = (
            env["client"]
            .get("/hitl/uncertain/stats", headers=_headers(env, "editor"))
            .json()
        )
        assert stats == {"pending": 0, "confirmed": 0, "rejected": 1}

    def test_reject_unknown_is_404(self, env):
        response = env["client"].post(
            "/hitl/uncertain/missing/reject",
            headers=_headers(env, "editor"),
        )
        assert response.status_code == 404

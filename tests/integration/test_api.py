# tests/integration/test_api.py
"""/solve*, /admin* на SQLite: аутентификация, роли, форма ответа."""

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.api.main import app
from backend.api.routes import admin as admin_routes
from backend.api.routes import solve as solve_routes
from backend.db.models import Base, User
from backend.db.session import get_async_session
from backend.services import pipeline
from backend.utils.security import create_access_token

TASK = "Снизить вибрацию насоса без роста стоимости"
DESIRED = "вибрация в норме"

_PASSWORD_HASH = "$2b$12$" + "x" * 53


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test_api.db"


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
            user = User(
                id=str(uuid.uuid4()),
                email="user@example.com",
                username="user",
                hashed_password=_PASSWORD_HASH,
                role="user",
                is_active=True,
            )
            admin = User(
                id=str(uuid.uuid4()),
                email="admin@example.com",
                username="admin",
                hashed_password=_PASSWORD_HASH,
                role="admin",
                is_active=True,
            )
            session.add_all([user, admin])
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


def _token(session_factory, role: str) -> str:
    async def _load():
        from sqlalchemy import select

        async with session_factory() as session:
            return (
                await session.execute(select(User).where(User.role == role))
            ).scalar_one()

    user = asyncio.run(_load())
    return create_access_token({"sub": user.id, "role": user.role})


@pytest.fixture
def user_headers(session_factory):
    return {"Authorization": f"Bearer {_token(session_factory, 'user')}"}


@pytest.fixture
def admin_headers(session_factory):
    return {"Authorization": f"Bearer {_token(session_factory, 'admin')}"}


def _result(**overrides):
    result = pipeline.empty_result(
        engine="ollama", translator="ollama", model="qwen2.5:7b", eval_mode="full"
    )
    result["solution"] = "Готовое решение задачи"
    result["recommended_methods"] = ["ifr"]
    result["critic_score"] = 8.0
    result.update(overrides)
    return result


class TestSolveAuth:
    def test_requires_token(self, client):
        response = client.post("/solve", json={"task_text": TASK})
        assert response.status_code == 401

    def test_invalid_token(self, client):
        response = client.post(
            "/solve",
            json={"task_text": TASK},
            headers={"Authorization": "Bearer nonsense"},
        )
        assert response.status_code == 401


class TestSolve:
    def test_returns_solution_and_details(self, client, user_headers, monkeypatch):
        async def fake_solution(*args, **kwargs):
            return _result(
                terms_used=[],
                cases_used=[],
                validation_passed=True,
                editor_changed=True,
                iterations=1,
            )

        monkeypatch.setattr(solve_routes, "perform_solution", fake_solution)

        response = client.post(
            "/solve",
            json={"task_text": TASK, "desired_result": DESIRED},
            headers=user_headers,
        )

        assert response.status_code == 200
        body = response.json()
        assert body["solution"] == "Готовое решение задачи"
        assert body["model_used"] == "qwen2.5:7b"
        assert body["eval_mode"] == "full"
        assert body["cached"] is False
        assert body["critic_score"] == 8.0
        assert body["iterations"] == 1
        assert body["recommended_methods"] == ["ifr"]

    def test_short_task_is_422(self, client, user_headers):
        response = client.post("/solve", json={"task_text": "ab"}, headers=user_headers)
        assert response.status_code == 422

    def test_off_topic_request_is_rejected_before_pipeline(
        self, client, user_headers, monkeypatch
    ):
        called = []

        async def fake_solution(*args, **kwargs):
            called.append(True)
            return _result()

        monkeypatch.setattr(solve_routes, "perform_solution", fake_solution)

        response = client.post(
            "/solve",
            json={"task_text": "напиши калькулятор на питоне"},
            headers=user_headers,
        )

        assert response.status_code == 422
        body = response.json()
        assert body["code"] == "request_rejected"
        assert "код" in body["detail"]
        assert body["context"]["category"] == "code"
        assert called == []

    def test_unknown_eval_mode_is_400(self, client, user_headers):
        response = client.post(
            "/solve",
            json={"task_text": TASK, "eval_mode": "turbo"},
            headers=user_headers,
        )
        assert response.status_code == 400
        assert response.json()["code"] == "unknown_eval_mode"

    def test_cached_solution_is_flagged(self, client, user_headers, monkeypatch):
        async def fake_solution(*args, **kwargs):
            return _result(cached=True, critic_reasoning="Cached solution")

        monkeypatch.setattr(solve_routes, "perform_solution", fake_solution)

        response = client.post("/solve", json={"task_text": TASK}, headers=user_headers)
        assert response.status_code == 200
        assert response.json()["cached"] is True

    def test_strict_engine_is_forwarded(self, client, user_headers, monkeypatch):
        captured = {}

        async def fake_solution(*args, **kwargs):
            captured.update(kwargs)
            return _result()

        monkeypatch.setattr(solve_routes, "perform_solution", fake_solution)

        response = client.post(
            "/solve",
            json={
                "task_text": TASK,
                "engine": "ollama",
                "strict_engine": True,
            },
            headers=user_headers,
        )
        assert response.status_code == 200
        assert captured["strict_engine"] is True

    def test_engine_fallback_error_is_503(self, client, user_headers, monkeypatch):
        from backend.core.exceptions import EngineFallbackTriggeredError

        async def fake_solution(*args, **kwargs):
            raise EngineFallbackTriggeredError("fallback", context={})

        monkeypatch.setattr(solve_routes, "perform_solution", fake_solution)

        response = client.post(
            "/solve",
            json={"task_text": TASK, "engine": "ollama", "strict_engine": True},
            headers=user_headers,
        )
        assert response.status_code == 503
        assert response.json()["code"] == "engine_fallback_triggered"


class TestSolveMulti:
    def test_one_solution_per_method(self, client, user_headers, monkeypatch):
        calls = []

        async def fake_solve(*args, **kwargs):
            forced = kwargs.get("forced_methods") or []
            calls.extend(forced)
            return True, _result(
                solution=f"Решение метода {forced[0] if forced else '?'}",
                recommended_methods=list(forced),
            )

        monkeypatch.setattr(solve_routes, "safe_perform_solution", fake_solve)

        response = client.post(
            "/solve/multi",
            json={"task_text": TASK, "methods": ["ifr", "ariz"]},
            headers=user_headers,
        )

        assert response.status_code == 200
        body = response.json()
        assert set(body["solutions"]) == {"ifr", "ariz"}
        assert set(body["details"]) == {"ifr", "ariz"}
        assert body["solutions"]["ariz"] == "Решение метода ariz"
        assert sorted(calls) == ["ariz", "ifr"]

    def test_unknown_method_is_422(self, client, user_headers):
        response = client.post(
            "/solve/multi",
            json={"task_text": TASK, "methods": ["telepathy"]},
            headers=user_headers,
        )
        assert response.status_code == 422

    def test_empty_methods_is_422(self, client, user_headers):
        response = client.post(
            "/solve/multi",
            json={"task_text": TASK, "methods": []},
            headers=user_headers,
        )
        assert response.status_code == 422


class TestSolveBatch:
    def test_failure_does_not_break_batch(self, client, user_headers, monkeypatch):
        async def fake_solve(task_text, *args, **kwargs):
            if task_text.startswith("плох"):
                return False, _result(
                    solution="",
                    critic_reasoning="Solution failed: LLM down",
                )
            return True, _result(solution=f"Решение: {task_text}")

        monkeypatch.setattr(solve_routes, "safe_perform_solution", fake_solve)

        response = client.post(
            "/solve/batch",
            json={"tasks": ["хорошая задача", "плохая задача"]},
            headers=user_headers,
        )

        assert response.status_code == 200
        body = response.json()
        assert len(body["solutions"]) == 2
        assert "LLM down" in body["details"][1]["critic_reasoning"]

    def test_off_topic_task_rejects_whole_batch(
        self, client, user_headers, monkeypatch
    ):
        called = []

        async def fake_solve(*args, **kwargs):
            called.append(True)
            return True, _result()

        monkeypatch.setattr(solve_routes, "safe_perform_solution", fake_solve)

        response = client.post(
            "/solve/batch",
            json={"tasks": [TASK, "реши уравнение 2+2"]},
            headers=user_headers,
        )

        assert response.status_code == 422
        body = response.json()
        assert body["code"] == "request_rejected"
        assert "задача 2" in body["detail"]
        assert body["context"]["rejected"][0]["category"] == "math"
        assert called == []


class TestEnsemble:
    def test_best_variant_is_selected(self, client, user_headers, monkeypatch):
        async def fake_context(task_text, desired_result="", mode=None):
            return [], [], ["ifr"]

        def fake_prompt(*args, **kwargs):
            return "prompt"

        async def fake_generate(prompt, model, temperature=0.3):
            return f"Решение от {model}"

        class FakeCritic:
            def __init__(self, *args, **kwargs):
                pass

            async def process(self, state):
                solution = state["proposed_solution"]
                score = 9.5 if "model-b" in solution else 5.0
                return {
                    "critic_score": score,
                    "critic_relevance": score,
                    "critic_feasibility": score,
                    "critic_triz_grounding": score,
                    "critic_clarity": score,
                    "critic_reasoning": "ok",
                }

        monkeypatch.setattr(solve_routes, "collect_retrieval_context", fake_context)
        monkeypatch.setattr(solve_routes, "build_solution_prompt", fake_prompt)
        monkeypatch.setattr(solve_routes, "generate_with_model", fake_generate)
        monkeypatch.setattr(solve_routes, "Critic", FakeCritic)

        response = client.post(
            "/solve/ensemble",
            json={
                "task_text": TASK,
                "models": ["model-a", "model-b"],
            },
            headers=user_headers,
        )

        assert response.status_code == 200
        body = response.json()
        assert body["best_model"] == "model-b"
        assert body["best_critic_score"] == 9.5
        assert len(body["variants"]) == 2

    def test_all_models_failing_is_502(self, client, user_headers, monkeypatch):
        async def fake_context(task_text, desired_result="", mode=None):
            return [], [], []

        async def fake_generate(prompt, model, temperature=0.3):
            raise RuntimeError("Ollama down")

        monkeypatch.setattr(solve_routes, "collect_retrieval_context", fake_context)
        monkeypatch.setattr(solve_routes, "build_solution_prompt", lambda *a, **k: "p")
        monkeypatch.setattr(solve_routes, "generate_with_model", fake_generate)

        response = client.post(
            "/solve/ensemble",
            json={"task_text": TASK, "models": ["model-a"]},
            headers=user_headers,
        )

        assert response.status_code == 502


class TestHistory:
    def test_solve_saves_request_and_answer_for_current_user(
        self, client, user_headers, monkeypatch
    ):
        async def fake_solution(*args, **kwargs):
            return _result(
                solution="Сохранённый ответ про вибрацию",
                validation_passed=True,
                terms_used=[],
                cases_used=[],
            )

        monkeypatch.setattr(solve_routes, "perform_solution", fake_solution)

        solve_response = client.post(
            "/solve",
            json={
                "task_text": TASK,
                "desired_result": DESIRED,
                "engine": "auto",
                "eval_mode": "full",
                "domain": "general",
            },
            headers=user_headers,
        )
        assert solve_response.status_code == 200

        history = client.get("/history", headers=user_headers)
        assert history.status_code == 200
        entries = history.json()["entries"]
        assert len(entries) == 1
        entry = entries[0]
        assert entry["task_text"] == TASK
        assert entry["desired_result"] == DESIRED
        assert entry["result"]["solution"] == "Сохранённый ответ про вибрацию"
        assert entry["result"]["recommended_methods"] == ["ifr"]
        assert entry["created_at"]

    def test_history_is_isolated_between_users(
        self, client, user_headers, admin_headers, monkeypatch
    ):
        async def fake_solution(*args, **kwargs):
            return _result(solution="Ответ пользователя")

        monkeypatch.setattr(solve_routes, "perform_solution", fake_solution)

        client.post("/solve", json={"task_text": TASK}, headers=user_headers)

        user_entries = client.get("/history", headers=user_headers).json()["entries"]
        admin_entries = client.get("/history", headers=admin_headers).json()["entries"]
        assert len(user_entries) == 1
        assert admin_entries == []

    def test_repeated_request_updates_entry_instead_of_duplicating(
        self, client, user_headers, monkeypatch
    ):
        counter = {"value": 0}

        async def fake_solution(*args, **kwargs):
            counter["value"] += 1
            return _result(solution=f"Ответ {counter['value']}")

        monkeypatch.setattr(solve_routes, "perform_solution", fake_solution)

        for _ in range(2):
            response = client.post(
                "/solve", json={"task_text": TASK}, headers=user_headers
            )
            assert response.status_code == 200

        entries = client.get("/history", headers=user_headers).json()["entries"]
        assert len(entries) == 1
        assert entries[0]["result"]["solution"] == "Ответ 2"

    def test_clear_history_only_removes_current_user_entries(
        self, client, user_headers, admin_headers, monkeypatch
    ):
        async def fake_solution(*args, **kwargs):
            return _result(solution="Ответ")

        monkeypatch.setattr(solve_routes, "perform_solution", fake_solution)

        client.post("/solve", json={"task_text": TASK}, headers=user_headers)
        cleared = client.delete("/history", headers=user_headers)
        assert cleared.status_code == 200
        assert cleared.json()["deleted"] == 1
        assert client.get("/history", headers=user_headers).json()["entries"] == []
        assert client.get("/history", headers=admin_headers).json()["entries"] == []

    def test_history_requires_token(self, client):
        assert client.get("/history").status_code == 401
        assert client.delete("/history").status_code == 401


class TestAdmin:
    def test_user_cannot_list_terms(self, client, user_headers):
        response = client.get("/admin/terms/list", headers=user_headers)
        assert response.status_code == 403

    def test_admin_lists_terms(self, client, admin_headers, monkeypatch):
        class FakeKnowledgeManager:
            async def list_all(self, **kwargs):
                return []

            async def count(self, kind=None):
                return 0

        monkeypatch.setattr(admin_routes, "knowledge_manager", FakeKnowledgeManager())

        response = client.get("/admin/terms/list", headers=admin_headers)
        assert response.status_code == 200
        body = response.json()
        assert body["entries"] == []
        assert body["total"] == 0

    def test_admin_rejects_bad_csv(self, client, admin_headers):
        response = client.post(
            "/admin/terms/import-csv",
            files={"file": ("terms.csv", b"foo,bar\n1,2\n", "text/csv")},
            headers=admin_headers,
        )
        assert response.status_code == 400
        assert response.json()["code"] == "import_format_error"

    def test_admin_rejects_non_csv_extension(self, client, admin_headers):
        response = client.post(
            "/admin/terms/import-csv",
            files={"file": ("terms.txt", b"term,definition\n", "text/plain")},
            headers=admin_headers,
        )
        assert response.status_code == 400

    def test_cache_stats_and_clear(self, client, admin_headers, monkeypatch):
        class FakeCache:
            async def clear_cache(self, eval_mode=None, task_text=None):
                return 0

        monkeypatch.setattr(admin_routes, "cache_manager", FakeCache())

        stats = client.get("/admin/cache/stats", headers=admin_headers)
        assert stats.status_code == 200
        assert stats.json() == {"total_entries": 0, "total_hits": 0}

        cleared = client.delete("/admin/cache/clear", headers=admin_headers)
        assert cleared.status_code == 200
        assert cleared.json()["deleted"] == 0

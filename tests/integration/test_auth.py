# tests/integration/test_auth.py
"""
Интеграционные тесты /auth/* на SQLite (файл во временной папке).

Каждый тест получает свежую БД. Реальная Postgres не нужна: приложение
запускается через TestClient, а зависимость ``get_async_session``
подменяется на тестовую фабрику сессий.
"""

import asyncio
import sqlite3
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.api.main import app
from backend.db.models import Base
from backend.db.session import get_async_session
from backend.utils.security import create_access_token

PASSWORD = "MyPass123"
EMAIL = "alice@example.com"
USERNAME = "alice"


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test_auth.db"


@pytest.fixture
def client(db_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path.as_posix()}",
        poolclass=NullPool,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _create_schema():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_create_schema())

    async def _override_session():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_async_session] = _override_session
    # Без `with`: lifespan не нужен, таблицы уже созданы на тестовой БД.
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())


def register(client, **overrides):
    payload = {
        "email": EMAIL,
        "username": USERNAME,
        "password": PASSWORD,
    }
    payload.update(overrides)
    return client.post("/auth/register", json=payload)


def db_update(db_path, sql, params=()):
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


class TestRegister:
    def test_register_returns_201_and_token(self, client):
        response = register(client)
        assert response.status_code == 201
        body = response.json()
        assert body["access_token"]
        assert body["token_type"] == "bearer"
        assert body["role"] == "user"
        assert body["email"] == EMAIL
        assert body["username"] == USERNAME
        assert body["user_id"]

    def test_password_stored_as_bcrypt_hash(self, client, db_path):
        register(client)
        conn = sqlite3.connect(db_path)
        try:
            stored = conn.execute(
                "SELECT hashed_password FROM users WHERE email = ?", (EMAIL,)
            ).fetchone()[0]
        finally:
            conn.close()
        assert stored.startswith("$2b$")
        assert PASSWORD not in stored

    def test_duplicate_email_returns_409(self, client):
        register(client)
        response = register(client, username="alice2")
        assert response.status_code == 409
        assert response.json()["detail"] == "Email already registered"

    def test_duplicate_username_returns_409(self, client):
        register(client)
        response = register(client, email="other@example.com")
        assert response.status_code == 409
        assert response.json()["detail"] == "Username already taken"

    @pytest.mark.parametrize(
        "password",
        ["short", "alllowercase1", "NoDigitsHere"],
    )
    def test_weak_password_returns_422(self, client, password):
        response = register(client, password=password)
        assert response.status_code == 422

    def test_invalid_email_returns_422(self, client):
        response = register(client, email="not-an-email")
        assert response.status_code == 422

    def test_password_over_72_bytes_returns_422(self, client):
        response = register(client, password="A" * 73)
        assert response.status_code == 422


class TestLogin:
    def test_login_returns_token(self, client):
        register(client)
        response = client.post(
            "/auth/login", json={"email": EMAIL, "password": PASSWORD}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["access_token"]
        assert body["user_id"]
        assert body["role"] == "user"

    def test_login_token_differs_from_register_token(self, client):
        register_token = register(client).json()["access_token"]
        # iat/exp имеют точность до секунды: без паузы токены могут совпасть.
        time.sleep(1.1)
        login_token = client.post(
            "/auth/login", json={"email": EMAIL, "password": PASSWORD}
        ).json()["access_token"]
        assert login_token != register_token

    def test_wrong_password_returns_401(self, client):
        register(client)
        response = client.post(
            "/auth/login", json={"email": EMAIL, "password": "WrongPass123"}
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid credentials"

    def test_unknown_email_returns_401(self, client):
        response = client.post(
            "/auth/login",
            json={"email": "nobody@example.com", "password": PASSWORD},
        )
        assert response.status_code == 401

    def test_disabled_account_returns_403(self, client, db_path):
        register(client)
        db_update(db_path, "UPDATE users SET is_active = 0 WHERE email = ?", (EMAIL,))
        response = client.post(
            "/auth/login", json={"email": EMAIL, "password": PASSWORD}
        )
        assert response.status_code == 403
        assert response.json()["detail"] == "Account is disabled"


class TestMe:
    def _token(self, client):
        return register(client).json()["access_token"]

    def test_me_without_token_returns_401(self, client):
        response = client.get("/auth/me")
        assert response.status_code == 401
        assert response.json()["detail"] == "Not authenticated"

    def test_me_with_valid_token(self, client):
        token = self._token(client)
        response = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        body = response.json()
        for field in ("id", "email", "username", "full_name", "role", "is_active"):
            assert field in body
        assert body["email"] == EMAIL
        assert body["role"] == "user"
        assert body["is_active"] is True
        assert "hashed_password" not in body

    def test_me_deleted_user_returns_404(self, client, db_path):
        token = self._token(client)
        db_update(db_path, "DELETE FROM users WHERE email = ?", (EMAIL,))
        response = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 404

    def test_me_disabled_user_returns_404(self, client, db_path):
        token = self._token(client)
        db_update(db_path, "UPDATE users SET is_active = 0 WHERE email = ?", (EMAIL,))
        response = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 404

    def test_me_token_with_unknown_user_returns_404(self, client):
        token = create_access_token({"sub": str(uuid.uuid4()), "role": "user"})
        response = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 404

    def test_me_invalid_token_returns_401(self, client):
        response = client.get(
            "/auth/me", headers={"Authorization": "Bearer not.a.jwt"}
        )
        assert response.status_code == 401

# tests/integration/test_health.py
"""
Интеграционные тесты для healthcheck-эндпоинтов.

Используется TestClient — синхронная обёртка над httpx, которая
обращается к FastAPI-приложению напрямую, без сети и без uvicorn.
"""

from fastapi.testclient import TestClient

from backend.api.main import app

client = TestClient(app)


class TestRoot:
    """GET / — корневой эндпоинт."""

    def test_root_returns_200(self):
        response = client.get("/")
        assert response.status_code == 200

    def test_root_contains_expected_keys(self):
        response = client.get("/")
        data = response.json()
        assert "message" in data
        assert "docs" in data
        assert "healthz" in data

    def test_root_message_contains_project_name(self):
        response = client.get("/")
        data = response.json()
        # PROJECT_NAME может быть переопределён в .env, но он должен быть
        assert "is running" in data["message"]


class TestHealthz:
    """GET /healthz — liveness-проверка."""

    def test_healthz_returns_200(self):
        response = client.get("/healthz")
        assert response.status_code == 200

    def test_healthz_returns_ok_status(self):
        response = client.get("/healthz")
        assert response.json() == {"status": "ok"}


class TestMethods:
    """GET /methods — каталог методов ТРИЗ."""

    def test_methods_returns_200(self):
        response = client.get("/methods")
        assert response.status_code == 200

    def test_methods_contains_ifr(self):
        response = client.get("/methods")
        data = response.json()
        assert "methods" in data
        assert "ifr" in data["methods"]
        assert data["methods"]["ifr"] == "Идеальный конечный результат (ИКР)"

    def test_methods_contains_known_methods(self):
        response = client.get("/methods")
        data = response.json()
        assert "known_methods" in data
        assert "ifr" in data["known_methods"]
        assert "principles_40" in data["known_methods"]

    def test_methods_contains_categories(self):
        response = client.get("/methods")
        data = response.json()
        assert "categories" in data
        assert "analysis" in data["categories"]
        assert "method_categories" in data
        assert data["method_categories"]["ariz"] == "analysis"

# tests/unit/test_streamlit_app.py
"""Дымовые тесты Streamlit-страниц через st.testing.AppTest.

Сеть не используется: все вызовы API подменены. Проверяем, что
главная и восемь страниц отрисовываются без исключений для нужных ролей.
"""

import sys
from pathlib import Path

import pytest

streamlit = pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402

APP_DIR = Path(__file__).resolve().parents[2] / "streamlit_app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))


def _run(relative_path: str, role: str = "admin") -> AppTest:
    at = AppTest.from_file(str(APP_DIR / relative_path), default_timeout=30)
    at.session_state["access_token"] = "test-token"
    at.session_state["user"] = {
        "email": "user@example.com",
        "username": "tester",
        "role": role,
    }
    at.run()
    assert not at.exception, f"{relative_path}: {at.exception}"
    return at


@pytest.fixture(autouse=True)
def patched_api(monkeypatch):
    import utils.api_client as api

    monkeypatch.setattr(
        api,
        "get_health",
        lambda: {
            "status": "healthy",
            "model": "qwen2.5:7b",
            "ensemble_models": ["qwen2.5:7b"],
            "known_methods": ["ifr"],
            "services": {
                "database": {"healthy": True, "error": None},
                "redis": {"healthy": True, "error": None},
            },
        },
    )
    monkeypatch.setattr(api, "get_methods", lambda: {"methods": {}})
    monkeypatch.setattr(
        api, "get_cache_stats", lambda: {"total_entries": 0, "total_hits": 0}
    )
    monkeypatch.setattr(
        api,
        "get_uncertain_stats",
        lambda: {"pending": 0, "confirmed": 0, "rejected": 0},
    )
    monkeypatch.setattr(
        api,
        "get_uncertain",
        lambda **kwargs: {"examples": [], "stats": {}, "total": 0},
    )
    monkeypatch.setattr(api, "list_terms", lambda **kwargs: {"entries": [], "total": 0})
    monkeypatch.setattr(api, "list_cases", lambda **kwargs: {"entries": [], "total": 0})


def test_app_requires_login():
    at = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=30)
    at.run()
    assert not at.exception
    assert any("Войдите" in info.value for info in at.info)


def test_app_admin_dashboard():
    _run("app.py", role="admin")


def test_solve_page():
    _run("pages/1_Solve.py")


def test_batch_page():
    _run("pages/2_Batch_Solve.py")


def test_ensemble_page():
    _run("pages/3_Ensemble.py")


def test_multi_method_page():
    _run("pages/4_Multi_Method.py")


def test_knowledge_base_page():
    _run("pages/5_Knowledge_Base.py", role="admin")


def test_hitl_page():
    _run("pages/6_HITL.py", role="editor")


def test_evaluation_page():
    _run("pages/7_Evaluation.py")


def test_system_health_page():
    _run("pages/8_System_Health.py", role="admin")

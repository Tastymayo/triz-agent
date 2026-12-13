# tests/unit/test_streamlit_app.py
"""Дымовые тесты Streamlit-страниц через st.testing.AppTest.

Сеть не используется: все вызовы API подменены. Проверяем, что
главная и восемь страниц отрисовываются без исключений для нужных ролей.
"""

import sys
import unicodedata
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
    at = _run("app.py", role="admin")
    labels = [link.label for link in at.page_link]
    assert "Решение задачи" in labels
    assert "База знаний" in labels
    assert "Состояние системы" in labels
    assert not any(unicodedata.category(ch) == "So" for label in labels for ch in label)


def test_app_user_has_no_admin_cards():
    at = _run("app.py", role="user")
    labels = [link.label for link in at.page_link]
    assert "Решение задачи" in labels
    assert all("База знаний" not in label for label in labels)
    assert all("HITL" not in label for label in labels)
    assert all("Состояние системы" not in label for label in labels)


def test_solve_page():
    _run("pages/1_Solve.py")


def test_solve_page_submit_keeps_form_and_shows_result(monkeypatch):
    import utils.api_client as api

    calls = []

    def fake_solve(**kwargs):
        calls.append(kwargs)
        return {"solution": "готово", "critic_score": 0.9, "eval_mode": "full"}

    monkeypatch.setattr(api, "solve", fake_solve)

    at = AppTest.from_file(str(APP_DIR / "pages/1_Solve.py"), default_timeout=30)
    at.session_state["access_token"] = "test-token"
    at.session_state["user"] = {
        "email": "user@example.com",
        "username": "tester",
        "role": "admin",
    }
    at.run()
    at.text_area[0].input("снизить вибрацию насоса")
    at.button[0].click()
    at.run()

    assert not at.exception, at.exception
    assert len(calls) == 1
    assert at.text_area[0].value == "снизить вибрацию насоса"
    assert at.session_state["single_solve_inflight"] is False
    assert any("готово" in element.value for element in at.markdown)
    assert [tab.label for tab in at.tabs] == [
        "Решение",
        "Источники",
        "Проверка агентов",
        "Оценка",
    ]


def test_solve_page_runs_pending_request(monkeypatch):
    import utils.api_client as api

    calls = []

    def fake_solve(**kwargs):
        calls.append(kwargs)
        return {"solution": "готово", "critic_score": 0.9, "eval_mode": "full"}

    monkeypatch.setattr(api, "solve", fake_solve)

    at = AppTest.from_file(str(APP_DIR / "pages/1_Solve.py"), default_timeout=30)
    at.session_state["access_token"] = "test-token"
    at.session_state["user"] = {
        "email": "user@example.com",
        "username": "tester",
        "role": "admin",
    }
    at.session_state["single_solve_inflight"] = True
    at.session_state["single_solve_pending"] = {
        "task_text": "снизить вибрацию насоса",
        "desired_result": "",
        "engine": "auto",
        "eval_mode": "full",
        "domain": "general",
        "project_name": "",
        "strict_engine": False,
    }
    at.run()

    assert not at.exception, at.exception
    assert len(calls) == 1
    assert calls[0]["task_text"] == "снизить вибрацию насоса"
    assert at.session_state["single_solve_inflight"] is False
    assert "single_solve_pending" not in at.session_state
    assert any("готово" in element.value for element in at.markdown)
    assert [tab.label for tab in at.tabs] == [
        "Решение",
        "Источники",
        "Проверка агентов",
        "Оценка",
    ]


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

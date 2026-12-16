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
    monkeypatch.setattr(api, "get_history", lambda **kwargs: {"entries": []})
    monkeypatch.setattr(api, "clear_history", lambda: {"deleted": 0})
    monkeypatch.setattr(
        api,
        "get_translation_options",
        lambda: {
            "languages": {
                "auto": "Определить автоматически",
                "ru": "Русский",
                "en": "Английский",
            },
            "target_languages": {"ru": "Русский", "en": "Английский"},
            "modes": [
                {"code": "basic", "label": "Базовый"},
                {"code": "glossary", "label": "С глоссарием"},
                {"code": "hybrid", "label": "Гибридный"},
                {"code": "full", "label": "Полный"},
            ],
            "models": ["qwen2.5:7b", "llama3.1:8b"],
            "default_source": "auto",
            "default_target": "ru",
        },
    )
    monkeypatch.setattr(
        api, "get_translation_history", lambda **kwargs: {"entries": []}
    )
    monkeypatch.setattr(api, "clear_translation_history", lambda: {"deleted": 0})
    monkeypatch.setattr(
        api, "list_translation_memory", lambda **kwargs: {"entries": [], "total": 0}
    )
    monkeypatch.setattr(
        api, "list_translation_glossary", lambda **kwargs: {"entries": [], "total": 0}
    )
    monkeypatch.setattr(
        api,
        "get_translation_hitl",
        lambda **kwargs: {"examples": [], "total": 0},
    )
    monkeypatch.setattr(
        api,
        "get_translation_hitl_stats",
        lambda: {"pending": 0, "confirmed": 0, "rejected": 0},
    )
    monkeypatch.setattr(
        api,
        "get_translation_metrics",
        lambda: {
            "total_translations": 0,
            "tm_hits": 0,
            "hitl_required": 0,
            "avg_quality": None,
            "tm_entries": 0,
            "glossary_entries": 0,
            "hitl": {"pending": 0, "confirmed": 0, "rejected": 0},
            "pairs": [],
        },
    )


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
    saved = at.session_state["history::user@example.com"]
    assert saved[0]["task_text"] == "снизить вибрацию насоса"
    assert saved[0]["result"]["solution"] == "готово"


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


def test_history_is_scoped_to_current_user(monkeypatch):
    import utils.api_client as api

    entry = {
        "id": "h1",
        "task_text": "Задача A",
        "desired_result": "",
        "engine": "auto",
        "eval_mode": "full",
        "domain": "general",
        "project_name": "",
        "result": {"solution": "Ответ A"},
        "created_at": "2026-12-16T12:00:00+00:00",
    }
    monkeypatch.setattr(api, "get_history", lambda **kwargs: {"entries": [entry]})

    at = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=30)
    at.session_state["access_token"] = "token-a"
    at.session_state["user"] = {
        "user_id": "u1",
        "email": "a@example.com",
        "username": "a",
        "role": "user",
    }
    at.run()
    assert not at.exception, at.exception
    assert any("Задача A" in button.label for button in at.button)

    monkeypatch.setattr(api, "get_history", lambda **kwargs: {"entries": []})
    at.session_state["access_token"] = "token-b"
    at.session_state["user"] = {
        "user_id": "u2",
        "email": "b@example.com",
        "username": "b",
        "role": "user",
    }
    at.run()
    assert not at.exception, at.exception
    assert all("Задача A" not in button.label for button in at.button)


def test_history_entry_shows_saved_answer(monkeypatch):
    from utils.history import request_key
    from utils.methods import DOMAINS, ENGINES, EVAL_MODES

    payload = {
        "task_text": "Задача A",
        "desired_result": "",
        "engine": ENGINES[0],
        "eval_mode": EVAL_MODES[-1],
        "domain": DOMAINS[0],
    }
    at = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=30)
    at.session_state["access_token"] = "token-a"
    at.session_state["user"] = {
        "user_id": "u1",
        "email": "a@example.com",
        "username": "a",
        "role": "user",
    }
    at.session_state["home_task_text"] = payload["task_text"]
    at.session_state["home_desired_result"] = ""
    at.session_state["home_project_name"] = ""
    at.session_state["home_engine"] = payload["engine"]
    at.session_state["home_eval_mode"] = payload["eval_mode"]
    at.session_state["home_domain"] = payload["domain"]
    at.session_state["quick_result"] = {"solution": "Сохранённый ответ A"}
    at.session_state["quick_key"] = request_key(payload)
    at.run()

    assert not at.exception, at.exception
    assert any("Сохранённый ответ A" in item.value for item in at.markdown)


def test_progress_indicator_html_is_rendered():
    at = AppTest.from_string(
        "from utils.inflight import render_progress\n"
        "render_progress('Агенты работают…', 'подсказка')",
        default_timeout=30,
    )
    at.run()
    assert not at.exception, at.exception
    assert any("triz-progress" in item.value for item in at.markdown)


def test_theme_has_animated_progress_bar():
    from utils.theme import _build_css

    css = _build_css()
    assert ".triz-progress-track" in css
    assert "@keyframes triz-progress-slide" in css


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


def test_translation_page():
    _run("pages/9_Translation.py")


def test_batch_translation_page():
    _run("pages/10_Batch_Translation.py")


def test_ensemble_translation_page():
    _run("pages/11_Ensemble_Translation.py")


def test_translation_memory_page_editor():
    _run("pages/12_Translation_Memory.py", role="editor")


def test_translation_memory_page_user():
    _run("pages/12_Translation_Memory.py", role="user")


def test_translation_language_is_in_request_parameters():
    at = _run("app.py", role="user")
    sidebar_keys = {widget.key for widget in at.sidebar.selectbox}
    assert "ui_source_language" not in sidebar_keys
    assert "ui_target_language" not in sidebar_keys

    main_keys = {widget.key for widget in at.selectbox}
    assert "ui_source_language" in main_keys
    assert "ui_target_language" in main_keys

    sidebar_labels = [button.label for button in at.sidebar.button]
    assert "Перевести" not in sidebar_labels
    labels = [button.label for button in at.button]
    assert "Перевести" in labels
    assert "Перевод" not in sidebar_labels
    assert "Пакетный перевод" not in sidebar_labels
    assert "Ансамбль переводов" not in sidebar_labels
    assert "Память переводов" not in sidebar_labels
    assert "TM" in sidebar_labels
    assert "Язык перевода" not in labels


def test_translation_page_submit_shows_result(monkeypatch):
    import utils.api_client as api

    calls = []

    def fake_translate(**kwargs):
        calls.append(kwargs)
        return {
            "source_text": kwargs["text"],
            "translated_text": "Насос сильно вибрирует.",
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

    monkeypatch.setattr(api, "translate", fake_translate)

    at = AppTest.from_file(str(APP_DIR / "pages/9_Translation.py"), default_timeout=30)
    at.session_state["access_token"] = "test-token"
    at.session_state["user"] = {
        "email": "user@example.com",
        "username": "tester",
        "role": "user",
    }
    at.run()
    at.text_area[0].input("The pump vibrates strongly.")
    at.button[0].click()
    at.run()

    assert not at.exception, at.exception
    assert len(calls) == 1
    assert calls[0]["text"] == "The pump vibrates strongly."
    assert at.text_area[0].value == "The pump vibrates strongly."
    assert at.session_state["translate_single_inflight"] is False
    assert any("Насос сильно вибрирует." in item.value for item in at.markdown)
    assert [tab.label for tab in at.tabs] == ["Перевод", "Параметры", "Качество"]


def test_solve_result_translation_panel(monkeypatch):
    import utils.api_client as api

    calls = []

    def fake_translate(**kwargs):
        calls.append(kwargs)
        return {
            "source_text": kwargs["text"],
            "translated_text": "Pump vibration reduced.",
            "source_lang": "ru",
            "detected_source_lang": "ru",
            "target_lang": "en",
            "mode": "hybrid",
            "model_used": "qwen2.5:7b",
            "attempts": 1,
            "quality_score": 1.0,
            "passed": True,
            "reasons": [],
            "tm_hit": False,
            "glossary_terms_used": [],
            "hitl_required": False,
            "hitl_id": None,
            "variants": [],
        }

    monkeypatch.setattr(api, "translate", fake_translate)

    at = AppTest.from_file(str(APP_DIR / "pages/1_Solve.py"), default_timeout=30)
    at.session_state["access_token"] = "test-token"
    at.session_state["user"] = {
        "email": "user@example.com",
        "username": "tester",
        "role": "user",
    }
    at.session_state["single_result"] = {"solution": "Снизили вибрацию насоса."}
    at.session_state["ui_source_language"] = "ru"
    at.session_state["ui_target_language"] = "en"
    at.run()
    assert not at.exception, at.exception

    translate_button = next(
        button for button in at.button if button.label == "Перевести"
    )
    translate_button.click()
    at.run()

    assert not at.exception, at.exception
    assert len(calls) == 1
    assert calls[0]["text"] == "Снизили вибрацию насоса."
    assert calls[0]["source_lang"] == "ru"
    assert calls[0]["target_lang"] == "en"
    assert any("Pump vibration reduced." in item.value for item in at.markdown)
    assert [tab.label for tab in at.tabs][-3:] == ["Перевод", "Параметры", "Качество"]


def test_parameters_translate_without_result_shows_hint():
    at = _run("pages/1_Solve.py", role="user")
    translate_button = next(
        button for button in at.button if button.label == "Перевести"
    )
    translate_button.click()
    at.run()
    assert not at.exception, at.exception
    assert any("Сначала получите решение" in warning.value for warning in at.warning)


def test_parameters_translate_existing_home_result(monkeypatch):
    import utils.api_client as api

    calls = []

    def fake_translate(**kwargs):
        calls.append(kwargs)
        return {
            "source_text": kwargs["text"],
            "translated_text": "Pump vibration reduced.",
            "source_lang": "ru",
            "detected_source_lang": "ru",
            "target_lang": "en",
            "mode": "hybrid",
            "model_used": "qwen2.5:7b",
            "attempts": 1,
            "quality_score": 1.0,
            "passed": True,
            "reasons": [],
            "tm_hit": False,
            "glossary_terms_used": [],
            "hitl_required": False,
            "hitl_id": None,
            "variants": [],
        }

    monkeypatch.setattr(api, "translate", fake_translate)

    at = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=30)
    at.session_state["access_token"] = "test-token"
    at.session_state["user"] = {
        "email": "user@example.com",
        "username": "tester",
        "role": "user",
    }
    at.session_state["quick_result"] = {"solution": "Снизили вибрацию насоса."}
    at.session_state["quick_key"] = "||auto|full|general"
    at.session_state["ui_source_language"] = "ru"
    at.session_state["ui_target_language"] = "en"
    at.run()
    assert not at.exception, at.exception

    translate_button = next(
        button for button in at.button if button.label == "Перевести"
    )
    translate_button.click()
    at.run()

    assert not at.exception, at.exception
    assert len(calls) == 1
    assert calls[0]["text"] == "Снизили вибрацию насоса."
    assert calls[0]["source_lang"] == "ru"
    assert calls[0]["target_lang"] == "en"
    assert any("Pump vibration reduced." in item.value for item in at.markdown)

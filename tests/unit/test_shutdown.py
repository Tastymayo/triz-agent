# tests/unit/test_shutdown.py
"""Освобождение ресурсов worker'а по сигналам Celery."""

from backend.worker import celery_app as app_module
from backend.worker import tasks


def test_noop_when_loop_was_never_created():
    tasks.close_worker_loop()
    assert tasks._worker_loop is None

    app_module._shutdown_worker_resources()

    assert tasks._worker_loop is None


def test_clients_are_closed_before_loop(monkeypatch):
    tasks.close_worker_loop()
    tasks._get_worker_loop()
    order = []

    async def fake_close_clients():
        order.append("clients")

    def fake_close_loop():
        order.append("loop")
        tasks._worker_loop = None

    monkeypatch.setattr(app_module, "close_ollama_clients", fake_close_clients)
    monkeypatch.setattr(tasks, "close_worker_loop", fake_close_loop)

    app_module._shutdown_worker_resources()

    assert order == ["clients", "loop"]


def test_closed_loop_skips_clients(monkeypatch):
    tasks.close_worker_loop()
    loop = tasks._get_worker_loop()
    loop.close()
    order = []

    async def fake_close_clients():
        order.append("clients")

    def fake_close_loop():
        order.append("loop")
        tasks._worker_loop = None

    monkeypatch.setattr(app_module, "close_ollama_clients", fake_close_clients)
    monkeypatch.setattr(tasks, "close_worker_loop", fake_close_loop)

    app_module._shutdown_worker_resources()

    assert order == ["loop"]


def test_beat_schedule_clears_cache_daily():
    schedule = app_module.celery_app.conf.beat_schedule
    assert "clear-old-cache-daily" in schedule
    entry = schedule["clear-old-cache-daily"]
    assert entry["task"] == "backend.worker.tasks.clear_old_cache"
    assert entry["kwargs"] == {"days": 30}

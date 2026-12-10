# backend/worker/celery_app.py
"""Приложение Celery и корректное освобождение ресурсов при остановке.

Worker запускается отдельным процессом:
``celery -A backend.worker.celery_app worker``. Задачи регистрируются
через ``include``, чтобы не было циклического импорта с ``tasks``.
"""

from __future__ import annotations

import logging

from celery import Celery
from celery.signals import worker_process_shutdown, worker_shutdown

from backend.core.config import get_settings
from backend.utils.http_client import close_ollama_clients

logger = logging.getLogger(__name__)
settings = get_settings()

celery_app = Celery(
    "triz",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["backend.worker.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=30 * 60,
    task_soft_time_limit=25 * 60,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
)

# ТЗ требует ежесуточную очистку кэша; в эталонном коде расписания нет,
# поэтому добавляем его явно. Часовой пояс — UTC (см. enable_utc).
celery_app.conf.beat_schedule = {
    "clear-old-cache-daily": {
        "task": "backend.worker.tasks.clear_old_cache",
        "schedule": 60 * 60 * 24,
        "kwargs": {"days": 30},
    },
}

logger.info("Celery app configured with broker: %s", settings.REDIS_URL)


def _shutdown_worker_resources(**kwargs) -> None:
    """Закрывает httpx-клиенты и loop процесса, выполнявшего задачи.

    Сначала клиенты (они привязаны к loop'у), потом loop. Обработчик
    идемпотентен: если loop не создавался, оба блока — no-op.
    """

    from backend.worker import tasks

    loop = tasks._worker_loop
    if loop is not None and not loop.is_closed():
        try:
            loop.run_until_complete(close_ollama_clients())
        except Exception as exc:  # noqa: BLE001 - shutdown не должен падать
            logger.warning("Failed to close httpx clients on shutdown: %s", exc)

    try:
        tasks.close_worker_loop()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to close worker event loop: %s", exc)


worker_process_shutdown.connect(_shutdown_worker_resources)
worker_shutdown.connect(_shutdown_worker_resources)


if __name__ == "__main__":
    celery_app.start()

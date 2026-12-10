# backend/worker/enqueue.py
"""Best-effort постановка фоновых задач из web-процесса.

Импорт ``tasks`` — ленивый: ``tasks`` импортирует пайплайн, который
импортирует HITL, а HITL вызывает эту функцию. Ленивый импорт рвёт
цикл и позволяет тестам подменять брокер без запуска Celery.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def enqueue_knowledge_reindex() -> bool:
    """Ставит полную переиндексацию знаний в очередь worker'а.

    Ошибка брокера не должна ломать пользовательский запрос: HITL уже
    сохранил кейс, переиндексация — вспомогательный шаг. Возвращает
    ``True``, если задача поставлена.
    """

    try:
        from backend.worker.tasks import index_knowledge

        index_knowledge.delay()
        logger.info("Knowledge reindex enqueued")
        return True
    except Exception as exc:  # noqa: BLE001 - очередь не должна ронять HITL
        logger.warning("Failed to enqueue knowledge reindex: %s", exc)
        return False

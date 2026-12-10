# tests/unit/test_worker_loop.py
"""Постоянный event loop worker'а."""

from backend.worker import tasks


def test_reuses_the_same_loop():
    tasks.close_worker_loop()
    try:
        loop1 = tasks._get_worker_loop()
        loop2 = tasks._get_worker_loop()
        assert loop1 is loop2
        assert not loop1.is_closed()
    finally:
        tasks.close_worker_loop()


def test_new_loop_after_close():
    tasks.close_worker_loop()
    try:
        loop1 = tasks._get_worker_loop()
        tasks.close_worker_loop()
        assert tasks._worker_loop is None

        loop2 = tasks._get_worker_loop()
        assert loop2 is not loop1
        assert not loop2.is_closed()
    finally:
        tasks.close_worker_loop()


def test_close_is_idempotent():
    tasks.close_worker_loop()
    tasks.close_worker_loop()
    assert tasks._worker_loop is None

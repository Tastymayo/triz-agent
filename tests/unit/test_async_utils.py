# tests/unit/test_async_utils.py
"""Юнит-тесты декоратора retry."""

import pytest

from backend.utils.async_utils import retry


class TestRetry:
    async def test_returns_result_on_first_try(self):
        calls: list[int] = []

        @retry(max_attempts=3, delay=0)
        async def func(value: int) -> int:
            calls.append(value)
            return value * 2

        assert await func(3) == 6
        assert calls == [3]

    async def test_retries_transient_failures(self):
        attempts = {"count": 0}

        @retry(max_attempts=3, delay=0)
        async def func() -> str:
            attempts["count"] += 1
            if attempts["count"] < 3:
                raise RuntimeError("transient")
            return "ok"

        assert await func() == "ok"
        assert attempts["count"] == 3

    async def test_raises_after_max_attempts(self):
        attempts = {"count": 0}

        @retry(max_attempts=2, delay=0)
        async def func() -> str:
            attempts["count"] += 1
            raise ValueError("always fails")

        with pytest.raises(ValueError, match="always fails"):
            await func()
        assert attempts["count"] == 2

    def test_rejects_invalid_max_attempts(self):
        with pytest.raises(ValueError, match="max_attempts"):
            retry(max_attempts=0)

    def test_preserves_function_metadata(self):
        @retry(max_attempts=1, delay=0)
        async def my_function() -> None: ...

        assert my_function.__name__ == "my_function"

    async def test_passes_arguments_and_kwargs(self):
        @retry(max_attempts=1, delay=0)
        async def func(a: int, b: int = 0) -> int:
            return a + b

        assert await func(1, b=2) == 3

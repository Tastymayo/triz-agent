# tests/unit/test_security.py
"""
Юнит-тесты backend.utils.security: bcrypt-хеши и JWT.

Postgres и FastAPI здесь не нужны — проверяется чистая криптография.
"""

import importlib
import os
import time
from datetime import timedelta
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from backend.core.config import get_settings
from backend.utils import security
from backend.utils.security import (
    create_access_token,
    decode_token,
    get_password_hash,
    verify_password,
)


class TestPasswordHashing:
    def test_hash_starts_with_bcrypt_prefix(self):
        h = get_password_hash("MyPass123")
        assert h.startswith("$2b$")

    def test_hash_does_not_contain_plain_password(self):
        h = get_password_hash("MyPass123")
        assert "MyPass123" not in h

    def test_verify_correct_password(self):
        h = get_password_hash("MyPass123")
        assert verify_password("MyPass123", h) is True

    def test_verify_wrong_password(self):
        h = get_password_hash("MyPass123")
        assert verify_password("WrongPass123", h) is False

    def test_verify_unknown_hash_returns_false(self):
        assert verify_password("MyPass123", "$2b$12$notarealhash") is False

    def test_verify_damaged_hash_returns_false(self):
        assert verify_password("MyPass123", "definitely-not-a-hash") is False

    def test_73_bytes_rejected(self):
        with pytest.raises(ValueError):
            get_password_hash("A" * 73)

    def test_72_bytes_accepted(self):
        assert get_password_hash("A" * 72).startswith("$2b$")

    def test_cyrillic_36_chars_is_72_bytes(self):
        # 36 кириллических символов × 2 байта = ровно 72 байта.
        assert get_password_hash("Я" * 36).startswith("$2b$")

    def test_cyrillic_37_chars_is_74_bytes(self):
        with pytest.raises(ValueError):
            get_password_hash("Я" * 37)

    def test_same_password_gives_different_hashes(self):
        first = get_password_hash("MyPass123")
        second = get_password_hash("MyPass123")
        assert first != second
        assert verify_password("MyPass123", first)
        assert verify_password("MyPass123", second)


class TestJwt:
    def test_token_has_three_parts(self):
        token = create_access_token({"sub": "x", "role": "user"})
        assert token.count(".") == 2

    def test_decode_returns_claims(self):
        token = create_access_token({"sub": "x", "role": "user"})
        payload = decode_token(token)
        assert payload["sub"] == "x"
        assert payload["role"] == "user"
        assert "iat" in payload
        assert "exp" in payload

    def test_expired_token_rejected(self):
        token = create_access_token(
            {"sub": "x"}, expires_delta=timedelta(seconds=1)
        )
        time.sleep(2)
        with pytest.raises(HTTPException) as exc:
            decode_token(token)
        assert exc.value.status_code == 401

    def test_non_scalar_claim_rejected(self):
        with pytest.raises(TypeError):
            create_access_token({"sub": ["list"]})

    def test_invalid_token_string_rejected(self):
        with pytest.raises(HTTPException) as exc:
            decode_token("not.a.jwt")
        assert exc.value.status_code == 401

    def test_token_signed_with_other_secret_rejected(self):
        """
        Module-level SECRET_KEY читается при импорте, поэтому для проверки
        другого секрета модуль нужно перезагрузить (importlib.reload) и
        сбросить кеш настроек. monkeypatch.setenv сам по себе не сработает.
        """
        token = create_access_token({"sub": "x"})

        try:
            get_settings.cache_clear()
            with patch.dict(
                os.environ,
                {"JWT_SECRET_KEY": "another-secret-value-for-tests-only-0123456789"},
            ):
                importlib.reload(security)
                with pytest.raises(HTTPException) as exc:
                    security.decode_token(token)
                assert exc.value.status_code == 401
        finally:
            get_settings.cache_clear()
            importlib.reload(security)

        # После перезагрузки модуль снова подписывает исходным секретом.
        assert security.decode_token(token)["sub"] == "x"

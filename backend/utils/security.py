# backend/utils/security.py
"""
Криптография проекта ТРИЗ-Агент: хеширование паролей и JWT.

Всё, что связано с паролями и токенами, собрано здесь. Роуты и
зависимости не знают, что пароль хранится в bcrypt, а токен подписан
HS256 — если завтра сменится алгоритм, правится только этот файл.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import bcrypt
import jwt
from fastapi import HTTPException

from backend.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

SECRET_KEY = settings.JWT_SECRET_KEY
ALGORITHM = settings.JWT_ALGORITHM
ACCESS_TOKEN_EXPIRE_MINUTES = settings.JWT_EXPIRATION_MINUTES

_BCRYPT_MAX_BYTES = 72
# JWT-claim по RFC 7519 должен быть скалярным: str/int/bool.
_CLAIM_TYPES = (str, int, bool)


def _encode_password(password: str) -> bytes:
    """
    Кодирует пароль в UTF-8 и проверяет лимит bcrypt в 72 байта.

    Проверка именно в байтах, а не в символах: кириллица занимает
    2 байта на символ, эмодзи — 4. Иначе bcrypt молча обрежет пароль
    и два разных пароля с одинаковыми первыми 72 байтами дадут один хеш.
    """
    encoded = password.encode("utf-8")
    if len(encoded) > _BCRYPT_MAX_BYTES:
        raise ValueError(
            f"Password exceeds {_BCRYPT_MAX_BYTES} bytes when UTF-8 encoded"
        )
    return encoded


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Проверяет пароль против bcrypt-хеша. Никогда не бросает наружу."""
    try:
        return bcrypt.checkpw(
            _encode_password(plain_password),
            hashed_password.encode("utf-8"),
        )
    except (ValueError, TypeError) as e:
        logger.warning("Password verification failed: %s", e)
        return False


def get_password_hash(password: str) -> str:
    """Возвращает bcrypt-хеш пароля в виде строки для хранения в БД."""
    hashed = bcrypt.hashpw(_encode_password(password), bcrypt.gensalt())
    return hashed.decode("utf-8")


def create_access_token(
    data: Dict[str, Any],
    expires_delta: Optional[timedelta] = None,
) -> str:
    """
    Выпускает JWT с переданными claims и обязательным ``exp``.

    ``exp`` выставляется всегда: если оставить его на усмотрение
    вызывающего кода, забытый ``exp`` даст вечный токен.
    """
    to_encode = dict(data)

    for key, value in to_encode.items():
        if not isinstance(value, _CLAIM_TYPES):
            raise TypeError(
                f"JWT claim '{key}' has unsupported type "
                f"{type(value).__name__}; expected str, int or bool"
            )

    now = datetime.now(timezone.utc)
    to_encode.setdefault("iat", now)
    to_encode["exp"] = now + (
        expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )

    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> Dict[str, Any]:
    """
    Проверяет подпись и срок действия JWT.

    ``algorithms=[ALGORITHM]`` (список, а не строка) защищает от
    algorithm confusion: токен с ``{"alg": "none"}`` не пройдёт.
    """
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        logger.warning("JWT token expired")
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        logger.warning("JWT decode failed")
        raise HTTPException(status_code=401, detail="Invalid token")

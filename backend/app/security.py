"""Пароли, JWT кабинета и ключи для подключения ассистента."""

import hashlib
import hmac
import secrets
import time

import jwt
from fastapi import Header

from app import db
from app.config import settings
from app.errors import unauthorized


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
    except ValueError:
        return False
    actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(actual.hex(), digest)


def issue_jwt(user_id: int) -> str:
    now = int(time.time())
    payload = {"sub": str(user_id), "iat": now, "exp": now + settings.jwt_expires_seconds}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def new_api_token() -> tuple[str, str]:
    """Ключ целиком (показывается один раз) и его хеш для базы."""
    token = "msmm_" + secrets.token_hex(16)
    return token, hashlib.sha256(token.encode()).hexdigest()


async def current_user_id(authorization: str = Header(default="")) -> int:
    """Зависимость FastAPI: id пользователя из заголовка Authorization: Bearer <JWT>."""
    if not authorization.startswith("Bearer "):
        raise unauthorized()
    try:
        payload = jwt.decode(authorization[7:], settings.jwt_secret, algorithms=["HS256"])
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauthorized()
    exists = await db.pool().fetchval("SELECT 1 FROM users WHERE id = $1", user_id)
    if not exists:
        raise unauthorized()
    return user_id

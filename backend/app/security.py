import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash
from starlette.concurrency import run_in_threadpool

from app.config import settings

JWT_ALGORITHM = "HS256"
API_TOKEN_PREFIX = "msmm_"

_password_hash = PasswordHash.recommended()


async def hash_password(password: str) -> str:
    return await run_in_threadpool(_password_hash.hash, password)


async def verify_password(password: str, password_hash: str) -> bool:
    return await run_in_threadpool(_password_hash.verify, password, password_hash)


def create_access_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(seconds=settings.jwt_expires_seconds),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> int | None:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[JWT_ALGORITHM])
        return int(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
        return None


# --- ключи доступа для MCP ---


def generate_api_token() -> str:
    # secrets, а не random: случайность из ОС, непредсказуемая. 16 байт = 128 бит, перебором не подобрать.
    # Префикс как в примере контракта: по нему видно, что это ключ нашего сервиса.
    return API_TOKEN_PREFIX + secrets.token_hex(16)


def hash_api_token(token: str) -> str:
    # SHA-256, а не Argon2: ключ случайный (перебор не грозит), а искать его в базе нужно по хешу,
    # значит, один и тот же ключ должен всегда давать один и тот же хеш.
    return hashlib.sha256(token.encode()).hexdigest()

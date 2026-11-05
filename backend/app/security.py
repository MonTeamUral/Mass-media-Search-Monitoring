import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash
from starlette.concurrency import run_in_threadpool

from app.config import settings

JWT_ALGORITHM = "HS256"
API_TOKEN_PREFIX = "msmm_"

_password_hash = PasswordHash.recommended()

# Пароли из тестового стенда (ветка live-demo) хешировались scrypt в виде scrypt$соль$хеш.
# Такие пароли проверяются по-старому, а при входе хеш заменяется на Argon2 (auth.login).
LEGACY_SCRYPT_PREFIX = "scrypt$"


async def hash_password(password: str) -> str:
    return await run_in_threadpool(_password_hash.hash, password)


async def verify_password(password: str, password_hash: str) -> bool:
    if is_legacy_hash(password_hash):
        return await run_in_threadpool(_verify_legacy_scrypt, password, password_hash)
    return await run_in_threadpool(_password_hash.verify, password, password_hash)


def is_legacy_hash(password_hash: str) -> bool:
    return password_hash.startswith(LEGACY_SCRYPT_PREFIX)


def _verify_legacy_scrypt(password: str, password_hash: str) -> bool:
    try:
        _, salt, digest = password_hash.split("$")
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    except ValueError:
        return False
    return hmac.compare_digest(actual.hex(), digest)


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

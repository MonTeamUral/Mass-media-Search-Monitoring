import re

import asyncpg
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app import db
from app.config import settings
from app.errors import ApiError, unauthorized
from app.security import check_password, current_user_id, hash_password, issue_jwt

router = APIRouter(prefix="/api", tags=["auth"])

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class Credentials(BaseModel):
    email: str = ""
    password: str = ""


def public_user(row) -> dict:
    return {"id": row["id"], "email": row["email"], "created_at": row["created_at"].isoformat()}


def session(row) -> dict:
    return {
        "access_token": issue_jwt(row["id"]),
        "token_type": "bearer",
        "expires_in": settings.jwt_expires_seconds,
        "user": public_user(row),
    }


def checked(body: Credentials) -> tuple[str, str]:
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise ApiError(422, "validation_error", "Проверьте адрес почты: в нём должны быть @ и домен.", "email")
    if not 8 <= len(body.password) <= 128:
        raise ApiError(422, "validation_error", "Пароль должен быть не короче 8 символов.", "password")
    return email, body.password


@router.post("/auth/register", status_code=201)
async def register(body: Credentials) -> dict:
    email, password = checked(body)
    try:
        row = await db.pool().fetchrow(
            "INSERT INTO users (email, password_hash) VALUES ($1, $2) RETURNING id, email, created_at",
            email,
            hash_password(password),
        )
    except asyncpg.UniqueViolationError:
        raise ApiError(409, "email_taken", "Эта почта уже зарегистрирована. Войдите с ней или укажите другую.", "email")
    return session(row)


@router.post("/auth/login")
async def login(body: Credentials) -> dict:
    row = await db.pool().fetchrow(
        "SELECT id, email, created_at, password_hash FROM users WHERE lower(email) = $1",
        body.email.strip().lower(),
    )
    if row is None or not check_password(body.password, row["password_hash"]):
        raise ApiError(401, "invalid_credentials", "Неверная почта или пароль. Проверьте раскладку и попробуйте ещё раз.")
    return session(row)


@router.get("/me")
async def me(user_id: int = Depends(current_user_id)) -> dict:
    row = await db.pool().fetchrow("SELECT id, email, created_at FROM users WHERE id = $1", user_id)
    if row is None:
        raise unauthorized()
    return public_user(row)

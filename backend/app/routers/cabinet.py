"""Отрасли, фокус аналитика, ключи для ассистента и состояние базы."""

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from app import db
from app.embeddings import embed
from app.errors import ApiError, not_found
from app.security import current_user_id, new_api_token

router = APIRouter(prefix="/api")


def iso(value) -> str | None:
    return value.isoformat() if value else None


@router.get("/industries", tags=["focus"])
async def industries() -> list[dict]:
    rows = await db.pool().fetch("SELECT code, name FROM industries ORDER BY name")
    return [dict(row) for row in rows]


@router.get("/focus", tags=["focus"])
async def get_focus(user_id: int = Depends(current_user_id)) -> dict:
    row = await db.pool().fetchrow(
        "SELECT industry_code, task_text, updated_at FROM user_config WHERE user_id = $1", user_id
    )
    if row is None:
        return {"industry_code": None, "task_text": "", "updated_at": None}
    return {"industry_code": row["industry_code"], "task_text": row["task_text"], "updated_at": iso(row["updated_at"])}


class FocusUpdate(BaseModel):
    industry_code: str | None = None
    task_text: str = ""


@router.put("/focus", tags=["focus"])
async def put_focus(body: FocusUpdate, user_id: int = Depends(current_user_id)) -> dict:
    task = body.task_text.strip()
    if len(task) > 2000:
        raise ApiError(422, "validation_error", "Задача слишком длинная: не больше 2000 символов.", "task_text")
    if body.industry_code is not None:
        exists = await db.pool().fetchval("SELECT 1 FROM industries WHERE code = $1", body.industry_code)
        if not exists:
            raise ApiError(422, "unknown_industry",
                           "Такой отрасли нет в списке. Обновите страницу и выберите отрасль заново.", "industry_code")

    # вектор задачи нужен поиску; если embedder недоступен, фокус всё равно сохраняется
    vector = await embed(task) if task else None
    row = await db.pool().fetchrow(
        """
        INSERT INTO user_config (user_id, industry_code, task_text, task_embedding, updated_at)
        VALUES ($1, $2, $3, $4::text::vector, now())
        ON CONFLICT (user_id) DO UPDATE
        SET industry_code = EXCLUDED.industry_code, task_text = EXCLUDED.task_text,
            task_embedding = EXCLUDED.task_embedding, updated_at = now()
        RETURNING industry_code, task_text, updated_at
        """,
        user_id,
        body.industry_code,
        task,
        db.vector_literal(vector) if vector else None,
    )
    return {"industry_code": row["industry_code"], "task_text": row["task_text"], "updated_at": iso(row["updated_at"])}


def public_token(row) -> dict:
    return {"id": row["id"], "name": row["name"], "created_at": iso(row["created_at"]),
            "last_used_at": iso(row["last_used_at"])}


@router.get("/tokens", tags=["tokens"])
async def list_tokens(user_id: int = Depends(current_user_id)) -> list[dict]:
    rows = await db.pool().fetch(
        """
        SELECT id, name, created_at, last_used_at FROM api_tokens
        WHERE user_id = $1 AND revoked_at IS NULL ORDER BY created_at DESC
        """,
        user_id,
    )
    return [public_token(row) for row in rows]


class TokenCreate(BaseModel):
    name: str = ""


@router.post("/tokens", status_code=201, tags=["tokens"])
async def create_token(body: TokenCreate, user_id: int = Depends(current_user_id)) -> dict:
    name = body.name.strip()
    if not 1 <= len(name) <= 100:
        raise ApiError(422, "validation_error",
                       "Назовите ключ: от 1 до 100 символов, например «Рабочий ноутбук».", "name")
    token, token_hash = new_api_token()
    row = await db.pool().fetchrow(
        """
        INSERT INTO api_tokens (user_id, name, token_hash) VALUES ($1, $2, $3)
        RETURNING id, name, created_at, last_used_at
        """,
        user_id,
        name,
        token_hash,
    )
    return {**public_token(row), "token": token}


@router.delete("/tokens/{token_id}", status_code=204, tags=["tokens"])
async def revoke_token(token_id: int, user_id: int = Depends(current_user_id)) -> Response:
    revoked = await db.pool().fetchval(
        """
        UPDATE api_tokens SET revoked_at = now()
        WHERE id = $1 AND user_id = $2 AND revoked_at IS NULL RETURNING id
        """,
        token_id,
        user_id,
    )
    if revoked is None:
        raise not_found("Ключ не найден: возможно, его уже отозвали. Обновите страницу.")
    return Response(status_code=204)


@router.get("/stats", tags=["system"])
async def stats(_: int = Depends(current_user_id)) -> dict:
    pool = db.pool()
    by_status = {row["status"]: row["count"] for row in await pool.fetch(
        "SELECT status, count(*) AS count FROM news GROUP BY status")}
    row = await pool.fetchrow(
        """
        SELECT (SELECT count(*) FROM sources WHERE enabled) AS sources_enabled,
               (SELECT max(collected_at) FROM news) AS last_collected_at,
               (SELECT max(indexed_at) FROM news) AS last_indexed_at
        """
    )
    statuses = ["new", "processing", "indexed", "skipped", "failed"]
    return {
        "news_total": sum(by_status.values()),
        "news_by_status": {status: by_status.get(status, 0) for status in statuses},
        "sources_enabled": row["sources_enabled"],
        "last_collected_at": iso(row["last_collected_at"]),
        "last_indexed_at": iso(row["last_indexed_at"]),
    }

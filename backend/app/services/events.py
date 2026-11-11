"""Журнал действий пользователей (user_events) для аналитики администратора.

Что пишется:
- каждый запрос к /api (кроме справочников и служебных): кто, откуда, какой адрес, отбор, код ответа, время;
- открытые страницы и действия в кабинете (POST /api/events);
- вызовы инструментов MCP.
Запись не мешает ответу: событие уходит в базу отдельной задачей, а ошибка записи только попадает в лог.
"""

import asyncio
import json
import logging
import time
from urllib.parse import parse_qsl
from typing import Any

from sqlalchemy import text

from app.config import settings
from app.db import SessionLocal
from app.security import API_TOKEN_PREFIX, decode_access_token, hash_api_token

logger = logging.getLogger(__name__)

CLIENTS = {"web", "bot", "mcp", "api"}
MAX_TEXT = 500
MAX_KEYS = 30
# Запросы, которые не пишутся: служебные и справочники, их кабинет запрашивает на каждой странице
SKIP = {
    "/api/health", "/api/events", "/api/regions", "/api/industries", "/api/me", "/api/telegram",
    "/api/auth/registration", "/api/queries/spheres", "/api/openapi.json", "/api/docs",
    # сама аналитика: иначе просмотры администратора забивают частые обращения
    "/api/admin/overview", "/api/admin/users", "/api/admin/events",
}
# параметры запроса, которые для аналитики ничего не говорят
SKIP_PARAMS = {"utc_offset"}
KEY_CACHE_SEC = 300

_tasks: set[asyncio.Task] = set()
# ключ доступа → (id пользователя, когда проверен): чтобы не искать ключ в базе на каждый запрос бота
_keys: dict[str, tuple[int | None, float]] = {}


def clip(value: Any) -> Any:
    """Подробности события без лишнего: длинный текст обрезается, большие словари и списки – тоже."""
    if isinstance(value, str):
        return value[:MAX_TEXT]
    if isinstance(value, dict):
        return {str(key)[:50]: clip(item) for key, item in list(value.items())[:MAX_KEYS]}
    if isinstance(value, (list, tuple)):
        return [clip(item) for item in list(value)[:MAX_KEYS]]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:MAX_TEXT]


async def user_id_by_key(token: str) -> int | None:
    cached = _keys.get(token)
    if cached and time.monotonic() - cached[1] < KEY_CACHE_SEC:
        return cached[0]
    async with SessionLocal() as db:
        user_id = await db.scalar(
            text("SELECT user_id FROM api_tokens WHERE token_hash = :hash AND revoked_at IS NULL"),
            {"hash": hash_api_token(token)},
        )
    _keys[token] = (user_id, time.monotonic())
    return user_id


async def identify(authorization: str | None) -> tuple[int | None, bool]:
    """Пользователь по заголовку Authorization и признак, что это ключ доступа, а не вход кабинета."""
    scheme, _, token = (authorization or "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return None, False
    if token.startswith(API_TOKEN_PREFIX):
        return await user_id_by_key(token), True
    return decode_access_token(token), False


def client_of(header: str | None, by_key: bool, path: str) -> str:
    header = (header or "").strip().lower()
    if header in CLIENTS:
        return header
    if path.startswith("/mcp"):
        return "mcp"
    return "api" if by_key or not header else "web"


async def write(event: dict[str, Any]) -> None:
    try:
        async with SessionLocal() as db:
            await db.execute(
                text("""
                    INSERT INTO user_events (user_id, client, visitor, kind, name, status, duration_ms, details, ip,
                                             user_agent)
                    VALUES (:user_id, :client, :visitor, :kind, :name, :status, :duration_ms,
                            CAST(:details AS jsonb), :ip, :user_agent)
                """),
                {
                    "user_id": event.get("user_id"), "client": event.get("client") or "api",
                    "visitor": (event.get("visitor") or None) and str(event["visitor"])[:64],
                    "kind": event["kind"], "name": str(event["name"])[:200], "status": event.get("status"),
                    "duration_ms": event.get("duration_ms"),
                    "details": json.dumps(clip(event.get("details") or {}), ensure_ascii=False),
                    "ip": event.get("ip"), "user_agent": (event.get("user_agent") or "")[:300] or None,
                },
            )
            await db.commit()
    except Exception:
        logger.exception("Журнал действий: не удалось записать событие %s", event.get("name"))


def schedule(event: dict[str, Any]) -> None:
    """Записать событие в фоне, не задерживая ответ."""
    task = asyncio.create_task(write(event))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def tool(user_id: int, name: str, details: dict[str, Any]) -> None:
    """Вызов инструмента MCP."""
    schedule({"user_id": user_id, "client": "mcp", "kind": "tool", "name": name, "details": details})


def headers_of(scope: dict) -> dict[str, str]:
    return {key.decode("latin-1"): value.decode("latin-1") for key, value in scope.get("headers", [])}


def ip_of(scope: dict, headers: dict[str, str]) -> str | None:
    # за Caddy адрес посетителя – в X-Forwarded-For, первым
    forwarded = headers.get("x-forwarded-for", "").split(",")[0].strip()
    if forwarded:
        return forwarded[:64]
    client = scope.get("client")
    return client[0] if client else None


class EventsMiddleware:
    """Пишет в журнал каждый запрос к /api: адрес по шаблону маршрута, отбор, код ответа, время, кто и откуда.

    Обработчик может добавить подробности в request.state.event (вопрос ассистенту, почта при неудачном входе)
    и указать пользователя в request.state.user_id (вход и регистрация).
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api/") or path in SKIP or not settings.events_enabled:
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = {"code": 500}

        async def send_status(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        scope.setdefault("state", {})
        try:
            await self.app(scope, receive, send_status)
        finally:
            try:
                await self._record(scope, status["code"], started)
            except Exception:
                logger.exception("Журнал действий: не удалось разобрать запрос %s", path)

    async def _record(self, scope, status: int, started: float) -> None:
        headers = headers_of(scope)
        state = scope.get("state") or {}
        user_id, by_key = await identify(headers.get("authorization"))
        route = scope.get("route")
        name = f"{scope.get('method', 'GET')} {getattr(route, 'path', None) or scope['path']}"
        params: dict[str, Any] = {}
        for key, value in _query_items(scope):
            if key in SKIP_PARAMS:
                continue
            params.setdefault(key, []).append(value)
        details = {key: values[0] if len(values) == 1 else values for key, values in params.items()}
        details.update(scope.get("path_params") or {})
        details.update(state.get("event") or {})
        schedule({
            "user_id": state.get("user_id") or user_id,
            "client": client_of(headers.get("x-client"), by_key, scope["path"]),
            "visitor": headers.get("x-visitor"),
            "kind": "request", "name": name, "status": status,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "details": details, "ip": ip_of(scope, headers), "user_agent": headers.get("user-agent"),
        })


def _query_items(scope: dict) -> list[tuple[str, str]]:
    return parse_qsl(scope.get("query_string", b"").decode("latin-1"), keep_blank_values=False)


async def cleanup(days: int) -> int:
    """Удалить события старше days дней."""
    async with SessionLocal() as db:
        result = await db.execute(text("DELETE FROM user_events WHERE created_at < now() - make_interval(days => :days)"),
                                  {"days": days})
        await db.commit()
        return result.rowcount or 0

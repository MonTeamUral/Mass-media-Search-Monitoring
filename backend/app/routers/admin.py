"""Журнал действий: события кабинета (открытые страницы, действия) и аналитика для администратора.

Запросы к API пишет в журнал EventsMiddleware (app/services/events.py) сам. Кабинет дополнительно присылает
открытые страницы и действия, которых не видно по запросам (скачанная PDF-сводка). Аналитика – только
администраторам (ADMIN_EMAILS).
"""

import time
from collections import deque
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, status

from app.db import DbSession
from app.deps import AdminUser
from app.errors import InvalidPeriodError, TooManyRequestsError, responses
from app.schemas import AdminEventPage, AdminOverview, AdminUser as AdminUserSchema, TrackEvent
from app.services import analytics, events

router = APIRouter(prefix="/api", tags=["admin"])

DEFAULT_DAYS = 30
# событий кабинета в минуту с одного адреса: больше – похоже на мусор, а не на человека
EVENTS_PER_MINUTE = 120
_recent: dict[str, deque[float]] = {}

UtcOffset = Annotated[int, Query(ge=-720, le=840, description="Часовой пояс администратора, минуты от UTC")]


def period(date_from: date | None, date_to: date | None, utc_offset: int) -> tuple[date, date]:
    today = datetime.now(timezone(timedelta(minutes=utc_offset))).date()
    date_to = date_to or today
    date_from = date_from or date_to - timedelta(days=DEFAULT_DAYS - 1)
    if date_from > date_to:
        raise InvalidPeriodError()
    return date_from, date_to


def too_often(key: str) -> bool:
    now = time.monotonic()
    hits = _recent.setdefault(key, deque())
    while hits and now - hits[0] > 60:
        hits.popleft()
    if len(hits) >= EVENTS_PER_MINUTE:
        return True
    hits.append(now)
    return False


@router.post(
    "/events",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Событие кабинета",
    description="Открытая страница или действие в кабинете – в журнал действий. Работает и без входа. "
    "Не больше 120 событий в минуту с одного адреса.",
    responses=responses(422, 429),
)
async def track(body: TrackEvent, request: Request):
    headers = events.headers_of(request.scope)
    ip = events.ip_of(request.scope, headers)
    if too_often(ip or "?"):
        raise TooManyRequestsError("Слишком много событий подряд.")
    user_id, by_key = await events.identify(headers.get("authorization"))
    events.schedule({
        "user_id": user_id, "client": events.client_of(headers.get("x-client") or "web", by_key, "/api/events"),
        "visitor": headers.get("x-visitor"), "kind": body.kind, "name": body.name, "details": body.details,
        "ip": ip, "user_agent": headers.get("user-agent"),
    })


@router.get(
    "/admin/overview",
    response_model=AdminOverview,
    summary="Аналитика: обзор",
    description="Сколько пользуются и чем: итоги и дни периода, клиенты, страницы, действия, поиски, частые запросы "
    "к API, ошибки и последние вопросы ассистенту. Без дат – последние 30 дней.",
    responses=responses(401, 403, 422),
)
async def admin_overview(admin: AdminUser, db: DbSession, date_from: date | None = None,
                         date_to: date | None = None, utc_offset: UtcOffset = 180):
    start, end = period(date_from, date_to, utc_offset)
    return await analytics.overview(db, start, end, utc_offset)


@router.get(
    "/admin/users",
    response_model=list[AdminUserSchema],
    summary="Аналитика: пользователи",
    description="Все пользователи: когда зарегистрировались, когда были последний раз и что делали за период.",
    responses=responses(401, 403, 422),
)
async def admin_users(admin: AdminUser, db: DbSession, date_from: date | None = None, date_to: date | None = None,
                      utc_offset: UtcOffset = 180):
    start, end = period(date_from, date_to, utc_offset)
    return await analytics.users(db, start, end, utc_offset)


@router.get(
    "/admin/events",
    response_model=AdminEventPage,
    summary="Аналитика: журнал действий",
    description="События по отбору, новые сверху.",
    responses=responses(401, 403, 422),
)
async def admin_events(
    admin: AdminUser,
    db: DbSession,
    date_from: date | None = None,
    date_to: date | None = None,
    utc_offset: UtcOffset = 180,
    user_id: int | None = None,
    client: Literal["web", "bot", "mcp", "api"] | None = None,
    kind: Literal["request", "page", "action", "tool"] | None = None,
    name: Annotated[str, Query(max_length=200, description="Часть адреса или названия события")] = "",
    errors: Annotated[bool, Query(description="Только ответы с ошибкой (4xx и 5xx)")] = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    start, end = period(date_from, date_to, utc_offset)
    return await analytics.events_page(db, start, end, utc_offset, user_id, client, kind, name, errors, limit, offset)

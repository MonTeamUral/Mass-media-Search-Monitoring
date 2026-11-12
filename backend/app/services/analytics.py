"""Аналитика для администратора по журналу действий (user_events): сколько пользуются, кто, что делает."""

import json
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

TOP = 15
QUESTIONS = 30
# что считать чем: вопрос ассистенту, поиск, скачанная сводка
QUESTION = "POST /api/assistant/chat"
SEARCH = "(e.name = 'GET /api/search' OR (e.name = 'GET /api/news' AND coalesce(e.details->>'q', '') <> ''))"


def bounds(date_from: date, date_to: date, utc_offset: int) -> dict[str, datetime]:
    """Границы периода в UTC: дни – по часовому поясу администратора."""
    tz = timezone(timedelta(minutes=utc_offset))
    start = datetime.combine(date_from, time.min, tz)
    end = datetime.combine(date_to + timedelta(days=1), time.min, tz)
    return {"start": start, "end": end, "offset": timedelta(minutes=utc_offset)}


PERIOD = "e.created_at >= :start AND e.created_at < :end"


async def rows(db: AsyncSession, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    return [dict(row._mapping) for row in await db.execute(text(sql), params)]


async def counts(db: AsyncSession, where: str, params: dict[str, Any], name: str = "e.name") -> list[dict[str, Any]]:
    return await rows(db, f"""
        SELECT {name} AS name, count(*)::int AS count, count(DISTINCT e.user_id)::int AS users
        FROM user_events e WHERE {PERIOD} AND {where}
        GROUP BY 1 ORDER BY count DESC, name LIMIT {TOP}
    """, params)


async def overview(db: AsyncSession, date_from: date, date_to: date, utc_offset: int) -> dict[str, Any]:
    p = bounds(date_from, date_to, utc_offset)
    totals = (await rows(db, f"""
        SELECT
            (SELECT count(*) FROM users)::int AS users_total,
            (SELECT count(*) FROM users WHERE created_at >= :start AND created_at < :end)::int AS users_new,
            count(DISTINCT e.user_id)::int AS active_users,
            count(DISTINCT coalesce(e.user_id::text, e.visitor)) FILTER (WHERE e.client = 'web')::int AS visitors,
            count(*) FILTER (WHERE e.kind = 'page')::int AS page_views,
            count(*) FILTER (WHERE e.name = '{QUESTION}' AND e.status = 200)::int AS questions,
            count(*) FILTER (WHERE {SEARCH})::int AS searches,
            count(*) FILTER (WHERE e.kind = 'action' AND e.name = 'pdf_download')::int AS downloads,
            count(DISTINCT e.user_id) FILTER (WHERE e.client = 'bot')::int AS bot_users,
            count(*) FILTER (WHERE e.kind = 'tool')::int AS mcp_calls,
            count(*) FILTER (WHERE e.status >= 500)::int AS errors
        FROM user_events e WHERE {PERIOD}
    """, p))[0]
    days = await rows(db, f"""
        SELECT d::date AS date,
               count(DISTINCT e.user_id)::int AS active_users,
               count(DISTINCT coalesce(e.user_id::text, e.visitor)) FILTER (WHERE e.client = 'web')::int AS visitors,
               count(e.id) FILTER (WHERE e.kind = 'page')::int AS page_views,
               count(e.id) FILTER (WHERE e.name = '{QUESTION}' AND e.status = 200)::int AS questions,
               count(e.id) FILTER (WHERE e.kind = 'request')::int AS requests
        FROM generate_series(CAST(:day_from AS date), CAST(:day_to AS date), interval '1 day') d
        LEFT JOIN user_events e
               ON ((e.created_at AT TIME ZONE 'UTC') + :offset)::date = d::date AND {PERIOD}
        GROUP BY d ORDER BY d
    """, {**p, "day_from": date_from, "day_to": date_to})
    questions = await rows(db, f"""
        SELECT e.id, e.created_at, e.user_id, u.email, e.client, e.details->>'question' AS question
        FROM user_events e LEFT JOIN users u ON u.id = e.user_id
        WHERE {PERIOD} AND e.name = '{QUESTION}' AND coalesce(e.details->>'question', '') <> ''
        ORDER BY e.created_at DESC LIMIT {QUESTIONS}
    """, p)
    return {
        "date_from": date_from, "date_to": date_to, "totals": totals, "days": days,
        "clients": await counts(db, "TRUE", p, "e.client"),
        "pages": await counts(db, "e.kind = 'page'", p),
        "actions": await counts(db, "e.kind IN ('action', 'tool')", p),
        "searches": await counts(db, SEARCH, p, "lower(coalesce(e.details->>'q', 'по смыслу'))"),
        "requests": await counts(db, "e.kind = 'request'", p),
        "errors": await counts(db, "e.status >= 400", p, "e.status::text || ' ' || e.name"),
        "questions": questions,
    }


async def users(db: AsyncSession, date_from: date, date_to: date, utc_offset: int) -> list[dict[str, Any]]:
    p = bounds(date_from, date_to, utc_offset)
    result = await rows(db, f"""
        SELECT u.id, u.email, u.created_at, r.code AS region_code, r.name AS region_name,
               (SELECT max(created_at) FROM user_events WHERE user_id = u.id) AS last_seen,
               count(e.id)::int AS events,
               count(e.id) FILTER (WHERE e.kind = 'page')::int AS page_views,
               count(e.id) FILTER (WHERE e.name = '{QUESTION}' AND e.status = 200)::int AS questions,
               count(e.id) FILTER (WHERE {SEARCH})::int AS searches,
               coalesce(array_agg(DISTINCT e.client) FILTER (WHERE e.client IS NOT NULL), '{{}}') AS clients
        FROM users u
        LEFT JOIN user_config c ON c.user_id = u.id
        LEFT JOIN regions r ON r.code = c.region_code
        LEFT JOIN user_events e ON e.user_id = u.id AND {PERIOD}
        GROUP BY u.id, r.code, r.name
        ORDER BY events DESC, last_seen DESC NULLS LAST, u.id
    """, p)
    for row in result:
        code, name = row.pop("region_code"), row.pop("region_name")
        row["region"] = {"code": code, "name": name} if code else None
        row["clients"] = sorted(row["clients"])
    return result


def event_filters(date_from: date, date_to: date, utc_offset: int, user_id: int | None, client: str | None,
                  kind: str | None, name: str, text_query: str, errors: bool) -> tuple[str, dict[str, Any]]:
    """Условие отбора записей журнала и его параметры: для страницы журнала и для удаления."""
    p: dict[str, Any] = bounds(date_from, date_to, utc_offset)
    where = [PERIOD]
    if user_id is not None:
        where.append("e.user_id = :user_id")
        p["user_id"] = user_id
    if client:
        where.append("e.client = :client")
        p["client"] = client
    if kind:
        where.append("e.kind = :kind")
        p["kind"] = kind
    if name.strip():
        where.append("e.name ILIKE :name")
        p["name"] = f"%{name.strip()}%"
    if text_query.strip():
        # слова в подробностях: вопрос ассистенту, слова поиска, почта неудачного входа
        where.append("e.details::text ILIKE :text_query")
        p["text_query"] = f"%{text_query.strip()}%"
    if errors:
        where.append("e.status >= 400")
    return " AND ".join(where), p


async def events_page(db: AsyncSession, date_from: date, date_to: date, utc_offset: int, user_id: int | None,
                      client: str | None, kind: str | None, name: str, errors: bool, limit: int,
                      offset: int, text_query: str = "") -> dict[str, Any]:
    condition, p = event_filters(date_from, date_to, utc_offset, user_id, client, kind, name, text_query, errors)
    total = (await rows(db, f"SELECT count(*)::int AS total FROM user_events e WHERE {condition}", p))[0]["total"]
    items = await rows(db, f"""
        SELECT e.id, e.created_at, e.user_id, u.email, e.client, e.visitor, e.kind, e.name, e.status,
               e.duration_ms, e.details, e.ip
        FROM user_events e LEFT JOIN users u ON u.id = e.user_id
        WHERE {condition}
        ORDER BY e.created_at DESC, e.id DESC LIMIT :limit OFFSET :offset
    """, {**p, "limit": limit, "offset": offset})
    for item in items:
        if isinstance(item["details"], str):
            item["details"] = json.loads(item["details"])
    return {"total": total, "items": items}


async def delete_events(db: AsyncSession, date_from: date, date_to: date, utc_offset: int, user_id: int | None,
                        client: str | None, kind: str | None, name: str, text_query: str, errors: bool) -> int:
    """Удалить записи журнала по тому же отбору, что у страницы журнала. Сколько удалено."""
    condition, p = event_filters(date_from, date_to, utc_offset, user_id, client, kind, name, text_query, errors)
    result = await db.execute(text(f"DELETE FROM user_events e WHERE {condition}"), p)
    await db.commit()
    return result.rowcount


async def delete_event(db: AsyncSession, event_id: int) -> bool:
    result = await db.execute(text("DELETE FROM user_events WHERE id = :id"), {"id": event_id})
    await db.commit()
    return result.rowcount > 0

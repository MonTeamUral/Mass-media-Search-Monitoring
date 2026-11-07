"""Поисковые запросы жителей (#33): настроения по сферам жизни, списки запросов и решения человека.

Запросы и их объем собирает collector (search_queries, search_query_stats), вид, сферу и тревожность размечает
ai-worker. Показан ли запрос как настроение, решается здесь при чтении: решение человека сильнее всего, потом
слова-фильтры, потом разметка модели. Поэтому правка слов-фильтров сразу меняет выдачу, без переразметки.
"""

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings

DEFAULT_DAYS = 7
TOP_PER_SPHERE = 3
RELATED_CANDIDATES = 15
RELATED_LIMIT = 5
OTHER_SPHERE = "Другое"
# дни запросов считаются по московскому времени, как их записывает collector
MOSCOW = timezone(timedelta(hours=3))

# Слово-фильтр совпадает с целыми словами запроса: текст и фильтры хранятся в одном виде. Знаки LIKE в фильтре
# экранируются. Из нескольких подходящих фильтров показывается самый длинный
STOP_PHRASE = r"""(
    SELECT s.phrase FROM search_stoplist s
    WHERE ' ' || q.text || ' ' LIKE
          '% ' || replace(replace(replace(s.phrase, '\', '\\'), '%', '\%'), '_', '\_') || ' %'
    ORDER BY length(s.phrase) DESC, s.id
    LIMIT 1
)"""

QUERY_COLUMNS = f"""
    q.id, q.text, q.kind, q.concern, q.summary, q.context, q.decision,
    sp.id AS sphere_id, sp.name AS sphere_name, {STOP_PHRASE} AS stop_phrase
"""

# объем запросов региона за период: NULL – вся Россия
PERIOD_ROWS = f"""
SELECT {QUERY_COLUMNS}, st.traffic, st.days, st.first_day, st.last_day, st.started_at
FROM (
    SELECT query_id, sum(traffic)::bigint AS traffic, count(DISTINCT day)::int AS days,
           min(day) AS first_day, max(day) AS last_day, min(started_at) AS started_at
    FROM search_query_stats
    WHERE region_code IS NOT DISTINCT FROM CAST(:region AS text) AND day BETWEEN :date_from AND :date_to
    GROUP BY query_id
) st
JOIN search_queries q ON q.id = st.query_id
LEFT JOIN search_spheres sp ON sp.id = q.sphere_id
"""


class InvalidPeriod(ValueError):
    pass


class UnknownRegion(ValueError):
    pass


class PhraseTooShort(ValueError):
    pass


@dataclass(frozen=True)
class Period:
    date_from: date
    date_to: date

    @property
    def prev(self) -> "Period":
        """Прошлый период такой же длины, сразу перед этим."""
        length = (self.date_to - self.date_from).days + 1
        return Period(self.date_from - timedelta(days=length), self.date_from - timedelta(days=1))


def make_period(date_from: date | None, date_to: date | None) -> Period:
    """Без дат – последние 7 дней по Москве."""
    date_to = date_to or datetime.now(MOSCOW).date()
    date_from = date_from or date_to - timedelta(days=DEFAULT_DAYS - 1)
    if date_from > date_to:
        raise InvalidPeriod()
    return Period(date_from, date_to)


def normalize(phrase: str) -> str:
    """Слово-фильтр в том виде, в каком collector хранит запросы (TrendsFeed.normalize): строчные буквы, ё как е,
    без знаков препинания, кроме точки и дефиса внутри слов, одиночные пробелы."""
    phrase = re.sub(r"[^\w.\-]|_", " ", phrase.lower().replace("ё", "е"))
    phrase = re.sub(r"(?<!\S)[.\-]+|[.\-]+(?!\S)", " ", phrase)
    return re.sub(r"\s+", " ", phrase).strip()


def visibility(row: dict) -> tuple[bool, str | None]:
    """Показан ли запрос как настроение и, если нет, почему."""
    if row["decision"] == "show":
        return True, None
    if row["decision"] == "hide":
        return False, "decision"
    if row["stop_phrase"]:
        return False, "stoplist"
    if row["kind"] is None:
        return False, "pending"
    if row["kind"] == "mood":
        return True, None
    return False, row["kind"]


def news_of(context: Any) -> list[dict]:
    if isinstance(context, str):
        context = json.loads(context)
    return [
        {"title": item["title"], "url": item["url"], "source": item.get("source") or ""}
        for item in context or []
        if isinstance(item, dict) and item.get("title") and str(item.get("url", "")).startswith("http")
    ]


def item(row: dict) -> dict:
    visible, reason = visibility(row)
    return {
        "id": row["id"],
        "text": row["text"],
        "kind": row["kind"],
        "sphere": {"id": row["sphere_id"], "name": row["sphere_name"]} if row["sphere_id"] else None,
        "concern": row["concern"],
        "summary": row["summary"],
        "traffic": row["traffic"],
        "days": row["days"],
        "first_day": row["first_day"],
        "last_day": row["last_day"],
        "started_at": row["started_at"],
        "news": news_of(row["context"]),
        "decision": row["decision"],
        "visible": visible,
        "hidden_reason": reason,
        "stop_phrase": row["stop_phrase"] if reason == "stoplist" else None,
    }


async def region_ref(db: AsyncSession, code: str | None) -> tuple[dict | None, bool]:
    """Регион и есть ли по нему данные поисковика; None – вся Россия."""
    if code is None:
        return None, True
    row = (await db.execute(text("SELECT code, name, trends_geo FROM regions WHERE code = :code"), {"code": code})).first()
    if row is None:
        raise UnknownRegion()
    return {"code": row.code, "name": row.name}, row.trends_geo is not None


async def period_rows(db: AsyncSession, region: str | None, period: Period) -> list[dict]:
    result = await db.execute(
        text(PERIOD_ROWS), {"region": region, "date_from": period.date_from, "date_to": period.date_to}
    )
    return [dict(row._mapping) for row in result]


def by_traffic(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda row: (-row["traffic"], -row["last_day"].toordinal(), row["id"]))


async def moods(db: AsyncSession, region: str | None, period: Period) -> dict:
    ref, available = await region_ref(db, region)
    current = await period_rows(db, region, period)
    previous = await period_rows(db, region, period.prev)
    spheres = (await db.execute(text("SELECT id, name FROM search_spheres ORDER BY position, id"))).all()

    order = {sphere.id: position for position, sphere in enumerate(spheres)}
    buckets: dict[int | None, dict] = {
        key: {"id": key, "name": name, "queries": 0, "traffic": 0, "prev_queries": 0, "prev_traffic": 0,
              "worried": 0, "rows": []}
        for key, name in [*((sphere.id, sphere.name) for sphere in spheres), (None, OTHER_SPHERE)]
    }
    hidden = pending = 0
    for row in current:
        visible, reason = visibility(row)
        if not visible:
            pending += reason == "pending"
            hidden += reason != "pending"
            continue
        bucket = buckets[row["sphere_id"] if row["sphere_id"] in buckets else None]
        bucket["queries"] += 1
        bucket["traffic"] += row["traffic"]
        bucket["worried"] += (row["concern"] or 0) >= 1
        bucket["rows"].append(row)
    for row in previous:
        if visibility(row)[0]:
            bucket = buckets[row["sphere_id"] if row["sphere_id"] in buckets else None]
            bucket["prev_queries"] += 1
            bucket["prev_traffic"] += row["traffic"]

    result = []
    for bucket in buckets.values():
        if bucket["id"] is None and not bucket["queries"] and not bucket["prev_queries"]:
            continue
        bucket["top"] = [row["text"] for row in by_traffic(bucket.pop("rows"))[:TOP_PER_SPHERE]]
        result.append(bucket)
    result.sort(key=lambda b: (-b["traffic"], -b["queries"], order.get(b["id"], len(order))))

    totals = {key: sum(bucket[key] for bucket in result) for key in ("queries", "traffic", "prev_queries", "prev_traffic")}
    updated_at = await db.scalar(
        text("SELECT max(collected_at) FROM search_query_stats WHERE region_code IS NOT DISTINCT FROM CAST(:region AS text)"),
        {"region": region},
    )
    prev = period.prev
    return {
        "region": ref, "available": available, "date_from": period.date_from, "date_to": period.date_to,
        "prev_from": prev.date_from, "prev_to": prev.date_to, "spheres": result, "total": totals,
        "hidden": hidden, "pending": pending, "updated_at": updated_at,
    }


async def query_page(db: AsyncSession, region: str | None, period: Period, view: str, sphere: int | None,
                     limit: int, offset: int) -> dict:
    await region_ref(db, region)
    items = [item(row) for row in by_traffic(await period_rows(db, region, period))]
    if view == "mood":
        items = [entry for entry in items if entry["visible"]]
    elif view == "hidden":
        items = [entry for entry in items if not entry["visible"]]
    if sphere is not None:
        # 0 – настроения без сферы («Другое»)
        items = [entry for entry in items if (entry["sphere"]["id"] if entry["sphere"] else 0) == sphere]
    return {"total": len(items), "items": items[offset:offset + limit]}


async def query_detail(db: AsyncSession, query_id: int, region: str | None) -> dict | None:
    """Запрос за все собранные дни региона (если по региону его нет – по всем регионам), объем по дням
    и похожие статьи."""
    await region_ref(db, region)
    stats_sql = """
        SELECT day, sum(traffic)::bigint AS traffic, min(started_at) AS started_at
        FROM search_query_stats
        WHERE query_id = :id AND (CAST(:any AS boolean) OR region_code IS NOT DISTINCT FROM CAST(:region AS text))
        GROUP BY day ORDER BY day
    """
    days = (await db.execute(text(stats_sql), {"id": query_id, "region": region, "any": False})).all()
    if not days:
        days = (await db.execute(text(stats_sql), {"id": query_id, "region": region, "any": True})).all()
    row = (await db.execute(
        text(f"SELECT {QUERY_COLUMNS} FROM search_queries q LEFT JOIN search_spheres sp ON sp.id = q.sphere_id "
             "WHERE q.id = :id"),
        {"id": query_id},
    )).first()
    if row is None or not days:
        return None
    started = [day.started_at for day in days if day.started_at]
    data = dict(row._mapping) | {
        "traffic": sum(day.traffic for day in days), "days": len(days), "first_day": days[0].day,
        "last_day": days[-1].day, "started_at": min(started) if started else None,
    }
    return item(data) | {
        "series": [{"day": day.day, "traffic": day.traffic} for day in days],
        "related": await related_news(db, query_id),
    }


async def related_news(db: AsyncSession, query_id: int) -> list[dict]:
    """Статьи, близкие к запросу по смыслу, за неделю до всплеска и пару дней после."""
    result = await db.execute(
        text("""
            SELECT n.id, n.title, s.name AS source, n.published_at,
                   1 - (n.embedding <=> q.embedding) AS similarity
            FROM search_queries q
            JOIN news n ON n.embedding IS NOT NULL
                       AND n.published_at BETWEEN q.first_seen_at - interval '7 days'
                                              AND q.last_seen_at + interval '2 days'
            JOIN sources s ON s.id = n.source_id
            WHERE q.id = :id AND q.embedding IS NOT NULL
            ORDER BY n.embedding <=> q.embedding
            LIMIT :candidates
        """),
        {"id": query_id, "candidates": RELATED_CANDIDATES},
    )
    related, titles = [], set()
    for row in result:
        title = row.title.strip().lower()
        if row.similarity < settings.query_news_similarity or title in titles:
            continue
        titles.add(title)
        related.append(dict(row._mapping) | {"similarity": round(float(row.similarity), 3)})
        if len(related) == RELATED_LIMIT:
            break
    return related


async def set_decision(db: AsyncSession, query_id: int, decision: str | None) -> bool:
    found = await db.scalar(
        text("UPDATE search_queries SET decision = :decision, decided_at = now() WHERE id = :id RETURNING id"),
        {"id": query_id, "decision": decision},
    )
    await db.commit()
    return found is not None


async def spheres(db: AsyncSession) -> list[dict]:
    result = await db.execute(text("SELECT id, name, hint FROM search_spheres ORDER BY position, id"))
    return [dict(row._mapping) for row in result]


async def stoplist(db: AsyncSession) -> list[dict]:
    result = await db.execute(text("SELECT id, phrase FROM search_stoplist ORDER BY phrase"))
    return [dict(row._mapping) for row in result]


async def add_stop_phrase(db: AsyncSession, phrase: str) -> dict:
    """Слово-фильтр; такой же уже есть – возвращается он."""
    phrase = normalize(phrase)
    if len(phrase) < 2:
        raise PhraseTooShort()
    row = (await db.execute(
        text("""
            INSERT INTO search_stoplist (phrase) VALUES (:phrase)
            ON CONFLICT (phrase) DO UPDATE SET phrase = EXCLUDED.phrase
            RETURNING id, phrase
        """),
        {"phrase": phrase},
    )).one()
    await db.commit()
    return dict(row._mapping)


async def delete_stop_phrase(db: AsyncSession, phrase_id: int) -> None:
    await db.execute(text("DELETE FROM search_stoplist WHERE id = :id"), {"id": phrase_id})
    await db.commit()

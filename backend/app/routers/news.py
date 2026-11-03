"""Новости и источники для экранов кабинета. В контракте их пока нет: это тестовая версия."""

import html
import re

import httpx
from fastapi import APIRouter, Query
from fastapi.responses import Response

from app import db, raw_pages
from app.embeddings import embed
from app.errors import ApiError, not_found

router = APIRouter(prefix="/api", tags=["news"])

EXCERPT_CHARS = 600

LIST_COLUMNS = f"""
    n.id, n.title, n.url, n.source_id, s.name AS source, s.trust AS source_trust, n.published_at, n.collected_at,
    n.status, n.summary, n.industry_codes, left(n.content, {EXCERPT_CHARS}) AS excerpt,
    n.priority, n.priority_reasons, n.priority_factors, n.summary_check, n.summary_issues
"""


def news_item(row) -> dict:
    item = dict(row)
    for key in ("published_at", "collected_at"):
        if item.get(key):
            item[key] = item[key].isoformat()
    return item


@router.get("/news")
async def list_news(limit: int = Query(500, ge=1, le=2000)) -> list[dict]:
    rows = await db.pool().fetch(
        f"""
        SELECT {LIST_COLUMNS} FROM news n JOIN sources s ON s.id = n.source_id
        ORDER BY n.published_at DESC LIMIT $1
        """,
        limit,
    )
    return [news_item(row) for row in rows]


@router.get("/news/{news_id}")
async def get_news(news_id: int) -> dict:
    pool = db.pool()
    row = await pool.fetchrow(
        f"""
        SELECT {LIST_COLUMNS}, n.content, n.raw_key, n.embedding IS NOT NULL AS has_vector
        FROM news n JOIN sources s ON s.id = n.source_id WHERE n.id = $1
        """,
        news_id,
    )
    if row is None:
        raise not_found("Новость не найдена: возможно, её удалили. Вернитесь к списку.")
    item = news_item(row)

    # похожие по смыслу: ближайшие векторы, без самой новости и её копий с тем же заголовком
    similar = []
    if row["has_vector"]:
        similar = await pool.fetch(
            """
            SELECT n.id, n.title, s.name AS source, n.published_at,
                   1 - (n.embedding <=> base.embedding) AS similarity
            FROM news n JOIN sources s ON s.id = n.source_id,
                 (SELECT embedding, title FROM news WHERE id = $1) base
            WHERE n.id <> $1 AND n.embedding IS NOT NULL AND n.title <> base.title
            ORDER BY n.embedding <=> base.embedding LIMIT 4
            """,
            news_id,
        )
    item["similar"] = [news_item(similar_row) for similar_row in similar]
    return item


# Чужая страница открывается с адреса кабинета, поэтому ее скрипты не должны выполняться: иначе они
# прочитали бы токен входа из localStorage. sandbox запрещает скрипты и формы и дает странице отдельный
# источник; ссылки в новой вкладке открываются уже без ограничений
ORIGINAL_HEADERS = {
    "Content-Security-Policy": "sandbox allow-popups allow-popups-to-escape-sandbox",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
HEAD_TAG = re.compile(rb"<head(\s[^>]*)?>", re.IGNORECASE)


@router.get("/news/{news_id}/original")
async def original_page(news_id: int) -> Response:
    """Страница статьи в том виде, в каком ее скачал collector."""
    row = await db.pool().fetchrow("SELECT url, raw_key FROM news WHERE id = $1", news_id)
    if row is None:
        raise not_found("Новость не найдена: возможно, её удалили. Вернитесь к списку.")
    if not row["raw_key"]:
        raise not_found("Collector не сохранил страницу этой статьи. Откройте первоисточник.")
    if not raw_pages.configured():
        raise ApiError(503, "storage_unavailable", "Хранилище страниц не подключено к backend.")
    try:
        page = await raw_pages.fetch(row["raw_key"])
    except raw_pages.RawPageMissing:
        raise not_found("Сохраненной страницы нет в хранилище. Откройте первоисточник.")
    except httpx.HTTPError:
        raise ApiError(503, "storage_unavailable", "Хранилище страниц не отвечает. Попробуйте через минуту.")

    # картинки и стили с относительными адресами грузятся с сайта статьи
    base = f'<base href="{html.escape(row["url"])}">'.encode()
    match = HEAD_TAG.search(page)
    page = page[:match.end()] + base + page[match.end():] if match else base + page
    # collector сохраняет текст в UTF-8, даже если в meta страницы указана другая кодировка
    return Response(page, media_type="text/html; charset=utf-8", headers=ORIGINAL_HEADERS)


@router.get("/sources")
async def sources() -> list[dict]:
    rows = await db.pool().fetch(
        """
        SELECT s.id, s.name, s.kind, s.url, s.enabled, s.trust, s.last_polled_at,
               count(n.id) AS news_total,
               count(n.id) FILTER (WHERE n.collected_at > now() - interval '24 hours') AS news_24h,
               -- сколько выжимок сверка нашла расхождения со статьей: так видно, где модель ошибается чаще
               count(n.id) FILTER (WHERE n.summary_check = 'issues') AS summary_issues,
               count(n.id) FILTER (WHERE n.priority = 'high') AS high_priority
        FROM sources s LEFT JOIN news n ON n.source_id = s.id
        GROUP BY s.id ORDER BY s.id
        """
    )
    return [{**dict(row), "last_polled_at": row["last_polled_at"].isoformat() if row["last_polled_at"] else None}
            for row in rows]


@router.get("/search")
async def search(q: str = Query(..., min_length=1, max_length=2000), limit: int = Query(6, ge=1, le=20)) -> list[dict]:
    """Поиск по смыслу: вектор вопроса от embedder и ближайшие обработанные новости."""
    vector = await embed(q.strip())
    if vector is None:
        raise ApiError(503, "embedder_unavailable", "Поиск по смыслу сейчас недоступен. Попробуйте через минуту.")
    rows = await db.pool().fetch(
        f"""
        SELECT {LIST_COLUMNS}, 1 - (n.embedding <=> $1::text::vector) AS similarity
        FROM news n JOIN sources s ON s.id = n.source_id
        WHERE n.status = 'indexed' AND n.embedding IS NOT NULL
        ORDER BY n.embedding <=> $1::text::vector LIMIT $2
        """,
        db.vector_literal(vector),
        limit,
    )
    return [news_item(row) for row in rows]

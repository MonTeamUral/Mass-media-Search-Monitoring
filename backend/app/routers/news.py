"""Новости и источники для экранов кабинета: лента, карточка статьи, сохраненная страница и поиск по смыслу.

Эндпоинты открыты без токена: кабинет загружает ленту еще до входа, а сохраненную страницу браузер
открывает обычной ссылкой в новой вкладке, без заголовка Authorization.
"""

import html
import re
from datetime import date, timedelta
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import func, select

from app.db import DbSession
from app.errors import (
    EmbedderUnavailableError,
    InvalidPeriodError,
    NotFoundError,
    StorageUnavailableError,
    responses,
)
from app.models import News, Source
from app.schemas import NewsDetail, NewsOverview, NewsPage, NewsSearchResult, Priority, SourceItem
from app.services import feed_item, news_feed, raw_pages
from app.services.embeddings import Embeddings, EmbeddingsError
from app.services.news_feed import LIST_COLUMNS, FeedFilter

router = APIRouter(prefix="/api", tags=["news"])

SIMILAR_LIMIT = 4
NEWS_NOT_FOUND = "Новость не найдена: возможно, ее удалили. Вернитесь к списку."


def news_select(*extra):
    return select(*LIST_COLUMNS, *extra).join(Source, Source.id == News.source_id)


def feed_filter(
    date_from: Annotated[date | None, Query(description="Первый день периода, включительно")] = None,
    date_to: Annotated[date | None, Query(description="Последний день периода, включительно")] = None,
    utc_offset: Annotated[
        int, Query(ge=-720, le=840, description="Часовой пояс пользователя, минуты от UTC: по нему считаются дни")
    ] = 180,
    source_id: Annotated[int | None, Query(description="Только этот источник")] = None,
    priority: Annotated[Priority | None, Query(description="Только этот приоритет")] = None,
    q: Annotated[str, Query(max_length=200, description="Слова в заголовке, выжимке или отраслях статьи")] = "",
    topics: Annotated[
        list[str], Query(description="Темы, организации и отрасли: подходит статья хотя бы с одной из них")
    ] = [],
) -> FeedFilter:
    try:
        return FeedFilter(date_from, date_to, utc_offset, source_id, priority, q, topics)
    except news_feed.InvalidPeriod:
        raise InvalidPeriodError()


Feed = Annotated[FeedFilter, Depends(feed_filter)]


@router.get(
    "/news",
    response_model=NewsPage,
    summary="Лента новостей",
    description="Новости по отбору, новые сверху, по страницам. total – сколько всего подходит под отбор.",
    responses=responses(422),
)
async def list_news(
    db: DbSession,
    feed: Feed,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return await news_feed.news_page(db, feed, limit, offset)


@router.get(
    "/news/overview",
    response_model=NewsOverview,
    summary="Сводка для главной",
    description=(
        "Сколько статей и важных за период, ключевые события (сначала высокий приоритет), тенденции недели "
        "и прошлые дни со статьями. Отбор тот же, что у ленты."
    ),
    responses=responses(422),
)
async def news_overview(db: DbSession, feed: Feed, key_events: Annotated[int, Query(ge=1, le=50)] = 5):
    return await news_feed.overview(db, feed, key_events)


@router.get("/news/{id}", response_model=NewsDetail, summary="Статья целиком", responses=responses(404, 422))
async def get_news(id: int, db: DbSession):
    row = (
        await db.execute(
            news_select(
                News.content, News.content_html, News.raw_key, News.embedding.is_not(None).label("has_vector")
            ).where(
                News.id == id
            )
        )
    ).first()
    if row is None:
        raise NotFoundError(NEWS_NOT_FOUND)

    # похожие по смыслу: ближайшие векторы, без самой новости и ее копий с тем же заголовком
    similar = []
    if row.has_vector:
        base_embedding = select(News.embedding).where(News.id == id).scalar_subquery()
        distance = News.embedding.cosine_distance(base_embedding)
        stmt = (
            select(
                News.id, News.title, Source.name.label("source"), News.published_at,
                (1 - distance).label("similarity"),
            )
            .join(Source, Source.id == News.source_id)
            .where(News.id != id, News.embedding.is_not(None), News.title != row.title)
            .order_by(distance)
            .limit(SIMILAR_LIMIT)
        )
        similar = [dict(similar_row._mapping) for similar_row in await db.execute(stmt)]

    item = dict(row._mapping)
    return {**item, "has_original": bool(item.pop("raw_key")), "similar": similar}


# Чужая страница открывается с адреса кабинета, поэтому ее скрипты не должны выполняться: иначе они
# прочитали бы токен входа из localStorage. sandbox запрещает скрипты и формы и дает странице отдельный
# источник; ссылки в новой вкладке открываются уже без ограничений
ORIGINAL_HEADERS = {
    "Content-Security-Policy": "sandbox allow-popups allow-popups-to-escape-sandbox",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
HEAD_TAG = re.compile(rb"<head(\s[^>]*)?>", re.IGNORECASE)


@router.get(
    "/news/{id}/original",
    response_class=Response,
    summary="Сохраненная страница статьи",
    description="Страница в том виде, в каком ее скачал collector. Отдается как HTML, скрипты страницы не выполняются.",
    responses=responses(404, 422, 503),
)
async def original_page(id: int, db: DbSession):
    row = (await db.execute(select(News.url, News.raw_key).where(News.id == id))).first()
    if row is None:
        raise NotFoundError(NEWS_NOT_FOUND)
    if not row.raw_key:
        raise NotFoundError("Collector не сохранил страницу этой статьи. Откройте первоисточник.")
    if not raw_pages.configured():
        raise StorageUnavailableError("Хранилище страниц не подключено к backend.")
    try:
        page = await raw_pages.fetch(row.raw_key)
    except raw_pages.RawPageMissing:
        raise NotFoundError("Сохраненной страницы нет в хранилище. Откройте первоисточник.")
    except httpx.HTTPError:
        raise StorageUnavailableError()

    # текст статьи пришел в ленте (РБК): сохранен элемент ленты, из него собирается читаемая страница
    if feed_item.is_feed_item(page):
        return Response(feed_item.render(page, row.url), media_type="text/html; charset=utf-8", headers=ORIGINAL_HEADERS)

    # картинки и стили с относительными адресами грузятся с сайта статьи
    base = f'<base href="{html.escape(row.url)}">'.encode()
    match = HEAD_TAG.search(page)
    page = page[: match.end()] + base + page[match.end():] if match else base + page
    # collector сохраняет текст в UTF-8, даже если в meta страницы указана другая кодировка
    return Response(page, media_type="text/html; charset=utf-8", headers=ORIGINAL_HEADERS)


@router.get("/sources", response_model=list[SourceItem], summary="Источники и сколько из них собрано")
async def list_sources(db: DbSession):
    stmt = (
        select(
            Source.id,
            Source.name,
            Source.kind,
            Source.url,
            Source.enabled,
            Source.trust,
            Source.last_polled_at,
            func.count(News.id).label("news_total"),
            func.count(News.id).filter(News.collected_at > func.now() - timedelta(hours=24)).label("news_24h"),
            # сколько выжимок сверка нашла расходящимися со статьей: так видно, где модель ошибается чаще
            func.count(News.id).filter(News.summary_check == "issues").label("summary_issues"),
            func.count(News.id).filter(News.priority == "high").label("high_priority"),
        )
        .outerjoin(News, News.source_id == Source.id)
        .group_by(Source.id)
        .order_by(Source.id)
    )
    return [dict(row._mapping) for row in await db.execute(stmt)]


@router.get(
    "/search",
    response_model=list[NewsSearchResult],
    summary="Поиск новостей по смыслу",
    description="Вектор запроса от embedder и ближайшие обработанные новости, самые близкие первыми.",
    responses=responses(422, 503),
)
async def search(
    db: DbSession,
    embeddings: Embeddings,
    q: str = Query(min_length=1, max_length=2000),
    limit: int = Query(6, ge=1, le=20),
):
    try:
        vector = await embeddings.embed_one(q.strip())
    except EmbeddingsError:
        raise EmbedderUnavailableError()
    distance = News.embedding.cosine_distance(vector)
    stmt = (
        news_select((1 - distance).label("similarity"))
        .where(News.status == "indexed", News.embedding.is_not(None))
        .order_by(distance)
        .limit(limit)
    )
    return [dict(row._mapping) for row in await db.execute(stmt)]

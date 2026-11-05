"""Новости и источники для экранов кабинета: лента, карточка статьи, сохраненная страница и поиск по смыслу.

Эндпоинты открыты без токена: кабинет загружает ленту еще до входа, а сохраненную страницу браузер
открывает обычной ссылкой в новой вкладке, без заголовка Authorization.
"""

import html
import re
from datetime import timedelta

import httpx
from fastapi import APIRouter, Query
from fastapi.responses import Response
from sqlalchemy import func, select

from app.db import DbSession
from app.errors import EmbedderUnavailableError, NotFoundError, StorageUnavailableError, responses
from app.models import News, Source
from app.schemas import NewsDetail, NewsItem, NewsSearchResult, SourceItem
from app.services import raw_pages
from app.services.embeddings import Embeddings, EmbeddingsError

router = APIRouter(prefix="/api", tags=["news"])

EXCERPT_CHARS = 600
SIMILAR_LIMIT = 4
NEWS_NOT_FOUND = "Новость не найдена: возможно, ее удалили. Вернитесь к списку."

# строка ленты: новость, ее источник и начало текста
LIST_COLUMNS = (
    News.id,
    News.title,
    News.url,
    News.source_id,
    Source.name.label("source"),
    Source.trust.label("source_trust"),
    News.published_at,
    News.collected_at,
    News.status,
    News.summary,
    News.industry_codes,
    func.left(News.content, EXCERPT_CHARS).label("excerpt"),
    News.priority,
    News.priority_reasons,
    News.priority_factors,
    News.summary_check,
    News.summary_issues,
)


def news_select(*extra):
    return select(*LIST_COLUMNS, *extra).join(Source, Source.id == News.source_id)


@router.get("/news", response_model=list[NewsItem], summary="Лента новостей", responses=responses(422))
async def list_news(db: DbSession, limit: int = Query(500, ge=1, le=2000)):
    rows = await db.execute(news_select().order_by(News.published_at.desc()).limit(limit))
    return [dict(row._mapping) for row in rows]


@router.get("/news/{id}", response_model=NewsDetail, summary="Статья целиком", responses=responses(404, 422))
async def get_news(id: int, db: DbSession):
    row = (
        await db.execute(
            news_select(News.content, News.raw_key, News.embedding.is_not(None).label("has_vector")).where(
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

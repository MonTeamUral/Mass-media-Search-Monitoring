"""Новости и источники для экранов кабинета: лента, карточка статьи, сохраненная страница и поиск по смыслу.

Эндпоинты открыты без токена: кабинет загружает ленту еще до входа, а сохраненную страницу браузер
открывает обычной ссылкой в новой вкладке, без заголовка Authorization. Если кабинет прислал токен,
балл «для вас» считается по задаче, региону и сфере пользователя, а скрытые им источники не попадают в ответ.
"""

import html
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import Response
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.db import DbSession
from app.deps import CurrentUser, OptionalUser
from app.errors import (
    EmbedderUnavailableError,
    InvalidPeriodError,
    ModelLimitError,
    NotFoundError,
    StorageUnavailableError,
    responses,
)
from app.models import News, Region, Source, UserHiddenSource
from app.schemas import (
    NewsDetail,
    NewsDigest,
    NewsMap,
    NewsOverview,
    NewsPage,
    NewsSearchResult,
    Priority,
    Region as RegionSchema,
    SourceItem,
    TopicCount,
)
from app.services import digest, feed_item, news_feed, raw_pages
from app.services.embeddings import Embeddings, EmbeddingsError
from app.services.model_limit import ModelLimitReached
from app.services.news_feed import HIGH_SCORE, FeedFilter, Viewer, attach_topics, feed_select, load_viewer

router = APIRouter(prefix="/api", tags=["news"])

SIMILAR_LIMIT = 4
NEWS_NOT_FOUND = "Новость не найдена: возможно, ее удалили. Вернитесь к списку."
SOURCE_NOT_FOUND = "Источник не найден: обновите страницу."
# источник «задерживается», если его не опрашивали дольше, чем столько его интервалов опроса
LATE_INTERVALS = 3


async def viewer(db: DbSession, user: OptionalUser) -> Viewer:
    return await load_viewer(db, user.id if user else None)


CurrentViewer = Annotated[Viewer, Depends(viewer)]


def feed_filter(
    date_from: Annotated[date | None, Query(description="Первый день периода, включительно")] = None,
    date_to: Annotated[date | None, Query(description="Последний день периода, включительно")] = None,
    utc_offset: Annotated[
        int, Query(ge=-720, le=840, description="Часовой пояс пользователя, минуты от UTC: по нему считаются дни")
    ] = 180,
    source_id: Annotated[int | None, Query(description="Только этот источник")] = None,
    priority: Annotated[Priority | None, Query(description="Только эта полоса общего приоритета")] = None,
    q: Annotated[
        str, Query(max_length=200, description="Слова в заголовке, выжимке или отраслях статьи: все, в любом порядке")
    ] = "",
    topics: Annotated[
        list[str], Query(description="Слова тем: подходит статья, где встречается хотя бы одно")
    ] = [],
    region: Annotated[
        list[str], Query(description="Коды регионов из /api/regions: подходит статья хотя бы с одним")
    ] = [],
    min_score: Annotated[int | None, Query(ge=1, le=10, description="Приоритет от этого балла")] = None,
    score: Annotated[
        Literal["mine", "general"], Query(description="Каким баллом отбирать min_score: для меня или общим")
    ] = "mine",
    abroad: Annotated[
        Literal["all", "exclude", "only"],
        Query(description="Зарубежье: all – все, exclude – без статей только о загранице, only – только о загранице"),
    ] = "all",
    topic: Annotated[list[int], Query(description="Темы из /api/topics: подходит статья хотя бы с одной")] = [],
    industry: Annotated[list[str], Query(description="Коды отраслей: подходит статья хотя бы с одной")] = [],
    source: Annotated[list[int], Query(description="Источники: подходит статья любого из них")] = [],
    source_scope: Annotated[
        Literal["federal", "regional"] | None, Query(description="Только всероссийские или только региональные")
    ] = None,
    since: Annotated[
        datetime | None, Query(description="Только статьи, собранные позже этого момента: новое с прошлого визита")
    ] = None,
    task: Annotated[
        bool,
        Query(description="Только статьи по моей задаче из кабинета, как в блоке «По вашей задаче»: близкие к ней, "
              "о моем регионе или всероссийские. Без задачи или без входа – ничего"),
    ] = False,
) -> FeedFilter:
    try:
        return FeedFilter(
            date_from, date_to, utc_offset, source_id, priority, q, topics,
            regions=region, min_score=min_score, score=score, abroad=abroad, topic_ids=topic,
            industries=industry, source_ids=source, source_scope=source_scope, since=since, task=task,
        )
    except news_feed.InvalidPeriod:
        raise InvalidPeriodError()


Feed = Annotated[FeedFilter, Depends(feed_filter)]


@router.get(
    "/news",
    response_model=NewsPage,
    summary="Лента новостей",
    description="Новости по отбору по страницам: новые сверху или сначала важные (sort). total – сколько всего "
    "подходит под отбор.",
    responses=responses(422),
)
async def list_news(
    db: DbSession,
    feed: Feed,
    me: CurrentViewer,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    sort: Annotated[
        Literal["new", "important", "mine", "general"],
        Query(description="new – новые сверху; mine – сначала больший балл «для вас»; general – сначала важные "
              "события; important – как mine или general по параметру score"),
    ] = "new",
):
    return await news_feed.news_page(db, feed, me, limit, offset, sort)


@router.get(
    "/news/overview",
    response_model=NewsOverview,
    summary="Сводка для главной",
    description=(
        "Сколько статей и важных за период, ключевые события, главное в моем регионе и по стране, тенденции "
        "недели по темам и прошлые дни со статьями. Отбор тот же, что у ленты."
    ),
    responses=responses(422),
)
async def news_overview(
    db: DbSession, feed: Feed, me: CurrentViewer, key_events: Annotated[int, Query(ge=1, le=50)] = 5
):
    return await news_feed.overview(db, feed, me, key_events)


@router.get(
    "/news/map",
    response_model=NewsMap,
    summary="Статьи периода для карты",
    description="Статьи с регионами для карты на главной: сначала больший приоритет (для меня или общий, "
    "параметр score), не больше limit. Отбор тот же, что у ленты.",
    responses=responses(422),
)
async def news_map(db: DbSession, feed: Feed, me: CurrentViewer, limit: Annotated[int, Query(ge=1, le=500)] = 300):
    return await news_feed.map_points(db, feed, me, limit)


@router.get(
    "/news/digest",
    response_model=NewsDigest,
    summary="Аналитическая сводка за период",
    description="Выводы модели по самым важным статьям периода со ссылками на статьи: главное, мой регион, "
    "тенденции и на что обратить внимание. Составляется десятки секунд и хранится в кэше до получаса. "
    "Если модель не ответила, available = false и есть только статьи. Отбор тот же, что у ленты. "
    "Только после входа: модель дорогая, а кабинет может быть открыт в интернет.",
    responses=responses(401, 422),
)
async def news_digest(db: DbSession, feed: Feed, me: CurrentViewer, user: CurrentUser):
    return await digest.digest(db, feed, me)


@router.get(
    "/topics",
    response_model=list[TopicCount],
    summary="Частые темы за период",
    description="Темы, которые выделила система, по числу статей за период: категории главной и фильтр событий. "
    "Отбор тот же, что у ленты, кроме самого отбора по темам.",
    responses=responses(422),
)
async def list_topics(
    db: DbSession, feed: Feed, me: CurrentViewer, limit: Annotated[int, Query(ge=1, le=100)] = 20
):
    return await news_feed.top_topics(db, feed, me, limit)


@router.get("/regions", response_model=list[RegionSchema], summary="Субъекты РФ")
async def list_regions(db: DbSession):
    return (await db.scalars(select(Region).order_by(Region.federal_district, Region.name))).all()


@router.get("/news/{id}", response_model=NewsDetail, summary="Статья целиком", responses=responses(404, 422))
async def get_news(id: int, db: DbSession, me: CurrentViewer):
    row = (
        await db.execute(
            feed_select(
                me, News.content, News.content_html, News.raw_key, News.embedding.is_not(None).label("has_vector")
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

    item = (await attach_topics(db, [dict(row._mapping)]))[0]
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


def source_state(enabled: bool, last_polled_at: datetime | None, interval_min: int) -> str:
    """Как идет сбор: ok, late (давно не опрашивался), waiting (еще ни разу) или disabled."""
    if not enabled:
        return "disabled"
    if last_polled_at is None:
        return "waiting"
    late = (datetime.now(timezone.utc) - last_polled_at).total_seconds() > LATE_INTERVALS * interval_min * 60
    return "late" if late else "ok"


@router.get("/sources", response_model=list[SourceItem], summary="Источники и сколько из них собрано")
async def list_sources(db: DbSession, me: CurrentViewer):
    stmt = (
        select(
            Source.id,
            Source.name,
            Source.kind,
            Source.url,
            Source.enabled,
            Source.trust,
            Source.poll_interval_min,
            Source.last_polled_at,
            Region.code.label("region_code"),
            Region.name.label("region_name"),
            func.count(News.id).label("news_total"),
            func.count(News.id).filter(News.collected_at > func.now() - timedelta(hours=24)).label("news_24h"),
            # сколько выжимок сверка нашла расходящимися со статьей: так видно, где модель ошибается чаще
            func.count(News.id).filter(News.summary_check == "issues").label("summary_issues"),
            func.count(News.id).filter(News.priority_score >= HIGH_SCORE).label("high_priority"),
        )
        .outerjoin(Region, Region.code == Source.region_code)
        .outerjoin(News, News.source_id == Source.id)
        .group_by(Source.id, Region.code, Region.name)
        # сначала всероссийские, потом региональные по названию региона
        .order_by(Source.region_code.is_not(None), Region.name, Source.name)
    )
    items = []
    for row in await db.execute(stmt):
        item = dict(row._mapping)
        code, name = item.pop("region_code"), item.pop("region_name")
        item["region"] = {"code": code, "name": name} if code else None
        item["state"] = source_state(item["enabled"], item["last_polled_at"], item.pop("poll_interval_min"))
        item["hidden"] = item["id"] in me.hidden_sources
        items.append(item)
    return items


@router.put(
    "/sources/{id}/hidden",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Скрыть источник у себя",
    description="Статьи источника перестают попадать в ленту, главную и поиск этого пользователя.",
    responses=responses(401, 404, 422),
)
async def hide_source(id: int, user: CurrentUser, db: DbSession):
    if await db.get(Source, id) is None:
        raise NotFoundError(SOURCE_NOT_FOUND)
    await db.execute(insert(UserHiddenSource).values(user_id=user.id, source_id=id).on_conflict_do_nothing())
    await db.commit()


@router.delete(
    "/sources/{id}/hidden",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Снова показывать источник у себя",
    responses=responses(401, 422),
)
async def show_source(id: int, user: CurrentUser, db: DbSession):
    await db.execute(
        delete(UserHiddenSource).where(UserHiddenSource.user_id == user.id, UserHiddenSource.source_id == id)
    )
    await db.commit()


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
    me: CurrentViewer,
    q: str = Query(min_length=1, max_length=2000),
    limit: int = Query(6, ge=1, le=20),
):
    try:
        vector = await embeddings.embed_one(q.strip())
    except ModelLimitReached as exc:
        raise ModelLimitError(exc.message)
    except EmbeddingsError:
        raise EmbedderUnavailableError()
    distance = News.embedding.cosine_distance(vector)
    stmt = (
        feed_select(me, (1 - distance).label("similarity"))
        .where(News.status == "indexed", News.embedding.is_not(None))
        .order_by(distance)
        .limit(limit)
    )
    if me.hidden_sources:
        stmt = stmt.where(News.source_id.not_in(me.hidden_sources))
    return await attach_topics(db, [dict(row._mapping) for row in await db.execute(stmt)])

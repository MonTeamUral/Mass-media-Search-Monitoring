"""Лента новостей для экранов кабинета: отбор, приоритет для пользователя, темы и сводка для главной.

Раньше кабинет забирал 500 последних статей и считал все у себя, а статей собирается 300–900 в день, так что
500 не хватало даже на сутки. Теперь отбор и подсчеты идут здесь, а кабинет получает только нужную страницу.

Период задается днями пользователя: date_from и date_to включительно и utc_offset – смещение его часового пояса
в минутах (кабинет передает свое). Так «сегодня» на сервере совпадает с «сегодня» у пользователя.

Приоритет – баллы 1–10, их считает ai-worker (ai-worker/app/priority.py): общий (priority_score) и для
региона статьи (priority_score_local). Приоритет для меня – балл для региона, если регион пользователя есть
среди регионов статьи, иначе общий (#30, п.10).

Текущая задача пользователя из личного кабинета хранится вместе с вектором (user_config.task_embedding).
Статьи по задаче – статьи периода, близкие к ней по смыслу: на главной они идут отдельным блоком, в сводке ИИ
по ним пишется свой раздел.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import Text, any_, case, cast, exists, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.config import settings
from app.models import Industry, News, NewsTopic, Region, Source, Topic, UserConfig, UserHiddenSource

EXCERPT_CHARS = 600
# «важное событие»: балл от 7 (полоса «высокий»)
HIGH_SCORE = 7
# тенденция недели: тема, по которой за 7 дней статей не меньше TREND_MIN и больше, чем за 7 дней до того
TREND_MIN = 2
TRENDS_LIMIT = 10
# сколько прошлых дней со статьями показывать в архиве сводок и как далеко назад их искать
ARCHIVE_DAYS = 3
ARCHIVE_LOOKBACK_DAYS = 30
# Статья по задаче – близость к вектору задачи от этого порога. Подобрано 11 ноября для EmbeddingsGigaR
# на задаче о топливном кризисе и атаках на НПЗ: за неделю около 40 статей от 0,70, среди них ограничения
# «Роснефти» на продажу бензина (0,71); у случайных статей близость около 0,57
TASK_RELEVANCE_MIN = 0.70

# Картинка, которая стоит у многих статей, – заглушка сайта для статей без фото: у URA.RU это логотип на синем
# фоне, он был у 67 статей из 851. По адресу ее не отличить от фото, поэтому такая картинка не отдается.
# Одно и то же фото у нескольких статей бывает (у N1 до трех), поэтому порог с запасом
STUB_IMAGE_USES = 5
_same_image = aliased(News)
IMAGE_URL = case(
    (
        select(func.count()).where(_same_image.image_url == News.image_url).scalar_subquery() > STUB_IMAGE_USES,
        None,
    ),
    else_=News.image_url,
).label("image_url")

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
    News.priority_score,
    News.priority_reasons,
    News.priority_factors,
    News.regions,
    News.abroad,
    News.summary_check,
    News.summary_issues,
    IMAGE_URL,
)


@dataclass
class Viewer:
    """Кто смотрит: его регион (для приоритета для меня), скрытые им источники и текущая задача с ее вектором."""
    region: str
    hidden_sources: list[int] = field(default_factory=list)
    user_id: int | None = None
    task: str = ""
    task_embedding: list[float] | None = None


async def load_viewer(db: AsyncSession, user_id: int | None) -> Viewer:
    if user_id is None:
        return Viewer(region=settings.default_region)
    config = (
        await db.execute(
            select(UserConfig.region_code, UserConfig.task_text, UserConfig.task_embedding)
            .where(UserConfig.user_id == user_id)
        )
    ).first()
    hidden = (await db.scalars(select(UserHiddenSource.source_id).where(UserHiddenSource.user_id == user_id))).all()
    region, task, task_embedding = config if config else (None, "", None)
    return Viewer(
        region=region or settings.default_region,
        hidden_sources=list(hidden),
        user_id=user_id,
        task=task or "",
        # вектора нет, если при сохранении задачи embedder был недоступен: тогда статей по задаче не будет
        task_embedding=list(task_embedding) if task_embedding is not None else None,
    )


def my_score(region: str):
    """Приоритет для меня: балл для региона статьи, если мой регион среди ее регионов, иначе общий."""
    return case(
        (region == any_(News.regions), func.coalesce(News.priority_score_local, News.priority_score)),
        else_=News.priority_score,
    )


def list_columns(viewer: Viewer) -> tuple:
    return (*LIST_COLUMNS, my_score(viewer.region).label("my_priority_score"))


class InvalidPeriod(ValueError):
    """Начало периода позже конца."""


@dataclass
class FeedFilter:
    date_from: date | None = None
    date_to: date | None = None
    utc_offset: int = 180  # минуты; по умолчанию Москва
    source_id: int | None = None
    priority: str | None = None
    q: str = ""
    # темы словами (поиск подстрокой): так отбирали темы кабинета до того, как их стала выделять система
    topics: list[str] = field(default_factory=list)
    # регионы статьи: подходит статья хотя бы с одним из них
    regions: list[str] = field(default_factory=list)
    # приоритет от min_score: по моему баллу (mine) или общему (general)
    min_score: int | None = None
    score: str = "mine"
    # зарубежье: all – все статьи, exclude – без статей о загранице, only – только они
    abroad: str = "all"
    # темы, которые выделила система (id из /api/topics), отрасли и источники: подходит хотя бы один
    topic_ids: list[int] = field(default_factory=list)
    industries: list[str] = field(default_factory=list)
    source_ids: list[int] = field(default_factory=list)
    # federal – только всероссийские источники, regional – только региональные
    source_scope: str | None = None
    # только статьи, собранные позже этого момента: «новое с прошлого визита»
    since: datetime | None = None

    def __post_init__(self) -> None:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise InvalidPeriod()

    @property
    def tz(self) -> timezone:
        return timezone(timedelta(minutes=self.utc_offset))

    def day_start(self, day: date) -> datetime:
        return datetime.combine(day, time.min, self.tz)


def searchable_text():
    """Текст, в котором ищутся слова и темы: заголовок, выжимка (или начало статьи) и названия отраслей."""
    industries = (
        select(func.string_agg(Industry.name, " "))
        .where(Industry.code == any_(News.industry_codes))
        .scalar_subquery()
    )
    summary = func.coalesce(News.summary, func.left(News.content, EXCERPT_CHARS))
    return func.lower(News.title + " " + summary + " " + func.coalesce(industries, ""))


def apply_period(stmt, feed: FeedFilter):
    if feed.date_from:
        stmt = stmt.where(News.published_at >= feed.day_start(feed.date_from))
    if feed.date_to:
        stmt = stmt.where(News.published_at < feed.day_start(feed.date_to + timedelta(days=1)))
    return stmt


def apply_filter(stmt, feed: FeedFilter, viewer: Viewer):
    stmt = apply_period(stmt, feed)
    if viewer.hidden_sources:
        stmt = stmt.where(News.source_id.not_in(viewer.hidden_sources))
    if feed.source_id:
        stmt = stmt.where(News.source_id == feed.source_id)
    if feed.source_ids:
        stmt = stmt.where(News.source_id.in_(feed.source_ids))
    if feed.source_scope:
        scoped = select(Source.id).where(
            Source.region_code.is_(None) if feed.source_scope == "federal" else Source.region_code.is_not(None)
        )
        stmt = stmt.where(News.source_id.in_(scoped))
    if feed.priority:
        stmt = stmt.where(News.priority == feed.priority)
    if feed.since:
        stmt = stmt.where(News.collected_at > feed.since)
    if feed.min_score:
        value = my_score(viewer.region) if feed.score == "mine" else News.priority_score
        stmt = stmt.where(value >= feed.min_score)
    if feed.regions:
        stmt = stmt.where(News.regions.overlap(cast(feed.regions, ARRAY(Text))))
    if feed.abroad == "exclude":
        stmt = stmt.where(or_(News.abroad.is_(None), News.abroad != "only"))
    elif feed.abroad == "only":
        stmt = stmt.where(News.abroad.in_(("only", "affects_russia")))
    if feed.industries:
        stmt = stmt.where(News.industry_codes.overlap(cast(feed.industries, ARRAY(Text))))
    if feed.topic_ids:
        stmt = stmt.where(
            exists().where(NewsTopic.news_id == News.id, NewsTopic.topic_id.in_(feed.topic_ids))
        )
    # подходит статья, где есть все слова, в любом порядке: «бензин Екатеринбург» находит
    # «В Екатеринбурге взлетели цены на бензин»
    text = searchable_text()
    for word in feed.q.lower().split():
        stmt = stmt.where(text.contains(word, autoescape=True))
    topics = [topic.strip().lower() for topic in feed.topics if topic.strip()]
    if topics:
        stmt = stmt.where(or_(*(text.contains(topic, autoescape=True) for topic in topics)))
    return stmt


def rows(result) -> list[dict]:
    return [dict(row._mapping) for row in result]


async def attach_topics(db: AsyncSession, items: list[dict]) -> list[dict]:
    """Темы статей: [{id, name}] в поле topics."""
    ids = [item["id"] for item in items]
    by_news: dict[int, list[dict]] = {news_id: [] for news_id in ids}
    if ids:
        result = await db.execute(
            select(NewsTopic.news_id, Topic.id, Topic.name)
            .join(Topic, Topic.id == NewsTopic.topic_id)
            .where(NewsTopic.news_id.in_(ids))
            .order_by(Topic.name)
        )
        for news_id, topic_id, name in result:
            by_news[news_id].append({"id": topic_id, "name": name})
    for item in items:
        item["topics"] = by_news.get(item["id"], [])
    return items


def feed_select(viewer: Viewer, *extra):
    return select(*list_columns(viewer), *extra).join(Source, Source.id == News.source_id)


async def news_page(db: AsyncSession, feed: FeedFilter, viewer: Viewer, limit: int, offset: int,
                    sort: str = "new") -> dict[str, Any]:
    """Страница ленты и сколько всего статей подходит под отбор.

    sort: new – новые сверху; important – сначала больший приоритет (для меня или общий, как feed.score),
    при равенстве новые.
    """
    total = await db.scalar(apply_filter(select(func.count(News.id)), feed, viewer))
    order = (News.published_at.desc(), News.id.desc())
    if sort == "important":
        score = my_score(viewer.region) if feed.score == "mine" else News.priority_score
        order = (score.desc().nulls_last(), *order)
    stmt = (
        apply_filter(feed_select(viewer), feed, viewer)
        .order_by(*order)
        .limit(limit)
        .offset(offset)
    )
    return {"items": await attach_topics(db, rows(await db.execute(stmt))), "total": total}


async def map_points(db: AsyncSession, feed: FeedFilter, viewer: Viewer, limit: int) -> dict[str, Any]:
    """Статьи периода для карты на главной: только с регионами, сначала больший приоритет.

    Приоритет – для меня или общий, как в отборе (feed.score): по нему же карта рисует числа и цвета точек.
    """
    score = my_score(viewer.region) if feed.score == "mine" else News.priority_score
    has_regions = News.regions != []
    with_regions, without_region = (
        await db.execute(
            apply_filter(
                select(func.count(News.id).filter(has_regions), func.count(News.id).filter(~has_regions)), feed, viewer
            )
        )
    ).one()
    stmt = (
        apply_filter(
            select(
                News.id, News.title, Source.name.label("source"), News.published_at, News.regions,
                News.priority_score, my_score(viewer.region).label("my_priority_score"),
            ).join(Source, Source.id == News.source_id),
            feed,
            viewer,
        )
        .where(has_regions)
        .order_by(score.desc().nulls_last(), News.published_at.desc(), News.id.desc())
        .limit(limit)
    )
    return {"items": rows(await db.execute(stmt)), "with_regions": with_regions, "without_region": without_region}


async def overview(db: AsyncSession, feed: FeedFilter, viewer: Viewer, key_events: int) -> dict[str, Any]:
    """Сводка для главной: счетчики, главное в моем регионе и по стране, тенденции недели и прошлые дни."""
    total, high = (
        await db.execute(
            apply_filter(
                select(func.count(News.id), func.count(News.id).filter(my_score(viewer.region) >= HIGH_SCORE)),
                feed,
                viewer,
            )
        )
    ).one()
    region = await db.get(Region, viewer.region)
    return {
        "total": total,
        "high": high,
        "region": {"code": region.code, "name": region.name} if region else None,
        "task": viewer.task or None,
        "task_events": await task_news(db, feed, viewer, key_events),
        "key_events": await key_news(db, feed, viewer, key_events),
        "region_events": await key_news(db, feed, viewer, key_events, only_region=True),
        "country_events": await key_news(db, feed, viewer, key_events, general=True),
        "trends": await weekly_trends(db, viewer),
        "days": await past_days(db, feed, viewer),
    }


def local_day(feed: FeedFilter):
    """День публикации в часовом поясе пользователя."""
    return func.date(func.timezone("UTC", News.published_at + timedelta(minutes=feed.utc_offset)))


async def key_news(db: AsyncSession, feed: FeedFilter, viewer: Viewer, limit: int,
                   only_region: bool = False, general: bool = False) -> list[dict]:
    """Ключевые события периода: сначала больший балл, при равенстве новые.

    Если период длиннее дня, сначала идет самое важное из каждого дня, потом второе по важности и так далее.
    Иначе за неделю показывались бы те же свежие важные новости, что и за сегодня (#30, п.2).
    only_region – только статьи моего региона (главное в регионе); general – по общему баллу, без статей
    о загранице (главное по стране). Иначе – по моему баллу.
    """
    value = func.coalesce(News.priority_score if general else my_score(viewer.region), 0)
    order = (value.desc(), News.published_at.desc(), News.id.desc())
    day_rank = func.row_number().over(partition_by=local_day(feed), order_by=order).label("day_rank")
    stmt = apply_filter(feed_select(viewer, value.label("rank_score"), day_rank), feed, viewer)
    if only_region:
        stmt = stmt.where(viewer.region == any_(News.regions))
    if general:
        stmt = stmt.where(or_(News.abroad.is_(None), News.abroad != "only"))
    ranked = stmt.subquery()
    columns = [column for column in ranked.c if column.key not in ("rank_score", "day_rank")]
    result = await db.execute(
        select(*columns)
        .order_by(ranked.c.day_rank, ranked.c.rank_score.desc(), ranked.c.published_at.desc(), ranked.c.id.desc())
        .limit(limit)
    )
    return await attach_topics(db, rows(result))


async def task_news(db: AsyncSession, feed: FeedFilter, viewer: Viewer, limit: int) -> list[dict]:
    """Статьи периода по текущей задаче пользователя: близость к ней от TASK_RELEVANCE_MIN, самые близкие первыми."""
    if viewer.task_embedding is None:
        return []
    distance = News.embedding.cosine_distance(viewer.task_embedding)
    stmt = (
        apply_filter(feed_select(viewer), feed, viewer)
        .where(News.embedding.is_not(None), distance <= 1 - TASK_RELEVANCE_MIN)
        .order_by(distance, News.published_at.desc())
        .limit(limit)
    )
    return await attach_topics(db, rows(await db.execute(stmt)))


async def top_topics(db: AsyncSession, feed: FeedFilter, viewer: Viewer, limit: int) -> list[dict[str, Any]]:
    """Самые частые темы статей за период: категории главной и фильтр «Событий»."""
    count = func.count(NewsTopic.news_id).label("count")
    stmt = (
        apply_filter(
            select(Topic.id, Topic.name, count)
            .select_from(NewsTopic)
            .join(Topic, Topic.id == NewsTopic.topic_id)
            .join(News, News.id == NewsTopic.news_id),
            FeedFilter(**{**feed.__dict__, "topic_ids": []}),
            viewer,
        )
        .group_by(Topic.id, Topic.name)
        .order_by(count.desc(), Topic.name)
        .limit(limit)
    )
    return rows(await db.execute(stmt))


async def weekly_trends(db: AsyncSession, viewer: Viewer) -> list[dict[str, Any]]:
    """Темы, по которым за последние 7 дней статей больше, чем за 7 дней до того."""
    now = datetime.now(timezone.utc)
    week_ago = now - timedelta(days=7)
    stmt = (
        select(
            Topic.id,
            Topic.name,
            func.count().filter(News.published_at >= week_ago).label("now"),
            func.count().filter(News.published_at < week_ago).label("before"),
        )
        .select_from(NewsTopic)
        .join(Topic, Topic.id == NewsTopic.topic_id)
        .join(News, News.id == NewsTopic.news_id)
        .where(News.published_at >= now - timedelta(days=14), News.published_at <= now)
        .group_by(Topic.id, Topic.name)
    )
    if viewer.hidden_sources:
        stmt = stmt.where(News.source_id.not_in(viewer.hidden_sources))
    trends = [
        {"id": topic_id, "name": name, "now": now_count, "before": before_count}
        for topic_id, name, now_count, before_count in await db.execute(stmt)
        if now_count >= TREND_MIN and now_count > before_count
    ]
    return sorted(trends, key=lambda trend: (-trend["now"], trend["name"]))[:TRENDS_LIMIT]


async def past_days(db: AsyncSession, feed: FeedFilter, viewer: Viewer) -> list[dict[str, Any]]:
    """Последние прошлые дни (до сегодняшнего), за которые есть статьи: для архива сводок."""
    today = datetime.now(feed.tz).date()
    today_start = feed.day_start(today)
    day = local_day(feed).label("day")
    stmt = (
        select(day, func.count(News.id), func.count(News.id).filter(my_score(viewer.region) >= HIGH_SCORE))
        .where(
            News.published_at < today_start,
            News.published_at >= today_start - timedelta(days=ARCHIVE_LOOKBACK_DAYS),
        )
        .group_by(day)
        .order_by(day.desc())
        .limit(ARCHIVE_DAYS)
    )
    if viewer.hidden_sources:
        stmt = stmt.where(News.source_id.not_in(viewer.hidden_sources))
    return [{"date": value, "total": total, "high": high} for value, total, high in await db.execute(stmt)]

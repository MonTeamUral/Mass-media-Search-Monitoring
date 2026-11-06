"""Лента новостей для экранов кабинета: отбор по периоду, источнику, приоритету, словам и темам и сводка для главной.

Раньше кабинет забирал 500 последних статей и считал все у себя, а статей собирается 300–900 в день, так что
500 не хватало даже на сутки. Теперь отбор и подсчеты идут здесь, а кабинет получает только нужную страницу.

Период задается днями пользователя: date_from и date_to включительно и utc_offset – смещение его часового пояса
в минутах (кабинет передает свое). Так «сегодня» на сервере совпадает с «сегодня» у пользователя.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import any_, case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import Industry, News, Source

EXCERPT_CHARS = 600
# тенденция недели: отрасль, по которой за 7 дней статей не меньше TREND_MIN и больше, чем за 7 дней до того
TREND_MIN = 2
# «Прочее» – статьи, которым модель не нашла отрасли; тенденцией это не бывает
TREND_SKIP = {"other"}
# сколько прошлых дней со статьями показывать в архиве сводок и как далеко назад их искать
ARCHIVE_DAYS = 3
ARCHIVE_LOOKBACK_DAYS = 30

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
    News.priority_reasons,
    News.priority_factors,
    News.summary_check,
    News.summary_issues,
    IMAGE_URL,
)

# сначала высокий приоритет, потом средний, низкий и еще не посчитанный
PRIORITY_RANK = case({"high": 0, "medium": 1, "low": 2}, value=News.priority, else_=3)
# Внутри приоритета ключевые события идут по сумме баллов признаков. Баллы как в ai-worker/app/priority.py
# (WEIGHTS): если меняете их там, поменяйте и здесь.
FACTOR_WEIGHTS = {"government": 2, "macro": 2, "region": 2, "scale": 2, "official": 1, "private": -4}
FACTOR_SCORE = sum(
    case((literal(factor) == any_(News.priority_factors), weight), else_=0) for factor, weight in FACTOR_WEIGHTS.items()
)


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
    # темы, организации и отрасли: подходит статья, где встречается хотя бы одна
    topics: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise InvalidPeriod()

    @property
    def tz(self) -> timezone:
        return timezone(timedelta(minutes=self.utc_offset))

    def day_start(self, day: date) -> datetime:
        return datetime.combine(day, time.min, self.tz)


def searchable_text():
    """Текст, в котором ищутся слова и темы: заголовок, выжимка (или начало статьи) и названия отраслей.

    Так же раньше искал сам кабинет, поэтому темы из дерева тем находят те же статьи.
    """
    industries = (
        select(func.string_agg(Industry.name, " "))
        .where(Industry.code == any_(News.industry_codes))
        .scalar_subquery()
    )
    summary = func.coalesce(News.summary, func.left(News.content, EXCERPT_CHARS))
    return func.lower(News.title + " " + summary + " " + func.coalesce(industries, ""))


def apply_filter(stmt, feed: FeedFilter):
    if feed.date_from:
        stmt = stmt.where(News.published_at >= feed.day_start(feed.date_from))
    if feed.date_to:
        stmt = stmt.where(News.published_at < feed.day_start(feed.date_to + timedelta(days=1)))
    if feed.source_id:
        stmt = stmt.where(News.source_id == feed.source_id)
    if feed.priority:
        stmt = stmt.where(News.priority == feed.priority)
    words = feed.q.strip().lower()
    text = searchable_text()
    if words:
        stmt = stmt.where(text.contains(words, autoescape=True))
    topics = [topic.strip().lower() for topic in feed.topics if topic.strip()]
    if topics:
        stmt = stmt.where(or_(*(text.contains(topic, autoescape=True) for topic in topics)))
    return stmt


def rows(result) -> list[dict]:
    return [dict(row._mapping) for row in result]


async def news_page(db: AsyncSession, feed: FeedFilter, limit: int, offset: int) -> dict[str, Any]:
    """Страница ленты, новые сверху, и сколько всего статей подходит под отбор."""
    total = await db.scalar(apply_filter(select(func.count(News.id)), feed))
    stmt = (
        apply_filter(select(*LIST_COLUMNS).join(Source, Source.id == News.source_id), feed)
        .order_by(News.published_at.desc(), News.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return {"items": rows(await db.execute(stmt)), "total": total}


async def overview(db: AsyncSession, feed: FeedFilter, key_events: int) -> dict[str, Any]:
    """Сводка для главной: сколько статей и важных за период, ключевые события, тенденции недели и прошлые дни."""
    total, high = (
        await db.execute(
            apply_filter(select(func.count(News.id), func.count(News.id).filter(News.priority == "high")), feed)
        )
    ).one()
    return {
        "total": total,
        "high": high,
        "key_events": await key_news(db, feed, key_events),
        "trends": await weekly_trends(db, feed.topics),
        "days": await past_days(db, feed),
    }


def local_day(feed: FeedFilter):
    """День публикации в часовом поясе пользователя."""
    return func.date(func.timezone("UTC", News.published_at + timedelta(minutes=feed.utc_offset)))


async def key_news(db: AsyncSession, feed: FeedFilter, limit: int) -> list[dict]:
    """Ключевые события периода: приоритет, баллы признаков, свежесть.

    Если период длиннее дня, сначала идет самое важное из каждого дня, потом второе по важности и так далее.
    Иначе за неделю показывались бы те же свежие важные новости, что и за сегодня (#30, п.2): баллы у многих
    статей одинаковые, и при равенстве побеждает свежесть. Для одного дня порядок обычный.
    """
    order = (PRIORITY_RANK, FACTOR_SCORE.desc(), News.published_at.desc(), News.id.desc())
    day_rank = func.row_number().over(partition_by=local_day(feed), order_by=order).label("day_rank")
    ranked = apply_filter(
        select(*LIST_COLUMNS, PRIORITY_RANK.label("rank"), FACTOR_SCORE.label("score"), day_rank)
        .join(Source, Source.id == News.source_id),
        feed,
    ).subquery()
    columns = [column for column in ranked.c if column.key not in ("rank", "score", "day_rank")]
    stmt = (
        select(*columns)
        .order_by(ranked.c.day_rank, ranked.c.rank, ranked.c.score.desc(), ranked.c.published_at.desc(), ranked.c.id.desc())
        .limit(limit)
    )
    return rows(await db.execute(stmt))


async def weekly_trends(db: AsyncSession, topics: list[str]) -> list[dict[str, Any]]:
    """Отрасли, по которым за последние 7 дней статей больше, чем за 7 дней до того.

    Отрасли – это темы статей, их определяет модель. С темами из отбора тенденция сверяется по названию отрасли.
    """
    now = datetime.now(timezone.utc)
    week_ago = now - timedelta(days=7)
    recent = (
        select(func.unnest(News.industry_codes).label("code"), News.published_at)
        .where(News.published_at >= now - timedelta(days=14), News.published_at <= now)
        .subquery()
    )
    counts = await db.execute(
        select(
            recent.c.code,
            func.count().filter(recent.c.published_at >= week_ago).label("now"),
            func.count().filter(recent.c.published_at < week_ago).label("before"),
        ).group_by(recent.c.code)
    )
    names = dict((await db.execute(select(Industry.code, Industry.name))).all())
    wanted = [topic.strip().lower() for topic in topics if topic.strip()]
    trends = []
    for code, now_count, before_count in counts:
        name = names.get(code, code)
        if code in TREND_SKIP or now_count < TREND_MIN or now_count <= before_count:
            continue
        if wanted and not any(topic in name.lower() for topic in wanted):
            continue
        trends.append({"code": code, "industry": name, "now": now_count, "before": before_count})
    return sorted(trends, key=lambda trend: trend["now"], reverse=True)


async def past_days(db: AsyncSession, feed: FeedFilter) -> list[dict[str, Any]]:
    """Последние прошлые дни (до сегодняшнего), за которые есть статьи: для архива сводок."""
    today = datetime.now(feed.tz).date()
    today_start = feed.day_start(today)
    day = local_day(feed).label("day")
    result = await db.execute(
        select(day, func.count(News.id), func.count(News.id).filter(News.priority == "high"))
        .where(
            News.published_at < today_start,
            News.published_at >= today_start - timedelta(days=ARCHIVE_LOOKBACK_DAYS),
        )
        .group_by(day)
        .order_by(day.desc())
        .limit(ARCHIVE_DAYS)
    )
    return [{"date": value, "total": total, "high": high} for value, total, high in result]

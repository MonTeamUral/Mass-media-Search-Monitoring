"""Лента новостей для экранов кабинета: отбор, приоритет для пользователя, темы и сводка для главной.

Раньше кабинет забирал 500 последних статей и считал все у себя, а статей собирается 300–900 в день, так что
500 не хватало даже на сутки. Теперь отбор и подсчеты идут здесь, а кабинет получает только нужную страницу.

Период задается днями пользователя: date_from и date_to включительно и utc_offset – смещение его часового пояса
в минутах (кабинет передает свое). Так «сегодня» на сервере совпадает с «сегодня» у пользователя.

Два разных балла 1–10:
- важность – насколько значимо само событие, одна для всех. Ее считает ai-worker (ai-worker/app/priority.py):
  для страны (priority_score) и для региона статьи (priority_score_local);
- для вас (my_priority_score) – насколько статья нужна именно этому пользователю: близость к его задаче,
  его регион и его сфера, с поправкой на важность. Считается здесь при каждом запросе (my_score).
Раньше «для меня» было той же важностью, только для статей своего региона, и задачу не учитывало:
региональные новости не по задаче получали 10.

Текущая задача пользователя из личного кабинета хранится вместе с вектором (user_config.task_embedding).
Статьи по задаче – статьи периода, близкие к ней по смыслу: на главной они идут отдельным блоком, в сводке ИИ
по ним пишется свой раздел.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import Float, Integer, Numeric, Text, and_, any_, case, cast, exists, false, func, literal, null, or_, select, update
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
# Тенденция – тема, доля статей о которой за неделю выросла хотя бы в TREND_GROWTH раз. Доля, а не число статей:
# 9 ноября подключили местные источники всех регионов, статей в день стало в 20 раз больше, и по числу статей
# «росли» все темы. Недели сравнимы, если неделей ранее статей было не меньше TREND_COMPARABLE от этой недели;
# иначе вместо тенденций – самые частые темы недели, без сравнения
TREND_GROWTH = 1.2
TREND_COMPARABLE = 0.5
# сколько прошлых дней со статьями показывать в архиве сводок и как далеко назад их искать
ARCHIVE_DAYS = 3
ARCHIVE_LOOKBACK_DAYS = 30
# Статья по задаче – близость к вектору задачи от этого порога. Подобрано 11 ноября для EmbeddingsGigaR
# на задаче о топливном кризисе и атаках на НПЗ: за неделю около 40 статей от 0,70, среди них ограничения
# «Роснефти» на продажу бензина (0,71); у случайных статей близость около 0,57
TASK_RELEVANCE_MIN = 0.70

# Шкала близости к задаче своя у каждого пользователя: у задачи «IT-отрасль» 99-й процентиль близости
# статей недели 0,64, у задачи о НПЗ и беспилотниках – 0,69. Низ шкалы – 90-й процентиль за неделю
# (случайные статьи ниже), верх – 99,9-й (около 10 статей в неделю точно по задаче).
TASK_SCALE_DAYS = 7
TASK_SCALE_LOW_PERCENTILE = 0.9
TASK_SCALE_HIGH_PERCENTILE = 0.999
TASK_SCALE_MAX_AGE = timedelta(hours=24)
# если статей с векторами меньше, процентили ненадежны: шкала по умолчанию, подобрана на задаче о НПЗ
TASK_SCALE_MIN_ARTICLES = 200
TASK_SCALE_DEFAULT = (0.60, 0.74)
TASK_SCALE_LOW_FLOOR = 0.55
TASK_SCALE_MIN_SPAN = 0.06
# в блок «По вашей задаче» идут статьи от этой доли шкалы (TASK_RELEVANCE_MIN – прежний общий порог)
TASK_BLOCK_MIN = 0.6
# статья «о моем регионе», если регионов у нее не больше трех: обзоры со списком из 10 регионов не о каждом
MY_REGION_MAX_REGIONS = 3
# вклад в «для вас»: задача – до 1, свой регион – 0,6, своя сфера – 0,45 (берется наибольший)
REGION_WEIGHT = 0.6
SPHERE_WEIGHT = 0.45
# важность статьи, которую модель не оценила (отказалась отвечать на войну и политику)
UNKNOWN_IMPORTANCE = 4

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
    News.priority_score_local,
    func.coalesce(News.coverage, 1).label("coverage"),
    News.priority_estimated,
    News.priority_answers["decision"].astext.label("priority_decision"),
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
    """Кто смотрит: регион, сфера, скрытые источники и текущая задача с вектором и шкалой близости к ней."""
    region: str
    hidden_sources: list[int] = field(default_factory=list)
    user_id: int | None = None
    task: str = ""
    task_embedding: list[float] | None = None
    industry: str | None = None
    task_low: float = TASK_SCALE_DEFAULT[0]
    task_high: float = TASK_SCALE_DEFAULT[1]

    @property
    def sphere(self) -> str | None:
        """Сфера из кабинета; «Прочее» сферой не считается."""
        return self.industry if self.industry and self.industry != "other" else None

    @property
    def personalized(self) -> bool:
        """Есть ли, по чему считать «для вас»: задача или сфера. Без них «для вас» – важность с учетом региона."""
        return self.task_embedding is not None or self.sphere is not None


async def task_scale(db: AsyncSession, task_embedding: list[float]) -> tuple[float, float]:
    """Шкала близости к задаче по статьям последней недели: (низ, верх)."""
    similarity = (1 - News.embedding.cosine_distance(task_embedding)).label("similarity")
    recent = (
        select(similarity)
        .where(News.embedding.is_not(None),
               News.published_at >= datetime.now(timezone.utc) - timedelta(days=TASK_SCALE_DAYS))
        .subquery()
    )
    count, low, high = (
        await db.execute(
            select(
                func.count(),
                func.percentile_cont(TASK_SCALE_LOW_PERCENTILE).within_group(recent.c.similarity),
                func.percentile_cont(TASK_SCALE_HIGH_PERCENTILE).within_group(recent.c.similarity),
            )
        )
    ).one()
    if count < TASK_SCALE_MIN_ARTICLES:
        return TASK_SCALE_DEFAULT
    low = max(float(low), TASK_SCALE_LOW_FLOOR)
    return low, max(float(high), low + TASK_SCALE_MIN_SPAN)


async def load_viewer(db: AsyncSession, user_id: int | None) -> Viewer:
    if user_id is None:
        return Viewer(region=settings.default_region)
    config = await db.get(UserConfig, user_id)
    hidden = (await db.scalars(select(UserHiddenSource.source_id).where(UserHiddenSource.user_id == user_id))).all()
    viewer = Viewer(region=settings.default_region, hidden_sources=list(hidden), user_id=user_id)
    if config is None:
        return viewer
    viewer.region = config.region_code or settings.default_region
    viewer.task = config.task_text or ""
    viewer.industry = config.industry_code
    # вектора нет, если при сохранении задачи embedder был недоступен: тогда статей по задаче не будет
    if config.task_embedding is not None:
        viewer.task_embedding = list(config.task_embedding)
        stale = config.task_sim_at is None or config.task_sim_at < datetime.now(timezone.utc) - TASK_SCALE_MAX_AGE
        if stale or config.task_sim_low is None or config.task_sim_high is None:
            low, high = await task_scale(db, viewer.task_embedding)
            await db.execute(
                update(UserConfig).where(UserConfig.user_id == user_id)
                .values(task_sim_low=low, task_sim_high=high, task_sim_at=func.now())
            )
            await db.commit()
        else:
            low, high = config.task_sim_low, config.task_sim_high
        viewer.task_low, viewer.task_high = low, high
    return viewer


def region_match(region: str):
    """Статья о регионе: он среди регионов статьи, и их не больше MY_REGION_MAX_REGIONS."""
    return and_(literal(region) == any_(News.regions), func.cardinality(News.regions) <= MY_REGION_MAX_REGIONS)


def regional_importance(region: str):
    """Важность с учетом региона: для статьи о нем – балл для региона, иначе для страны."""
    return case(
        (region_match(region), func.coalesce(News.priority_score_local, News.priority_score)),
        else_=News.priority_score,
    )


def task_scope(viewer: Viewer):
    """Статья годится для блока «По вашей задаче»: о моем регионе или всероссийская.

    Не годятся местные новости других регионов (статьи их местных источников) и статьи только о загранице:
    у сервера свой местный источник в каждом регионе, и новость ЛНР о ремонте дороги близка к задаче о дорогах
    так же, как новость о своем регионе. Новость всероссийского СМИ о другом регионе остается: раз о ней пишут
    федеральные СМИ, событие заметное.
    """
    other_region_sources = select(Source.id).where(Source.region_code.is_not(None), Source.region_code != viewer.region)
    return or_(
        region_match(viewer.region),
        and_(News.source_id.not_in(other_region_sources), or_(News.abroad.is_(None), News.abroad != "only")),
    )


def task_block(viewer: Viewer):
    """Статья по задаче: от TASK_BLOCK_MIN по шкале задачи и о моем регионе или всероссийская (task_scope)."""
    if viewer.task_embedding is None:
        return false()
    threshold = viewer.task_low + TASK_BLOCK_MIN * (viewer.task_high - viewer.task_low)
    return and_(
        News.embedding.is_not(None),
        News.embedding.cosine_distance(viewer.task_embedding) <= 1 - threshold,
        task_scope(viewer),
    )


def task_match(viewer: Viewer):
    """Близость статьи к задаче по шкале пользователя, 0..1; null, если задачи нет."""
    if viewer.task_embedding is None:
        return null()
    similarity = 1 - News.embedding.cosine_distance(viewer.task_embedding)
    share = (similarity - viewer.task_low) / (viewer.task_high - viewer.task_low)
    return func.least(literal(1.0), func.greatest(literal(0.0), share))


def sphere_match(viewer: Viewer):
    if viewer.sphere is None:
        return false()
    return literal(viewer.sphere) == any_(News.industry_codes)


def my_score(viewer: Viewer):
    """«Для вас» 1–10: насколько статья нужна именно этому пользователю.

    Близость к задаче (до 1), свой регион (0,6) или своя сфера (0,45) – берется наибольшее, и умножается
    на важность: 1 + 9 × нужность × (0,35 + 0,65 × важность / 10). Статья по задаче и важная – 9–10,
    по задаче, но мелкая – 5–7, о своем регионе не по задаче – 3–6. Ничего общего с пользователем – 1–3,
    сколько бы ни была важна (1 + 0,2 × важность). Без задачи и сферы – важность с учетом региона, как раньше.
    """
    if not viewer.personalized:
        return regional_importance(viewer.region)
    in_region = region_match(viewer.region)
    relevance = func.greatest(
        func.coalesce(task_match(viewer), literal(0.0)) if viewer.task_embedding is not None else literal(0.0),
        case((in_region, literal(REGION_WEIGHT)), else_=literal(0.0)),
        case((sphere_match(viewer), literal(SPHERE_WEIGHT)), else_=literal(0.0)),
    )
    importance = cast(
        func.coalesce(
            case((in_region, func.coalesce(News.priority_score_local, News.priority_score)), else_=News.priority_score),
            UNKNOWN_IMPORTANCE,
        ),
        Float,
    )
    value = func.greatest(
        1 + 9 * relevance * (0.35 + 0.065 * importance),
        1 + 0.2 * cast(func.coalesce(News.priority_score, 0), Float),
    )
    score = func.least(10, func.greatest(1, cast(func.round(cast(value, Numeric)), Integer)))
    # еще не обработанная статья: ни вектора, ни важности
    return case((and_(News.embedding.is_(None), News.priority_score.is_(None)), null()), else_=score)


def list_columns(viewer: Viewer) -> tuple:
    task = task_match(viewer)
    return (
        *LIST_COLUMNS,
        my_score(viewer).label("my_priority_score"),
        (cast(func.round(cast(task, Numeric), 2), Float) if viewer.task_embedding is not None
         else cast(null(), Float)).label("my_task_match"),
        region_match(viewer.region).label("my_region"),
        sphere_match(viewer).label("my_sphere"),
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
    # только статьи по моей задаче, как в блоке «По вашей задаче» на главной
    task: bool = False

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
    if feed.task:
        stmt = stmt.where(task_block(viewer))
    if feed.min_score:
        value = my_score(viewer) if feed.score == "mine" else News.priority_score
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

    sort: new – новые сверху; mine – сначала больший балл «для вас»; general – сначала важные события;
    important – как mine или general по feed.score. При равенстве новые.
    """
    total = await db.scalar(apply_filter(select(func.count(News.id)), feed, viewer))
    order = (News.published_at.desc(), News.id.desc())
    if sort == "important":
        sort = feed.score
    if sort in ("mine", "general"):
        score = my_score(viewer) if sort == "mine" else News.priority_score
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

    Балл – «для вас» или важность, как в отборе (feed.score): по нему же карта рисует числа и цвета точек.
    """
    score = my_score(viewer) if feed.score == "mine" else News.priority_score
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
                News.priority_score, my_score(viewer).label("my_priority_score"),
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
    total, high, important = (
        await db.execute(
            apply_filter(
                select(
                    func.count(News.id),
                    func.count(News.id).filter(my_score(viewer) >= HIGH_SCORE),
                    func.count(News.id).filter(News.priority_score >= HIGH_SCORE),
                ),
                feed,
                viewer,
            )
        )
    ).one()
    region = await db.get(Region, viewer.region)
    trends, comparable = await weekly_trends(db, viewer)
    return {
        "total": total,
        "high": high,
        "important": important,
        "region": {"code": region.code, "name": region.name} if region else None,
        "task": viewer.task or None,
        "task_events": await task_news(db, feed, viewer, key_events),
        "key_events": await key_news(db, feed, viewer, key_events),
        "region_events": await key_news(db, feed, viewer, key_events, only_region=True),
        "country_events": await key_news(db, feed, viewer, key_events, general=True),
        "trends": trends,
        "trends_comparable": comparable,
        "days": await past_days(db, feed, viewer),
    }


def local_day(feed: FeedFilter):
    """День публикации в часовом поясе пользователя."""
    return func.date(func.timezone("UTC", News.published_at + timedelta(minutes=feed.utc_offset)))


async def key_news(db: AsyncSession, feed: FeedFilter, viewer: Viewer, limit: int,
                   only_region: bool = False, general: bool = False, importance: bool = False) -> list[dict]:
    """Ключевые события периода: сначала больший балл, при равенстве новые.

    Если период длиннее дня, сначала идет самое важное из каждого дня, потом второе по важности и так далее.
    Иначе за неделю показывались бы те же свежие важные новости, что и за сегодня (#30, п.2).
    only_region – статьи о моем регионе по важности для региона (главное в регионе); general – по важности
    для страны, без статей о загранице (главное по стране); importance – по важности с учетом моего региона
    (главное за период в сводке ИИ: статьи по задаче идут в ней отдельным разделом). Иначе – по баллу «для вас».
    """
    if only_region:
        value = func.coalesce(News.priority_score_local, News.priority_score, 0)
    elif importance:
        value = func.coalesce(regional_importance(viewer.region), 0)
    else:
        value = func.coalesce(News.priority_score if general else my_score(viewer), 0)
    order = (value.desc(), News.published_at.desc(), News.id.desc())
    day_rank = func.row_number().over(partition_by=local_day(feed), order_by=order).label("day_rank")
    stmt = apply_filter(feed_select(viewer, value.label("rank_score"), day_rank), feed, viewer)
    if only_region:
        stmt = stmt.where(region_match(viewer.region))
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
    """Статьи периода по текущей задаче пользователя (task_block), сначала больший балл «для вас» (близость
    и важность), при равенстве ближе к задаче."""
    if viewer.task_embedding is None:
        return []
    distance = News.embedding.cosine_distance(viewer.task_embedding)
    stmt = (
        apply_filter(feed_select(viewer), feed, viewer)
        .where(task_block(viewer))
        .order_by(my_score(viewer).desc().nulls_last(), distance, News.published_at.desc())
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


async def weekly_trends(db: AsyncSession, viewer: Viewer) -> tuple[list[dict[str, Any]], bool]:
    """Тенденции недели и можно ли сравнивать недели.

    Недели сравнимы (TREND_COMPARABLE) – темы, доля статей о которых за последние 7 дней выросла хотя бы
    в TREND_GROWTH раз против 7 дней до того; change – рост доли в процентах, null – неделей ранее статей
    по теме не было. Несравнимы – самые частые темы недели без сравнения, change null.
    """
    now = datetime.now(timezone.utc)
    week_ago = now - timedelta(days=7)
    window = and_(News.published_at >= now - timedelta(days=14), News.published_at <= now)
    hidden = News.source_id.not_in(viewer.hidden_sources) if viewer.hidden_sources else literal(True)
    total_now, total_before = (
        await db.execute(
            select(
                func.count().filter(News.published_at >= week_ago),
                func.count().filter(News.published_at < week_ago),
            ).where(window, hidden)
        )
    ).one()
    comparable = total_now > 0 and total_before >= TREND_COMPARABLE * total_now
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
        .where(window, hidden)
        .group_by(Topic.id, Topic.name)
    )
    trends = []
    for topic_id, name, now_count, before_count in await db.execute(stmt):
        if now_count < TREND_MIN:
            continue
        change = None
        if comparable and before_count:
            growth = (now_count / total_now) / (before_count / total_before)
            if growth < TREND_GROWTH:
                continue
            change = round((growth - 1) * 100)
        trends.append({"id": topic_id, "name": name, "now": now_count, "before": before_count, "change": change})
    trends.sort(key=lambda trend: (-trend["now"], trend["name"]))
    return trends[:TRENDS_LIMIT], comparable


async def past_days(db: AsyncSession, feed: FeedFilter, viewer: Viewer) -> list[dict[str, Any]]:
    """Последние прошлые дни (до сегодняшнего), за которые есть статьи: для архива сводок."""
    today = datetime.now(feed.tz).date()
    today_start = feed.day_start(today)
    day = local_day(feed).label("day")
    stmt = (
        select(day, func.count(News.id), func.count(News.id).filter(my_score(viewer) >= HIGH_SCORE))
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

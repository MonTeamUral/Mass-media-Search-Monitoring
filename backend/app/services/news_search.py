"""Поиск новостей для MCP-инструментов.

Схема поиска:
1. вектор запроса через embedder;
2. около 50 ближайших новостей по косинусному расстоянию (индекс HNSW в pgvector),
   с фильтрами: status = 'indexed', период и, если сервер учитывает фокус (search_use_focus), отрасль пользователя;
3. пересортировка: близость к запросу, близость к задаче пользователя (только с search_use_focus) и свежесть
   (веса в config);
4. лучшие N.

Без search_use_focus поиск идет по всем новостям, а фокус пользователя приходит в ответе: отбирает и сортирует
по нему сам ИИ-ассистент, сверяя с отраслями статей (поле industries).
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Industry, News, Source, UserConfig
from app.services.embeddings import EmbeddingsClient
from app.services.news_feed import HIGH_SCORE, regional_importance

# «средний» приоритет для include_medium: балл от 4
MEDIUM_SCORE = 4

# Новости российских СМИ: границы дней и даты в ответе — по Москве (UTC+3 без перехода на летнее время)
LOCAL_TZ = timezone(timedelta(hours=settings.search_timezone_offset_hours))
EXCERPT_CHARS = 300
TRUST_LABELS = {"official": "официальный источник", "media": "СМИ", "other": "прочий источник"}

NO_FOCUS_NOTE = (
    "Фокус пользователя не задан: поиск шел по всем отраслям. "
    "Отрасль и задачу пользователь может выбрать в личном кабинете."
)
CLIENT_FOCUS_NOTE = (
    "Поиск шел по всем новостям, фокус пользователя на выдачу не влиял: отбирай и сортируй по нему сам, "
    "ставь выше статьи его отрасли (поле industries) и близкие к его задаче."
)

# колонки статьи в ответах инструментов
ARTICLE_COLUMNS = (
    News.id,
    News.title,
    News.url,
    News.summary,
    News.summary_check,
    News.content,
    News.published_at,
    News.industry_codes,
    News.priority,
    News.priority_score,
    News.priority_score_local,
    News.regions,
    News.abroad,
    News.priority_reasons,
    Source.name.label("source"),
    Source.trust,
)


class SearchInputError(ValueError):
    """Неверные параметры поиска: текст ошибки показывается модели, чтобы она поправила вызов."""


@dataclass
class UserFocus:
    user_id: int
    industry_code: str | None
    industry_name: str | None
    task_text: str
    task_embedding: list[float] | None
    # мой регион из кабинета; None – регион по умолчанию
    region_code: str | None = None

    @property
    def region(self) -> str:
        return self.region_code or settings.default_region

    def info(self) -> dict[str, Any]:
        return {"industry": self.industry_name, "task": self.task_text or None}


async def load_focus(db: AsyncSession, user_id: int) -> UserFocus:
    """Фокус пользователя на момент запроса: изменения в кабинете сразу влияют на поиск."""
    row = (
        await db.execute(
            select(UserConfig, Industry.name)
            .outerjoin(Industry, Industry.code == UserConfig.industry_code)
            .where(UserConfig.user_id == user_id)
        )
    ).first()
    if row is None:
        return UserFocus(user_id, None, None, "", None)
    config, industry_name = row
    return UserFocus(
        user_id, config.industry_code, industry_name, config.task_text, config.task_embedding, config.region_code
    )


def resolve_period(date_from: date | None, date_to: date | None, default_days: int | None = None) -> tuple[date, date]:
    """Период поиска. По умолчанию – последние default_days (search_default_days) дней до сегодня."""
    if default_days is None:
        default_days = settings.search_default_days
    today = datetime.now(LOCAL_TZ).date()
    end = date_to or today
    start = date_from or end - timedelta(days=default_days)
    if start > end:
        raise SearchInputError(
            f"Начало периода ({start.isoformat()}) позже конца ({end.isoformat()}). Поменяйте даты местами."
        )
    return start, end


def period_bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """Начало первого дня и начало дня после последнего: конец периода включительно."""
    return datetime.combine(start, time.min, LOCAL_TZ), datetime.combine(end + timedelta(days=1), time.min, LOCAL_TZ)


def make_excerpt(content: str) -> str:
    """Начало текста статьи, обрезанное по слову."""
    plain = " ".join(content.split())
    if len(plain) <= EXCERPT_CHARS:
        return plain
    cut = plain[:EXCERPT_CHARS].rsplit(" ", 1)[0]
    return cut.rstrip(",.;:—-") + "…"


def to_local_iso(value: datetime) -> str:
    return value.astimezone(LOCAL_TZ).isoformat()


async def industry_names(db: AsyncSession) -> dict[str, str]:
    """Справочник отраслей: код -> название (в нем полтора десятка строк)."""
    return dict((await db.execute(select(Industry.code, Industry.name))).all())


def article_item(row, names: dict[str, str]) -> dict[str, Any]:
    """Статья в ответе инструмента, без текста."""
    return {
        "id": row.id,
        "title": row.title,
        "source": row.source,
        "source_trust": TRUST_LABELS.get(row.trust, row.trust),
        "published_at": to_local_iso(row.published_at),
        "url": row.url,
        # выжимку, в которой сверка нашла расхождения со статьей, не отдаем: опора на текст статьи
        "summary": row.summary if row.summary_check != "issues" else None,
        "summary_check": row.summary_check,
        "priority": row.priority,
        # приоритет 1–10: общий и для регионов статьи (regions – коды субъектов РФ)
        "priority_score": row.priority_score,
        "priority_score_for_regions": row.priority_score_local,
        "regions": list(row.regions),
        "abroad": row.abroad,
        "priority_reasons": list(row.priority_reasons),
        # по отраслям ассистент сверяет статью с фокусом пользователя
        "industries": sorted(names.get(code, code) for code in row.industry_codes),
    }


async def search_news(
    db: AsyncSession,
    embeddings: EmbeddingsClient,
    focus: UserFocus,
    query: str,
    date_from: date | None,
    date_to: date | None,
    limit: int,
) -> dict[str, Any]:
    query = query.strip()
    if not query:
        raise SearchInputError("Пустой запрос. Опишите словами, какие новости нужны.")
    limit = max(1, min(limit, settings.search_max_limit))
    start, end = resolve_period(date_from, date_to)
    use_focus = settings.search_use_focus

    # Векторы запроса и (если в базе его нет) задачи пользователя — одним запросом к embedder
    texts = [query]
    need_task_vector = use_focus and bool(focus.task_text) and focus.task_embedding is None
    if need_task_vector:
        texts.append(focus.task_text)
    vectors = await embeddings.embed(texts)
    query_vector = vectors[0]
    task_vector = None
    if use_focus:
        task_vector = vectors[1] if need_task_vector else focus.task_embedding

    # Кандидаты: ближайшие к запросу по косинусному расстоянию (оператор <=>, индекс HNSW)
    query_distance = News.embedding.cosine_distance(query_vector)
    columns = [*ARTICLE_COLUMNS, (1 - query_distance).label("sim_query")]
    if task_vector is not None:
        columns.append((1 - News.embedding.cosine_distance(task_vector)).label("sim_task"))

    start_at, end_at = period_bounds(start, end)
    stmt = (
        select(*columns)
        .join(Source, Source.id == News.source_id)
        .where(
            News.status == "indexed",
            News.embedding.is_not(None),
            News.published_at >= start_at,
            News.published_at < end_at,
        )
        .order_by(query_distance)  # именно по расстоянию — иначе индекс HNSW не используется
        .limit(settings.search_candidates)
    )
    if use_focus and focus.industry_code:
        # industry_codes @> ARRAY['energy'] — работает GIN-индекс по industry_codes
        stmt = stmt.where(News.industry_codes.contains([focus.industry_code]))

    # HNSW сначала находит ближайших, потом применяются фильтры. Итеративное сканирование (pgvector 0.8+)
    # продолжает поиск, пока не наберёт LIMIT строк, прошедших фильтры. SET LOCAL — только на эту транзакцию.
    await db.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    await db.execute(text(f"SET LOCAL hnsw.ef_search = {int(settings.search_ef_search)}"))
    rows = (await db.execute(stmt)).all()

    # Пересортировка: итоговая оценка — взвешенная сумма, нормированная в 0..1
    weight_query = settings.search_weight_query
    weight_task = settings.search_weight_task if task_vector is not None else 0.0
    weight_fresh = settings.search_weight_freshness
    weight_total = weight_query + weight_task + weight_fresh
    now = datetime.now(timezone.utc)

    scored = []
    for row in rows:
        age_days = max(0.0, (now - row.published_at).total_seconds() / 86400)
        freshness = 0.5 ** (age_days / settings.search_freshness_half_life_days)
        sim_task = row.sim_task if task_vector is not None else 0.0
        score = (weight_query * row.sim_query + weight_task * sim_task + weight_fresh * freshness) / weight_total
        scored.append((score, row))
    scored.sort(key=lambda item: item[0], reverse=True)

    names = await industry_names(db)
    results = [
        {
            **article_item(row, names),
            "excerpt": make_excerpt(row.content),
            "relevance": round(max(0.0, min(1.0, score)), 2),
        }
        for score, row in scored[:limit]
    ]

    response: dict[str, Any] = {
        "focus": focus.info(),
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "results": results,
    }
    notes = []
    if focus.industry_code is None:
        notes.append(NO_FOCUS_NOTE)
    elif not use_focus:
        notes.append(CLIENT_FOCUS_NOTE)
    if not results:
        notes.append(
            "За этот период подходящих новостей не нашлось. Можно расширить период (date_from, date_to) "
            "или переформулировать запрос."
        )
    if notes:
        response["note"] = " ".join(notes)
    return response


async def important_news(
    db: AsyncSession,
    focus: UserFocus,
    date_from: date | None,
    date_to: date | None,
    include_medium: bool,
    limit: int,
) -> dict[str, Any]:
    """Новости высокого (и, если нужно, среднего) приоритета для пользователя за период, по умолчанию за сегодня.

    Важность с учетом региона пользователя: для статьи о его регионе – балл для региона, иначе для страны.
    """
    start, end = resolve_period(date_from, date_to, default_days=0)
    start_at, end_at = period_bounds(start, end)
    score = regional_importance(focus.region)
    stmt = (
        select(*ARTICLE_COLUMNS)
        .join(Source, Source.id == News.source_id)
        .where(
            News.status == "indexed",
            score >= (MEDIUM_SCORE if include_medium else HIGH_SCORE),
            News.published_at >= start_at,
            News.published_at < end_at,
        )
        # сначала больший балл, при равенстве новые выше
        .order_by(score.desc(), News.published_at.desc())
        .limit(limit)
    )
    if settings.search_use_focus and focus.industry_code:
        stmt = stmt.where(News.industry_codes.contains([focus.industry_code]))
    rows = (await db.execute(stmt)).all()

    names = await industry_names(db)
    response: dict[str, Any] = {
        "focus": focus.info(),
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "results": [article_item(row, names) for row in rows],
    }
    notes = []
    if focus.industry_code is None:
        notes.append(NO_FOCUS_NOTE)
    elif not settings.search_use_focus:
        notes.append(CLIENT_FOCUS_NOTE)
    if not rows:
        notes.append(
            "Важных новостей за этот период нет. Можно расширить период или добавить средний приоритет "
            "(include_medium = true)."
        )
    if notes:
        response["note"] = " ".join(notes)
    return response


async def get_article(db: AsyncSession, news_id: int) -> dict[str, Any] | None:
    row = (
        await db.execute(
            select(*ARTICLE_COLUMNS, News.summary_issues)
            .join(Source, Source.id == News.source_id)
            .where(News.id == news_id)
        )
    ).first()
    if row is None:
        return None

    content = row.content or ""
    truncated = len(content) > settings.article_max_chars
    return {
        **article_item(row, await industry_names(db)),
        # в полном виде выжимка отдается всегда, расхождения со статьей – в summary_issues
        "summary": row.summary,
        "summary_issues": list(row.summary_issues),
        "content": content[: settings.article_max_chars] if truncated else content,
        "truncated": truncated,
    }

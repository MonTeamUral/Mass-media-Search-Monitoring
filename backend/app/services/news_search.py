"""Поиск новостей для MCP-инструментов.

Схема поиска:
1. вектор запроса через embedder;
2. около 50 ближайших новостей по косинусному расстоянию (индекс HNSW в pgvector),
   с фильтрами: status = 'indexed', период, отрасль пользователя;
3. пересортировка: близость к запросу, близость к задаче пользователя и свежесть (веса в config);
4. лучшие N.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Industry, News, Source, UserConfig
from app.services.embeddings import EmbeddingsClient

# Новости российских СМИ: границы дней и даты в ответе — по Москве (UTC+3 без перехода на летнее время)
LOCAL_TZ = timezone(timedelta(hours=settings.search_timezone_offset_hours))
EXCERPT_CHARS = 300


class SearchInputError(ValueError):
    """Неверные параметры поиска: текст ошибки показывается модели, чтобы она поправила вызов."""


@dataclass
class UserFocus:
    user_id: int
    industry_code: str | None
    industry_name: str | None
    task_text: str
    task_embedding: list[float] | None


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
    return UserFocus(user_id, config.industry_code, industry_name, config.task_text, config.task_embedding)


def resolve_period(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    """Период поиска. По умолчанию — последние search_default_days дней до сегодня."""
    today = datetime.now(LOCAL_TZ).date()
    end = date_to or today
    start = date_from or end - timedelta(days=settings.search_default_days)
    if start > end:
        raise SearchInputError(
            f"Начало периода ({start.isoformat()}) позже конца ({end.isoformat()}). Поменяйте даты местами."
        )
    return start, end


def make_excerpt(content: str) -> str:
    """Начало текста статьи, обрезанное по слову."""
    plain = " ".join(content.split())
    if len(plain) <= EXCERPT_CHARS:
        return plain
    cut = plain[:EXCERPT_CHARS].rsplit(" ", 1)[0]
    return cut.rstrip(",.;:—-") + "…"


def to_local_iso(value: datetime) -> str:
    return value.astimezone(LOCAL_TZ).isoformat()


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

    # Векторы запроса и (если в базе его нет) задачи пользователя — одним запросом к embedder
    texts = [query]
    need_task_vector = bool(focus.task_text) and focus.task_embedding is None
    if need_task_vector:
        texts.append(focus.task_text)
    vectors = await embeddings.embed(texts)
    query_vector = vectors[0]
    task_vector = vectors[1] if need_task_vector else focus.task_embedding

    # Кандидаты: ближайшие к запросу по косинусному расстоянию (оператор <=>, индекс HNSW)
    query_distance = News.embedding.cosine_distance(query_vector)
    columns = [
        News.id,
        News.title,
        News.url,
        News.summary,
        News.content,
        News.published_at,
        Source.name.label("source"),
        (1 - query_distance).label("sim_query"),
    ]
    if task_vector is not None:
        columns.append((1 - News.embedding.cosine_distance(task_vector)).label("sim_task"))

    start_at = datetime.combine(start, time.min, LOCAL_TZ)
    end_at = datetime.combine(end + timedelta(days=1), time.min, LOCAL_TZ)  # конец дня date_to включительно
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
    if focus.industry_code:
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

    results = [
        {
            "id": row.id,
            "title": row.title,
            "source": row.source,
            "published_at": to_local_iso(row.published_at),
            "url": row.url,
            "summary": row.summary,
            "excerpt": make_excerpt(row.content),
            "relevance": round(max(0.0, min(1.0, score)), 2),
        }
        for score, row in scored[:limit]
    ]

    response: dict[str, Any] = {
        "focus": {"industry": focus.industry_name, "task": focus.task_text or None},
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "results": results,
    }
    notes = []
    if focus.industry_code is None:
        notes.append(
            "Фокус пользователя не задан: поиск шёл по всем отраслям. "
            "Чтобы выдача учитывала отрасль и задачу, их можно выбрать в личном кабинете."
        )
    if not results:
        notes.append(
            "За этот период подходящих новостей не нашлось. Можно расширить период (date_from, date_to) "
            "или переформулировать запрос."
        )
    if notes:
        response["note"] = " ".join(notes)
    return response


async def get_article(db: AsyncSession, news_id: int) -> dict[str, Any] | None:
    row = (
        await db.execute(
            select(News, Source.name).join(Source, Source.id == News.source_id).where(News.id == news_id)
        )
    ).first()
    if row is None:
        return None
    news, source_name = row

    industries = []
    if news.industry_codes:
        industries = list(
            await db.scalars(select(Industry.name).where(Industry.code.in_(news.industry_codes)).order_by(Industry.name))
        )

    content = news.content or ""
    truncated = len(content) > settings.article_max_chars
    return {
        "id": news.id,
        "title": news.title,
        "source": source_name,
        "published_at": to_local_iso(news.published_at),
        "url": news.url,
        "industries": industries,
        "summary": news.summary,
        "content": content[: settings.article_max_chars] if truncated else content,
        "truncated": truncated,
    }

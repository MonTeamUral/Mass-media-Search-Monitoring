"""Аналитическая сводка за период (#30, п.3 и 13): выводы модели по самым важным статьям.

Backend отбирает статьи – главное по приоритету для меня, статьи по моей текущей задаче, главное в моем регионе
и по стране – и темы, по которым статей стало больше, нумерует статьи и просит модель написать выводы со ссылками
на номера. По задаче из личного кабинета модель пишет отдельный раздел. Ответ строго по
JSON-схеме, ссылки на несуществующие номера отбрасываются. Модель – та же, что у ассистента (LLM_BASE_URL,
LLM_MODEL, LLM_API_KEY): локальная или шлюз GigaChat, смотря что задано в настройках.

Если GigaChat отвечает шаблонным отказом (так он реагирует на военные и политические темы, а их много
в статьях по задаче об ударах по НПЗ), каждая статья проверяется отдельным коротким запросом, статьи
с отказом убираются, и сводка пишется по остальным. Если по одной ни одна не отказывает, сводка пишется
без статей по задаче.

Сводка пишется десятки секунд, поэтому хранится в памяти backend DIGEST_CACHE_SECONDS: главная и файл сводки
за тот же период ее не пересчитывают. Если модель не ответила, отдаются статьи без выводов (available = false).
"""

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Region
from app.services.assistant import SCREEN_MAX_TOKENS, is_refusal
from app.services.model_limit import ModelLimitReached, limit_message
from app.services.news_feed import FeedFilter, Viewer, key_news, task_news, weekly_trends

logger = logging.getLogger(__name__)

# сколько статей каждого блока идет модели: всего до 20, повторы убираются
KEY_ARTICLES = 8
TASK_ARTICLES = 6
REGION_ARTICLES = 4
COUNTRY_ARTICLES = 4
TREND_TOPICS = 5
ARTICLE_CHARS = 500
# сколько пунктов каждого раздела и ссылок у пункта оставлять
LIMITS = {"main": 5, "task": 3, "region": 3, "trends": 3, "watch": 3}
MAX_REFS = 3
# одновременных проверок статей на отказ модели: шлюз не любит частые запросы
SCREEN_CONCURRENCY = 4

PROMPT = """Ты аналитик органа власти. Тебе дают текущую задачу пользователя, самые важные статьи за период
с номерами в квадратных скобках, их важность (от 1 до 10) для страны и для региона статьи, насколько каждая
нужна пользователю (тоже от 1 до 10), и темы, по которым статей за неделю стало больше. Напиши аналитическую
сводку для руководителя строго по фактам этих статей.

Каждый пункт – одно-два предложения: вывод, а не пересказ заголовка. Что произошло и что это значит для страны
или региона, для бизнеса или жителей. Не добавляй цифры, даты, названия и события, которых нет в статьях.
Не пиши о приоритете и баллах: они нужны только, чтобы понять, что важнее.
В refs укажи номера статей, на которых основан пункт (от 1 до 3 номеров).

main – от 3 до 5 главных выводов периода, самые важные первыми.
task – до 3 пунктов о том, что в статьях важно для текущей задачи пользователя: что происходит по ее теме и что
из этого следует для задачи. Статьи по задаче помечены «по задаче». Если задача не задана или по ней в статьях
ничего нет, пустой список.
region – до 3 пунктов о регионе пользователя ({region}); если о нем в статьях ничего важного нет, пустой список.
trends – до 3 пунктов о темах, по которым статей стало больше: что за этим стоит; если тем нет, пустой список.
watch – от 1 до 3 пунктов: на что обратить внимание в ближайшее время (решения, которые вступят в силу, риски,
ожидаемые события), только если это прямо следует из статей.
Пиши на русском языке."""

POINT = {
    "type": "object",
    "properties": {"text": {"type": "string"}, "refs": {"type": "array", "items": {"type": "integer"}}},
    "required": ["text", "refs"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {name: {"type": "array", "items": POINT} for name in LIMITS},
    "required": list(LIMITS),
    "additionalProperties": False,
}

_cache: dict[tuple, tuple[float, dict]] = {}
_locks: dict[tuple, asyncio.Lock] = {}


def cache_key(feed: FeedFilter, viewer: Viewer) -> tuple:
    return (feed.date_from, feed.date_to, feed.utc_offset, tuple(sorted(feed.topic_ids)), viewer.region,
            tuple(sorted(viewer.hidden_sources)), viewer.task)


async def gather(db: AsyncSession, feed: FeedFilter, viewer: Viewer) -> tuple[list[dict], list[dict], set[int]]:
    """Статьи для сводки (главное, по задаче, мой регион, страна – без повторов), растущие темы и id статей по задаче."""
    task_block = await task_news(db, feed, viewer, TASK_ARTICLES)
    blocks = [
        await key_news(db, feed, viewer, KEY_ARTICLES, importance=True),
        task_block,
        await key_news(db, feed, viewer, REGION_ARTICLES, only_region=True),
        await key_news(db, feed, viewer, COUNTRY_ARTICLES, general=True),
    ]
    articles, seen = [], set()
    for block in blocks:
        for item in block:
            if item["id"] not in seen:
                seen.add(item["id"])
                articles.append(item)
    # тенденции – только если недели сравнимы: иначе «рост» значит лишь, что источников стало больше
    trends, comparable = await weekly_trends(db, viewer)
    trends = trends[:TREND_TOPICS] if comparable else []
    return articles, trends, {item["id"] for item in task_block}


def model_request(articles: list[dict], trends: list[dict], region: str, period: str,
                  region_names: dict[str, str], task: str = "", task_ids: set[int] | frozenset = frozenset()) -> str:
    parts = [f"Период: {period}. Регион пользователя: {region}.",
             f"Текущая задача пользователя: «{task}»." if task else "Текущая задача пользователя не задана.",
             "Статьи:"]
    for n, item in enumerate(articles, 1):
        regions = ", ".join(region_names.get(code, code) for code in item["regions"]) or "без региона"
        abroad = "; за рубежом" if item.get("abroad") in ("only", "affects_russia") else ""
        for_task = "; по задаче" if item["id"] in task_ids else ""
        text = (item.get("summary") or item.get("excerpt") or "")[:ARTICLE_CHARS]
        parts.append(
            f"[{n}] {item['title']} ({item['source']}, {item['published_at']:%d.%m.%Y}; важность для страны "
            f"{item.get('priority_score') or '–'}, для региона {item.get('priority_score_local') or '–'}; "
            f"для пользователя {item.get('my_priority_score') or '–'}; "
            f"регионы: {regions}{abroad}{for_task})\n{text}"
        )
    if trends:
        parts.append("Темы, по которым статей за неделю стало больше: " + "; ".join(
            f"{trend['name']} ({trend['now']}, неделей ранее {trend['before']})" for trend in trends))
    return "\n\n".join(parts)


def clean(raw: dict | None, count: int) -> dict[str, list[dict]] | None:
    """Пункты по схеме: без пустых, ссылки только на существующие номера, не больше LIMITS."""
    if not isinstance(raw, dict):
        return None
    result = {}
    for name, limit in LIMITS.items():
        points = []
        for point in raw.get(name) or []:
            text = str(point.get("text", "")).strip() if isinstance(point, dict) else ""
            refs = [ref for ref in dict.fromkeys(point.get("refs") or []) if isinstance(ref, int) and 1 <= ref <= count]
            if text:
                points.append({"text": text, "refs": refs[:MAX_REFS]})
        result[name] = points[:limit]
    return result if result["main"] else None


async def call_model(payload: dict) -> str | None:
    """Текст ответа модели; None, если она не ответила."""
    try:
        async with httpx.AsyncClient(timeout=settings.digest_timeout) as client:
            response = await client.post(
                settings.llm_base_url.rstrip("/") + "/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            )
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"] or ""
    except httpx.HTTPStatusError as exc:
        message = limit_message(exc.response.status_code, exc.response.text)
        if message:
            # лимит шлюза: ждать и повторять незачем, пользователь узнает причину (note)
            raise ModelLimitReached(message) from exc
        logger.warning("Сводка: модель не ответила: %r", exc)
        return None
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
        logger.warning("Сводка: модель не ответила: %r", exc)
        return None


async def ask_model(content: str, region: str) -> tuple[dict | None, bool]:
    """Сводка от модели по JSON-схеме и признак шаблонного отказа GigaChat.

    Сводка None, если модель не ответила, отказалась или ответила не по схеме.
    """
    text = await call_model({
        "model": settings.llm_model,
        "messages": [{"role": "system", "content": PROMPT.format(region=region)}, {"role": "user", "content": content}],
        "response_format": {"type": "json_schema", "json_schema": {"name": "digest", "schema": SCHEMA, "strict": True}},
        "temperature": 0.2,
    })
    if text is None:
        return None, False
    if is_refusal(text):
        return None, True
    try:
        return json.loads(text), False
    except ValueError as exc:
        logger.warning("Сводка: ответ модели не по схеме: %r", exc)
        return None, False


async def refused_articles(articles: list[dict], region: str, request) -> set[int]:
    """id статей, на которых модель отказывается: каждая проверяется отдельно, ответ – несколько токенов.

    request(items) – текст запроса сводки по этим статьям.
    """
    semaphore = asyncio.Semaphore(SCREEN_CONCURRENCY)

    async def refuses(item: dict) -> bool:
        async with semaphore:
            text = await call_model({
                "model": settings.llm_model,
                "messages": [{"role": "system", "content": PROMPT.format(region=region)},
                             {"role": "user", "content": request([item])}],
                "temperature": 0,
                "max_tokens": SCREEN_MAX_TOKENS,
            })
        return text is not None and is_refusal(text)

    checks = await asyncio.gather(*(refuses(item) for item in articles))
    return {item["id"] for item, refused in zip(articles, checks) if refused}


def period_label(feed: FeedFilter) -> str:
    if feed.date_from and feed.date_to and feed.date_from != feed.date_to:
        return f"{feed.date_from:%d.%m.%Y} – {feed.date_to:%d.%m.%Y}"
    day = feed.date_from or feed.date_to
    return f"{day:%d.%m.%Y}" if day else "все время"


async def build(db: AsyncSession, feed: FeedFilter, viewer: Viewer) -> dict[str, Any]:
    articles, trends, task_ids = await gather(db, feed, viewer)
    region = await db.get(Region, viewer.region)
    region_name = region.name if region else viewer.region
    codes = {code for item in articles for code in item["regions"]}
    names = dict((await db.execute(select(Region.code, Region.name).where(Region.code.in_(codes)))).all()) if codes else {}
    def request(items: list[dict]) -> str:
        return model_request(items, trends, region_name, period_label(feed), names, viewer.task, task_ids)

    points = None
    note = None
    try:
        points = await ask_points(articles, region_name, request, task_ids)
    except ModelLimitReached as exc:
        note = exc.message
    empty = {name: [] for name in LIMITS}
    renamed = {"region": "region_points", "task": "task_points"}
    return {
        "generated_at": datetime.now(timezone.utc),
        "region": {"code": region.code, "name": region.name} if region else None,
        "task": viewer.task or None,
        "available": points is not None,
        "note": note,
        "articles": [
            {"n": n, "id": item["id"], "title": item["title"], "source": item["source"], "url": item["url"],
             "published_at": item["published_at"], "priority_score": item["priority_score"],
             "my_priority_score": item["my_priority_score"]}
            for n, item in enumerate(articles, 1)
        ],
        **{renamed.get(name, name): value for name, value in (points or empty).items()},
    }


async def ask_points(articles: list[dict], region_name: str, request, task_ids) -> dict | None:
    """Выводы модели по статьям; при шаблонном отказе – без статей, на которые она отказывается отвечать.
    Лимит шлюза – ModelLimitReached."""
    points = None
    if articles:
        raw, refused = await ask_model(request(articles), region_name)
        if refused:
            dropped = await refused_articles(articles, region_name, request)
            # по одной ни одна статья не отказывает: убираются статьи по задаче, их темы чаще всего и причина
            if not dropped:
                dropped = task_ids
            logger.info("Сводка: модель отказалась, без %s статей из %s", len(dropped), len(articles))
            kept = [item for item in articles if item["id"] not in dropped]
            if kept and dropped:
                articles[:] = kept
                raw, _ = await ask_model(request(articles), region_name)
        points = clean(raw, len(articles))
    return points


async def digest(db: AsyncSession, feed: FeedFilter, viewer: Viewer) -> dict[str, Any]:
    """Сводка из кэша или новая. Одновременные запросы одной сводки ждут одну генерацию."""
    key = cache_key(feed, viewer)
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        cached = _cache.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        result = await build(db, feed, viewer)
        # сводку без выводов (модель не ответила) не держим долго: попробуем снова через минуту
        ttl = settings.digest_cache_seconds if result["available"] or not result["articles"] else 60
        _cache[key] = (time.monotonic() + ttl, result)
        return result

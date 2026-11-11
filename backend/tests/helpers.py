"""Помощники для тестов: регистрация, ключи, фокус, тестовые новости."""

from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import fake_vector

PASSWORD = "password123"
PRIORITY_SCORES = {"high": 8, "medium": 5, "low": 2}


async def register(client: httpx.AsyncClient, email: str = "user@example.ru") -> dict[str, str]:
    """Зарегистрировать пользователя и вернуть заголовки авторизации."""
    response = await client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def create_token(client: httpx.AsyncClient, headers: dict[str, str], name: str = "Ноутбук") -> dict:
    response = await client.post("/api/tokens", json={"name": name}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def set_focus(
    client: httpx.AsyncClient, headers: dict[str, str], industry: str | None, task: str, region: str | None = None
) -> dict:
    response = await client.put(
        "/api/focus", json={"industry_code": industry, "task_text": task, "region_code": region}, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


async def add_source(
    db: AsyncSession, name: str = "Тестовое агентство", enabled: bool = True, trust: str = "media",
    region: str | None = None,
) -> int:
    source_id = await db.scalar(
        text(
            "INSERT INTO sources (name, kind, url, enabled, trust, region_code) "
            "VALUES (:name, 'rss', :url, :enabled, :trust, :region) RETURNING id"
        ),
        {"name": name, "url": f"https://example.com/rss/{name}", "enabled": enabled, "trust": trust, "region": region},
    )
    await db.commit()
    return source_id


async def add_news(
    db: AsyncSession,
    source_id: int,
    title: str,
    industries: list[str],
    days_ago: float = 1,
    status: str = "indexed",
    content: str = "",
    priority: str | None = None,
    summary_check: str | None = None,
    summary_issues: list[str] | None = None,
    raw_key: str | None = None,
    url: str | None = None,
    image_url: str | None = None,
    content_html: str | None = None,
    score: int | None = None,
    score_local: int | None = None,
    regions: list[str] | None = None,
    abroad: str | None = None,
) -> int:
    """Новость сразу в виде, в каком её оставляет ai-worker. Вектор — поддельный, по заголовку.

    Без score балл берется по полосе priority: high – 8, medium – 5, low – 2.
    """
    if score is None and priority:
        score = PRIORITY_SCORES[priority]
    published_at = datetime.now(timezone.utc) - timedelta(days=days_ago)
    indexed = status == "indexed"
    news_id = await db.scalar(
        text(
            "INSERT INTO news (source_id, url, title, content, published_at, status, summary, industry_codes, "
            "embedding, indexed_at, priority, priority_reasons, summary_check, summary_issues, raw_key, image_url, "
            "content_html, priority_score, priority_score_local, regions, abroad) "
            "VALUES (:source_id, :url, :title, :content, :published_at, :status, :summary, :industries, "
            "CAST(:embedding AS halfvec), :indexed_at, :priority, :reasons, :summary_check, :summary_issues, :raw_key, "
            ":image_url, :content_html, :score, :score_local, :regions, :abroad) "
            "RETURNING id"
        ),
        {
            "source_id": source_id,
            "url": url or f"https://example.com/news/{title}",
            "title": title,
            "content": content or f"{title}. Подробности в тексте новости.",
            "published_at": published_at,
            "status": status,
            "summary": f"Выжимка: {title}" if indexed else None,
            "industries": industries,
            "embedding": str(fake_vector(title)) if indexed else None,
            "indexed_at": published_at if indexed else None,
            "priority": priority,
            "reasons": [f"Причина: {title}"] if priority else [],
            "summary_check": summary_check,
            "summary_issues": summary_issues or [],
            "raw_key": raw_key,
            "image_url": image_url,
            "content_html": content_html,
            "score": score,
            "score_local": score_local,
            "regions": regions or [],
            "abroad": abroad,
        },
    )
    await db.commit()
    return news_id


async def add_topic(db: AsyncSession, name: str, *news_ids: int) -> int:
    """Тема, как ее заводит ai-worker, и статьи с ней."""
    topic_id = await db.scalar(
        text("INSERT INTO topics (name) VALUES (:name) ON CONFLICT (name) DO UPDATE SET name = :name RETURNING id"),
        {"name": name},
    )
    for news_id in news_ids:
        await db.execute(
            text("INSERT INTO news_topics (news_id, topic_id) VALUES (:news, :topic)"), {"news": news_id, "topic": topic_id}
        )
    await db.commit()
    return topic_id

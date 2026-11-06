"""Помощники для тестов: регистрация, ключи, фокус, тестовые новости."""

from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import fake_vector

PASSWORD = "password123"


async def register(client: httpx.AsyncClient, email: str = "user@example.ru") -> dict[str, str]:
    """Зарегистрировать пользователя и вернуть заголовки авторизации."""
    response = await client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def create_token(client: httpx.AsyncClient, headers: dict[str, str], name: str = "Ноутбук") -> dict:
    response = await client.post("/api/tokens", json={"name": name}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def set_focus(client: httpx.AsyncClient, headers: dict[str, str], industry: str | None, task: str) -> dict:
    response = await client.put(
        "/api/focus", json={"industry_code": industry, "task_text": task}, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


async def add_source(
    db: AsyncSession, name: str = "Тестовое агентство", enabled: bool = True, trust: str = "media"
) -> int:
    source_id = await db.scalar(
        text(
            "INSERT INTO sources (name, kind, url, enabled, trust) "
            "VALUES (:name, 'rss', :url, :enabled, :trust) RETURNING id"
        ),
        {"name": name, "url": f"https://example.com/rss/{name}", "enabled": enabled, "trust": trust},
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
) -> int:
    """Новость сразу в виде, в каком её оставляет ai-worker. Вектор — поддельный, по заголовку."""
    published_at = datetime.now(timezone.utc) - timedelta(days=days_ago)
    indexed = status == "indexed"
    news_id = await db.scalar(
        text(
            "INSERT INTO news (source_id, url, title, content, published_at, status, summary, industry_codes, "
            "embedding, indexed_at, priority, priority_reasons, summary_check, summary_issues, raw_key, image_url, "
            "content_html) "
            "VALUES (:source_id, :url, :title, :content, :published_at, :status, :summary, :industries, "
            "CAST(:embedding AS vector), :indexed_at, :priority, :reasons, :summary_check, :summary_issues, :raw_key, "
            ":image_url, :content_html) "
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
        },
    )
    await db.commit()
    return news_id

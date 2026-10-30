"""Схемы данных новостей (приём из Collector и выдача наружу)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

NewsType = Literal["news", "tender", "report", "query"]
NEWS_TYPES: tuple[NewsType, ...] = ("news", "tender", "report", "query")


class NewsItemIn(BaseModel):
    """Сообщение, приходящее от Collector на POST /api/v1/news."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "external_id": "tass-2026-1019-123",
                "url": "https://tass.ru/ekonomika/20261019-minpromtorg.html",
                "source": "ТАСС",
                "type": "news",
                "title": "Минпромторг анонсировал новые меры поддержки машиностроения",
                "content": "Минпромторг России представил новый пакет мер поддержки...",
                "published_at": "2026-10-19T10:12:00+03:00",
                "topics": ["Экономика", "Промышленность"],
                "lang": "ru",
            }
        }
    )

    external_id: str = Field(
        min_length=1, max_length=256, description="Внешний ID сообщения (для идемпотентности)"
    )
    url: str = Field(min_length=8, max_length=2048, description="Ссылка на первоисточник")
    source: str = Field(min_length=1, max_length=200, description="Название источника (ТАСС, РБК...)")
    type: NewsType = Field(default="news", description="Вид сообщения")
    title: str = Field(min_length=1, max_length=500, description="Заголовок")
    content: str = Field(min_length=1, description="Текст сообщения")
    published_at: datetime = Field(description="Момент публикации (ISO 8601, желательно с таймзоной)")
    topics: list[str] = Field(default_factory=list, max_length=30, description="Темы")
    lang: str = Field(default="ru", max_length=8, description="Язык сообщения (ISO 639-1)")

    @field_validator("url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith(("http://", "https://")):
            raise ValueError("url должен начинаться с http:// или https://")
        return value

    @field_validator("published_at")
    @classmethod
    def _ensure_tz(cls, value: datetime) -> datetime:
        # Наивные даты трактуем как UTC, чтобы фильтры по периоду работали предсказуемо
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)

    @field_validator("title", "content", "source")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("не может быть пустым")
        return value

    @field_validator("topics")
    @classmethod
    def _clean_topics(cls, value: list[str]) -> list[str]:
        cleaned = [t.strip() for t in value if t and t.strip()]
        # сохраняем порядок, убираем дубли
        seen: dict[str, None] = {}
        for topic in cleaned:
            seen.setdefault(topic, None)
        return list(seen)


class NewsItemOut(BaseModel):
    """Новость, отдаваемая сервисом (GET /api/v1/news, /api/v1/search)."""

    model_config = ConfigDict(json_schema_extra={"example": {}})

    external_id: str
    url: str
    source: str
    type: NewsType
    title: str
    content: str = Field(description="Текст (для длинных новостей — объединённые чанки)")
    published_at: datetime
    topics: list[str] = []
    lang: str = "ru"
    chunks: int = Field(default=1, description="Число векторных чанков в БД")
    ingested_at: datetime | None = Field(default=None, description="Когда сервис принял сообщение")


class IngestItemResult(BaseModel):
    external_id: str
    status: Literal["created", "updated", "failed"]
    chunks: int = 0
    error: str | None = None


class IngestResponse(BaseModel):
    accepted: int = Field(description="Сколько сообщений было в запросе")
    created: int = 0
    updated: int = 0
    failed: int = 0
    results: list[IngestItemResult] = []


class NewsListResponse(BaseModel):
    total: int = Field(description="Всего новостей под фильтром")
    items: list[NewsItemOut] = []


class DeleteResponse(BaseModel):
    external_id: str
    deleted_chunks: int = Field(description="Сколько векторных чанков удалено")

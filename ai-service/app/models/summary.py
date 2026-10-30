"""Схемы запросов и ответов RAG-сводки.

SummaryDraft — строго контролируемая JSON-схема, которую GigaChat обязана
вернуть в режиме response_format=json_schema (strict). Из неё собирается
итоговый SummaryResponse со ссылками на источники.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.news import NewsType


class SummaryFilters(BaseModel):
    """Дополнительные фильтры retrieval по метаданным."""

    sources: list[str] = Field(default_factory=list, description="Только эти источники (пусто = все)")
    types: list[NewsType] = Field(default_factory=list, description="Только эти виды сообщений")
    topics: list[str] = Field(default_factory=list, description="Только эти темы (пусто = все)")


class SummaryRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "prompt": "Какие основные тенденции в сфере машиностроения за последнюю неделю?",
                "date_from": "2026-10-12T00:00:00+03:00",
                "date_to": "2026-10-19T23:59:59+03:00",
                "filters": {
                    "sources": ["ТАСС", "РБК"],
                    "types": ["news", "tender"],
                    "topics": ["Машиностроение"],
                },
                "max_documents": 10,
            }
        }
    )

    prompt: str = Field(min_length=2, max_length=2000, description="Вопрос или тема сводки")
    date_from: datetime | None = Field(default=None, description="Начало периода (published_at)")
    date_to: datetime | None = Field(default=None, description="Конец периода (published_at)")
    filters: SummaryFilters = Field(default_factory=SummaryFilters)
    max_documents: int | None = Field(
        default=None, ge=1, le=20, description="Сколько документов учитывать (по умолчанию из конфига)"
    )

    @field_validator("date_from", "date_to")
    @classmethod
    def _ensure_tz(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    @model_validator(mode="after")
    def _check_period(self) -> "SummaryRequest":
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from не может быть позже date_to")
        return self


# --- Структура ответа LLM (strict json_schema) ---


class SummaryPointDraft(BaseModel):
    """Один вывод сводки со ссылками на номера документов в контексте."""

    model_config = ConfigDict(extra="ignore")

    title: str = Field(description="Короткий заголовок вывода")
    text: str = Field(description="Формулировка вывода одним-двумя предложениями")
    source_ids: list[int] = Field(
        default_factory=list,
        description="Номера [N] документов из контекста, подтверждающих вывод",
    )


class SummaryDraft(BaseModel):
    """Точная схема JSON, который обязана вернуть GigaChat (strict mode)."""

    model_config = ConfigDict(extra="ignore")

    insufficient_data: bool = Field(
        description="true, если по запросу нет данных в предоставленных материалах"
    )
    intro: str = Field(description="Вводный абзац (2-4 предложения)")
    points: list[SummaryPointDraft] = Field(
        default_factory=list, description="Ключевые выводы (3-7)"
    )
    conclusion: str = Field(default="", description="Итоговая рекомендация или пустая строка")


# --- Итоговый формат ответа сервиса ---


class SummaryPoint(BaseModel):
    title: str
    text: str
    source_ids: list[int] = Field(description="Идентификаторы записей в sources[]")


class SourceRef(BaseModel):
    """Ссылка на первоисточник, использованный в сводке."""

    id: int = Field(description="N — номер источника в контексте сводки")
    external_id: str
    title: str
    url: str = Field(description="Ссылка на первоисточник")
    source: str
    type: NewsType
    published_at: datetime
    relevance: float = Field(description="Косинусная близость к запросу (0..1)")


class SummaryUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class SummaryMeta(BaseModel):
    model: str
    embedding_model: str
    documents_found: int = Field(description="Сколько документов прошло retrieval")
    documents_used: int = Field(description="Сколько документов вошло в контекст LLM")
    generated_at: datetime
    usage: SummaryUsage = Field(default_factory=SummaryUsage)


class SummaryResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "insufficient_data": False,
                "intro": "По результатам анализа последних 7 дней выделяются три тенденции.",
                "points": [
                    {
                        "title": "Рост государственной поддержки",
                        "text": "Анонсированы новые меры субсидирования и расширение льготного лизинга.",
                        "source_ids": [1, 3],
                    }
                ],
                "conclusion": "Стоит отслеживать развитие мер поддержки в следующем отчётном периоде.",
                "sources": [
                    {
                        "id": 1,
                        "external_id": "tass-2026-1019-123",
                        "title": "Минпромторг анонсировал новые меры поддержки машиностроения",
                        "url": "https://tass.ru/ekonomika/20261019-minpromtorg.html",
                        "source": "ТАСС",
                        "type": "news",
                        "published_at": "2026-10-19T10:12:00+03:00",
                        "relevance": 0.87,
                    }
                ],
                "meta": {
                    "model": "GigaChat-2-Max",
                    "embedding_model": "Embeddings-2",
                    "documents_found": 23,
                    "documents_used": 10,
                    "generated_at": "2026-10-19T12:00:00+03:00",
                    "usage": {
                        "prompt_tokens": 3120,
                        "completion_tokens": 410,
                        "total_tokens": 3530,
                    },
                },
            }
        }
    )

    insufficient_data: bool = Field(
        description="true — по запросу нет данных в собранной базе; points пуст"
    )
    intro: str
    points: list[SummaryPoint] = []
    conclusion: str = ""
    sources: list[SourceRef] = Field(
        default_factory=list, description="Первоисточники, на которые опирается сводка"
    )
    meta: SummaryMeta


# --- Отладочный векторный поиск (POST /api/v1/search) ---


class SearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=2000)
    date_from: datetime | None = None
    date_to: datetime | None = None
    filters: SummaryFilters = Field(default_factory=SummaryFilters)
    limit: int = Field(default=10, ge=1, le=50)


class SearchHit(BaseModel):
    external_id: str
    title: str
    url: str
    source: str
    type: NewsType
    published_at: datetime
    topics: list[str] = []
    relevance: float
    snippet: str = Field(description="Начало текста чанка")


class SearchResponse(BaseModel):
    query: str
    documents_found: int
    results: list[SearchHit] = []

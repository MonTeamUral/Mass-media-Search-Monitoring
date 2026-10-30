"""Приём и выдача новостей.

POST /api/v1/news   — batch-приём от Collector (идемпотентен по external_id);
GET  /api/v1/news   — список с фильтрами;
DELETE /api/v1/news/{external_id} — удаление новости из векторной БД.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import get_ingest_service, get_settings, get_store
from app.core.config import Settings
from app.models.news import (
    DeleteResponse,
    IngestResponse,
    NewsItemIn,
    NewsItemOut,
    NewsListResponse,
    NEWS_TYPES,
    NewsType,
)
from app.services.ingest import IngestService
from app.services.vector_store import VectorStore

router = APIRouter(prefix="/api/v1/news", tags=["news"])


@router.post(
    "",
    response_model=IngestResponse,
    status_code=status.HTTP_200_OK,
    summary="Принять пакет новостей (embedding + запись в векторную БД)",
)
async def ingest_news(
    items: list[NewsItemIn],
    service: IngestService = Depends(get_ingest_service),
    settings: Settings = Depends(get_settings),
) -> IngestResponse:
    if not items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Пустой пакет: ожидается хотя бы одно сообщение",
        )
    if len(items) > settings.ingest_max_items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"В пакете {len(items)} сообщений, максимум {settings.ingest_max_items}",
        )
    return await service.ingest(items)


@router.get("", response_model=NewsListResponse, summary="Список новостей с фильтрами")
async def list_news(
    source: str | None = Query(default=None, description="Только этот источник"),
    type: NewsType | None = Query(default=None, description="Только этот вид сообщения"),
    topic: str | None = Query(default=None, description="Только эта тема"),
    date_from: datetime | None = Query(default=None, description="published_at >="),
    date_to: datetime | None = Query(default=None, description="published_at <="),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    store: VectorStore = Depends(get_store),
) -> NewsListResponse:
    qfilter = store.build_filter(
        date_from=date_from,
        date_to=date_to,
        sources=[source] if source else None,
        types=[type] if type else None,
        topics=[topic] if topic else None,
    )
    payloads, total = await store.list_news(qfilter, limit=limit, offset=offset)
    items = [
        NewsItemOut(
            external_id=p["external_id"],
            url=p["url"],
            source=p["source"],
            type=p["type"],
            title=p["title"],
            content=p["content"],
            published_at=datetime.fromisoformat(p["published_at"]),
            topics=list(p.get("topics") or []),
            lang=p.get("lang", "ru"),
            ingested_at=(
                datetime.fromisoformat(p["ingested_at"]) if p.get("ingested_at") else None
            ),
        )
        for p in payloads
    ]
    return NewsListResponse(total=total, items=items)


@router.delete(
    "/{external_id}",
    response_model=DeleteResponse,
    summary="Удалить новость по external_id",
)
async def delete_news(
    external_id: str,
    store: VectorStore = Depends(get_store),
) -> DeleteResponse:
    deleted = await store.delete_news(external_id)
    if deleted == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Новость {external_id!r} не найдена",
        )
    return DeleteResponse(external_id=external_id, deleted_chunks=deleted)


# экспортируем типы для OpenAPI, чтобы NEWS_TYPES не считался неиспользуемым
__all__ = ["router", "NEWS_TYPES"]

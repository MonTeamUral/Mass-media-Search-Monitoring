"""RAG-эндпоинты: сводка по промпту и отладочный векторный поиск."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_rag_service
from app.models.summary import (
    SearchRequest,
    SearchResponse,
    SummaryRequest,
    SummaryResponse,
)
from app.services.rag import RagService

router = APIRouter(prefix="/api/v1", tags=["summary"])


@router.post(
    "/summaries",
    response_model=SummaryResponse,
    summary="Сформировать RAG-сводку по запросу",
    description=(
        "Принимает промпт и необязательные фильтры (период, источники, типы, темы). "
        "Выполняет векторный поиск по собранной базе новостей, генерирует "
        "стандартизированный ответ через GigaChat и возвращает его вместе со "
        "ссылками на первоисточники (sources[]). Каждый вывод в points ссылается "
        "на id из sources[]."
    ),
)
async def create_summary(
    request: SummaryRequest,
    service: RagService = Depends(get_rag_service),
) -> SummaryResponse:
    return await service.summarize(request)


@router.post(
    "/search",
    response_model=SearchResponse,
    summary="Отладочный векторный поиск без генерации",
)
async def search_news(
    request: SearchRequest,
    service: RagService = Depends(get_rag_service),
) -> SearchResponse:
    return await service.search(request)

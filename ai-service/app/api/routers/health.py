"""Health-эндпоинты: /health — живость процесса, /readyz — готовность зависимостей."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import get_store
from app.services.vector_store import VectorStore

router = APIRouter(tags=["health"])


@router.get("/health", summary="Живость процесса")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz", summary="Готовность: векторная БД доступна")
async def readyz(store: VectorStore = Depends(get_store)) -> Response:
    store_ok = await store.ping()
    if store_ok:
        return Response(
            content='{"status": "ready"}',
            media_type="application/json",
            status_code=status.HTTP_200_OK,
        )
    return Response(
        content='{"status": "unavailable", "detail": "vector store is down"}',
        media_type="application/json",
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
    )

"""Точка входа ai-service: FastAPI-приложение, lifespan, обработчики ошибок."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.api.routers import health, news, summaries
from app.core.config import Settings
from app.core.logging import configure_logging
from app.services.gigachat_client import GigachatLLM, LLMError, LLMProtocol
from app.services.ingest import IngestService
from app.services.rag import RagService
from app.services.vector_store import VectorStore, VectorStoreError

logger = logging.getLogger(__name__)

APP_DESCRIPTION = (
    "AI-сервис мониторинга СМИ: принимает новости от Collector, хранит их в "
    "векторной БД (Qdrant) и формирует стандартизированные RAG-сводки через "
    "GigaChat со ссылками на первоисточники."
)


def create_app(
    settings: Settings | None = None,
    llm: LLMProtocol | None = None,
    store: VectorStore | None = None,
) -> FastAPI:
    """Фабрика приложения. Переиспользуется в тестах с фейковым LLM."""

    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging(settings.log_level)
        logger.info("Старт ai-service, модель=%s, эмбеддинги=%s",
                    settings.gigachat_model, settings.gigachat_embeddings_model)

        store_instance = store or VectorStore(settings)
        llm_instance = llm or GigachatLLM(settings)

        # размерность: из конфига либо первый вектор эмбеддингов
        dim = settings.embedding_dim
        if dim is None:
            probe = await llm_instance.embed(["dimension probe"])
            dim = len(probe[0])
            logger.info("Размерность векторов определена автоматически: %d", dim)
        await store_instance.ensure_collection(dim)

        app.state.settings = settings
        app.state.store = store_instance
        app.state.llm = llm_instance
        app.state.ingest_service = IngestService(settings, llm_instance, store_instance)
        app.state.rag_service = RagService(settings, llm_instance, store_instance)

        try:
            yield
        finally:
            await llm_instance.aclose()
            store_instance.close()
            logger.info("ai-service остановлен")

    app = FastAPI(
        title="ai-service",
        version="0.1.0",
        description=APP_DESCRIPTION,
        lifespan=lifespan,
    )

    @app.exception_handler(VectorStoreError)
    async def _vector_store_error_handler(
        request: Request, exc: VectorStoreError
    ) -> JSONResponse:
        logger.error("VectorStoreError on %s %s: %s", request.method, request.url.path, exc)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": f"Векторная БД недоступна: {exc}"},
        )

    @app.exception_handler(LLMError)
    async def _llm_error_handler(request: Request, exc: LLMError) -> JSONResponse:
        logger.error("LLMError on %s %s: %s", request.method, request.url.path, exc)
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={"detail": f"Ошибка LLM API: {exc}"},
        )

    app.include_router(health.router)
    app.include_router(news.router)
    app.include_router(summaries.router)
    return app


app = create_app()

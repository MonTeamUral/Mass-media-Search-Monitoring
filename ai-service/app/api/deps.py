"""Зависимости FastAPI (DI): сервисы берутся из app.state, инициализированного в lifespan."""

from __future__ import annotations

from fastapi import Request

from app.core.config import Settings
from app.services.ingest import IngestService
from app.services.rag import RagService
from app.services.vector_store import VectorStore


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_store(request: Request) -> VectorStore:
    return request.app.state.store


def get_ingest_service(request: Request) -> IngestService:
    return request.app.state.ingest_service


def get_rag_service(request: Request) -> RagService:
    return request.app.state.rag_service

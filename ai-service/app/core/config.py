"""Конфигурация ai-service.

Все переменные читаются из окружения / .env. Имена совместимы с корневым
.env.example проекта (LLM_API_KEY / LLM_API_URL приняты как алиасы).
"""

from __future__ import annotations

from typing import Optional

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- GigaChat API ---
    gigachat_credentials: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("GIGACHAT_CREDENTIALS", "LLM_API_KEY"),
    )
    gigachat_scope: str = "GIGACHAT_API_PACS"
    gigachat_base_url: str = Field(
        default="https://api.giga.chat/v1",
        validation_alias=AliasChoices("GIGACHAT_BASE_URL", "LLM_API_URL"),
    )
    gigachat_auth_url: str = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
    gigachat_model: str = "GigaChat-2-Max"
    gigachat_embeddings_model: str = "Embeddings-2"
    gigachat_verify_ssl: bool = False
    gigachat_timeout: float = 60.0
    gigachat_max_retries: int = 3

    # --- Векторная БД (Qdrant) ---
    qdrant_path: Optional[str] = "./data/qdrant"
    qdrant_url: Optional[str] = None
    qdrant_api_key: Optional[str] = None
    qdrant_collection: str = "news"
    # None → размерность определяется автоматически при старте
    embedding_dim: Optional[int] = Field(default=None, ge=8)

    # --- Приём новостей ---
    ingest_batch_size: int = Field(default=32, ge=1, le=128)
    ingest_max_items: int = Field(default=100, ge=1, le=1000)
    chunk_max_chars: int = Field(default=3500, ge=500)
    chunk_overlap_chars: int = Field(default=200, ge=0)

    # --- RAG ---
    rag_max_documents: int = Field(default=10, ge=1, le=30)
    rag_top_k_multiplier: int = Field(default=2, ge=1, le=10)
    rag_min_score: float = Field(default=0.45, ge=-1.0, le=1.0)
    rag_doc_max_chars: int = Field(default=600, ge=100)
    rag_max_points: int = Field(default=7, ge=1, le=20)
    rag_max_tokens: int = Field(default=2000, ge=256)
    rag_recency_half_life_days: float = Field(default=7.0, gt=0)
    rag_recency_weight: float = Field(default=0.25, ge=0.0, le=1.0)
    embedding_query_instruction: str = ""

    # --- Прочее ---
    log_level: str = "INFO"

    @model_validator(mode="after")
    def _check_storage(self) -> "Settings":
        if not self.qdrant_url and not self.qdrant_path:
            raise ValueError(
                "Нужен QDRANT_URL (сервер/облако) или QDRANT_PATH (локальное хранилище)"
            )
        if self.chunk_overlap_chars >= self.chunk_max_chars:
            raise ValueError("CHUNK_OVERLAP_CHARS должен быть меньше CHUNK_MAX_CHARS")
        return self

"""Обёртка над Qdrant: upsert/поиск/фильтры/список/удаление.

Поддерживает два режима из одной конфигурации:
- локальный: QDRANT_PATH (in-process файловое хранилище, без отдельного сервиса);
- сервер/облако: QDRANT_URL (+ QDRANT_API_KEY).

Синхронный клиент Qdrant инкапсулируется за async-методами (to_thread),
чтобы не блокировать event loop FastAPI.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Sequence

from qdrant_client import QdrantClient, models

from app.core.config import Settings

logger = logging.getLogger(__name__)

# UUIDv5-неймспейс для детерминированных id точек
POINT_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "ai-service/news")


class VectorStoreError(Exception):
    """Ошибка векторной БД (транслируется клиенту как 503)."""


@dataclass
class RetrievedChunk:
    """Чанк, найденный при retrieval (payload + оценка)."""

    external_id: str
    url: str
    source: str
    type: str
    title: str
    content: str
    published_at: datetime
    topics: list[str]
    lang: str
    ingested_at: datetime | None
    chunk_index: int
    score: float


def point_id(external_id: str, chunk_index: int) -> str:
    """Детерминированный UUIDv5: повторная загрузка той же новости идемпотентна."""
    return str(uuid.uuid5(POINT_NAMESPACE, f"{external_id}::{chunk_index}"))


class VectorStore:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._collection = settings.qdrant_collection
        try:
            if settings.qdrant_url:
                self._client = QdrantClient(
                    url=settings.qdrant_url, api_key=settings.qdrant_api_key
                )
            else:
                self._client = QdrantClient(path=settings.qdrant_path)
        except Exception as exc:
            raise VectorStoreError(f"Не удалось подключиться к Qdrant: {exc}") from exc
        self._dim: int | None = settings.embedding_dim

    # --- lifecycle ---

    async def ensure_collection(self, dim: int) -> None:
        """Создать коллекцию, если нет; сверить размерность, если есть."""
        self._dim = dim

        def _ensure() -> None:
            if not self._client.collection_exists(self._collection):
                self._client.create_collection(
                    collection_name=self._collection,
                    vectors_config=models.VectorParams(
                        size=dim, distance=models.Distance.COSINE
                    ),
                )
                logger.info(
                    "Коллекция %s создана (dim=%d)", self._collection, dim
                )
            else:
                info = self._client.get_collection(self._collection)
                existing = info.config.params.vectors.size
                if existing != dim:
                    raise VectorStoreError(
                        f"Размерность коллекции {existing} != размерности модели {dim}. "
                        "Смените EMBEDDING_DIM/модель или пересоздайте коллекцию."
                    )

        try:
            await asyncio.to_thread(_ensure)
        except VectorStoreError:
            raise
        except Exception as exc:
            raise VectorStoreError(f"Ошибка инициализации коллекции: {exc}") from exc

    async def ping(self) -> bool:
        try:
            await asyncio.to_thread(self._client.get_collections)
            return True
        except Exception:
            return False

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:  # pragma: no cover - best effort
            pass

    # --- запись ---

    async def upsert_chunks(
        self,
        *,
        external_id: str,
        url: str,
        source: str,
        news_type: str,
        title: str,
        topics: list[str],
        lang: str,
        published_at: datetime,
        ingested_at: datetime,
        chunks: Sequence[tuple[str, list[float]]],
    ) -> int:
        """Записать чанки новости. Если чанков стало меньше, лишние удаляются."""
        published_utc = published_at.astimezone(timezone.utc)
        points: list[models.PointStruct] = []
        for index, (text, vector) in enumerate(chunks):
            points.append(
                models.PointStruct(
                    id=point_id(external_id, index),
                    vector=vector,
                    payload={
                        "external_id": external_id,
                        "chunk_index": index,
                        "url": url,
                        "source": source,
                        "type": news_type,
                        "title": title,
                        "content": text,
                        "published_at": published_utc.isoformat(),
                        "published_ts": published_utc.timestamp(),
                        "topics": topics,
                        "lang": lang,
                        "ingested_at": ingested_at.astimezone(timezone.utc).isoformat(),
                    },
                )
            )

        def _write() -> None:
            self._client.upsert(collection_name=self._collection, points=points)
            # При уменьшении числа чанков убираем устаревшие
            self._client.delete(
                collection_name=self._collection,
                points_selector=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="external_id",
                            match=models.MatchValue(value=external_id),
                        )
                    ],
                    must_not=[
                        models.FieldCondition(
                            key="chunk_index",
                            range=models.Range(lt=len(chunks)),
                        )
                    ],
                ),
            )

        try:
            await asyncio.to_thread(_write)
        except Exception as exc:
            raise VectorStoreError(f"Ошибка записи в Qdrant: {exc}") from exc
        return len(chunks)

    async def delete_news(self, external_id: str) -> int:
        """Удалить все чанки новости. Возвращает число удалённых точек."""

        def _count_and_delete() -> int:
            records, _ = self._client.scroll(
                collection_name=self._collection,
                scroll_filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="external_id",
                            match=models.MatchValue(value=external_id)
                        )
                    ]
                ),
                limit=1000,
                with_payload=False,
                with_vectors=False,
            )
            if not records:
                return 0
            self._client.delete(
                collection_name=self._collection,
                points_selector=[record.id for record in records],
            )
            return len(records)

        try:
            return await asyncio.to_thread(_count_and_delete)
        except Exception as exc:
            raise VectorStoreError(f"Ошибка удаления из Qdrant: {exc}") from exc

    # --- поиск и выборки ---

    def build_filter(
        self,
        *,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        sources: Iterable[str] | None = None,
        types: Iterable[str] | None = None,
        topics: Iterable[str] | None = None,
        external_ids: Iterable[str] | None = None,
    ) -> models.Filter | None:
        must: list[models.Condition] = []

        if date_from or date_to:
            rng: dict[str, float] = {}

            def _ts(value: datetime) -> float:
                if value.tzinfo is None:
                    value = value.replace(tzinfo=timezone.utc)
                return value.timestamp()

            if date_from:
                rng["gte"] = _ts(date_from)
            if date_to:
                rng["lte"] = _ts(date_to)
            must.append(
                models.FieldCondition(key="published_ts", range=models.Range(**rng))
            )

        source_list = list(sources or [])
        if source_list:
            must.append(
                models.FieldCondition(
                    key="source",
                    match=models.MatchAny(any=source_list),
                )
            )

        type_list = list(types or [])
        if type_list:
            must.append(
                models.FieldCondition(key="type", match=models.MatchAny(any=type_list))
            )

        topic_list = list(topics or [])
        if topic_list:
            # темы — массив в payload: MatchAny матчит пересечение
            must.append(
                models.FieldCondition(
                    key="topics", match=models.MatchAny(any=topic_list)
                )
            )

        id_list = list(external_ids or [])
        if id_list:
            must.append(
                models.FieldCondition(
                    key="external_id", match=models.MatchAny(any=id_list)
                )
            )

        return models.Filter(must=must) if must else None

    async def search(
        self,
        vector: list[float],
        qfilter: models.Filter | None,
        limit: int,
    ) -> list[RetrievedChunk]:
        def _search() -> list[Any]:
            return self._client.query_points(
                collection_name=self._collection,
                query=vector,
                query_filter=qfilter,
                limit=limit,
                with_payload=True,
            ).points

        try:
            points = await asyncio.to_thread(_search)
        except Exception as exc:
            raise VectorStoreError(f"Ошибка поиска в Qdrant: {exc}") from exc
        return [_to_chunk(point) for point in points]

    async def list_news(
        self,
        qfilter: models.Filter | None,
        limit: int,
        offset: int,
    ) -> tuple[list[dict[str, Any]], int]:
        """Список новостей (по одному представлению на external_id) + total."""

        def _list() -> tuple[list[dict[str, Any]], int]:
            total = self._client.count(
                collection_name=self._collection, count_filter=qfilter, exact=True
            ).count
            records, _ = self._client.scroll(
                collection_name=self._collection,
                scroll_filter=qfilter,
                limit=max(limit + offset, 100),
                with_payload=True,
                with_vectors=False,
            )
            return [record.payload for record in records if record.payload], total

        try:
            payloads, total = await asyncio.to_thread(_list)
        except Exception as exc:
            raise VectorStoreError(f"Ошибка выборки из Qdrant: {exc}") from exc

        # группируем чанки по external_id, оставляем первый чанк как представление
        grouped: dict[str, dict[str, Any]] = {}
        for payload in payloads:
            grouped.setdefault(payload["external_id"], payload)
        items = sorted(
            grouped.values(),
            key=lambda p: p.get("published_at", ""),
            reverse=True,
        )
        return items[offset : offset + limit], total


def _to_chunk(point: Any) -> RetrievedChunk:
    payload = point.payload or {}
    published = datetime.fromisoformat(payload["published_at"])
    ingested = (
        datetime.fromisoformat(payload["ingested_at"])
        if payload.get("ingested_at")
        else None
    )
    return RetrievedChunk(
        external_id=payload["external_id"],
        url=payload["url"],
        source=payload["source"],
        type=payload["type"],
        title=payload["title"],
        content=payload["content"],
        published_at=published,
        topics=list(payload.get("topics") or []),
        lang=payload.get("lang", "ru"),
        ingested_at=ingested,
        chunk_index=int(payload.get("chunk_index", 0)),
        score=float(point.score),
    )

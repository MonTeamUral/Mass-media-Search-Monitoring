"""Ingestion-пайплайн: валидация → чанкинг → батч-эмбеддинги → upsert в Qdrant."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from app.core.config import Settings
from app.models.news import IngestItemResult, IngestResponse, NewsItemIn
from app.services.chunking import chunk_text, embedding_text
from app.services.gigachat_client import LLMError, LLMProtocol
from app.services.vector_store import VectorStore

logger = logging.getLogger(__name__)


class IngestService:
    def __init__(self, settings: Settings, llm: LLMProtocol, store: VectorStore) -> None:
        self._settings = settings
        self._llm = llm
        self._store = store

    async def ingest(self, items: list[NewsItemIn]) -> IngestResponse:
        results: list[IngestItemResult] = []
        created = updated = 0

        # 1) чанкинг всех новостей
        prepared: list[tuple[NewsItemIn, list[str]]] = []
        for item in items:
            chunks = chunk_text(
                item.title,
                item.content,
                max_chars=self._settings.chunk_max_chars,
                overlap_chars=self._settings.chunk_overlap_chars,
            )
            prepared.append((item, chunks))

        # 2) батч-эмбеддинг всех чанков (с обкаткой по одному при ошибке батча)
        chunk_counts = {item.external_id: len(chunks) for item, chunks in prepared}
        vectors: dict[str, list[list[float] | None]] = {
            external_id: [None] * count for external_id, count in chunk_counts.items()
        }
        batch_size = self._settings.ingest_batch_size
        all_pairs: list[tuple[str, int, str]] = []  # (external_id, chunk_index, text)
        for item, chunks in prepared:
            for index, chunk in enumerate(chunks):
                all_pairs.append((item.external_id, index, embedding_text(item.title, chunk)))

        embed_errors: dict[str, str] = {}
        for start in range(0, len(all_pairs), batch_size):
            batch = all_pairs[start : start + batch_size]
            batch_vectors = await self._embed_batch_with_fallback(batch, embed_errors)
            for (external_id, index, _), vector in zip(batch, batch_vectors):
                if vector is None:
                    continue
                vectors[external_id][index] = vector

        # 3) upsert в векторную БД
        ingested_at = datetime.now(timezone.utc)
        for item, chunks in prepared:
            if item.external_id in embed_errors:
                results.append(
                    IngestItemResult(
                        external_id=item.external_id,
                        status="failed",
                        error=embed_errors[item.external_id],
                    )
                )
                continue

            item_vectors = vectors.get(item.external_id) or []
            if len(item_vectors) != len(chunks) or any(v is None for v in item_vectors):
                results.append(
                    IngestItemResult(
                        external_id=item.external_id,
                        status="failed",
                        error="Не удалось получить векторы для всех чанков",
                    )
                )
                continue

            is_new = await self._is_new(item.external_id)
            pairs = list(zip(chunks, item_vectors))
            written = await self._store.upsert_chunks(
                external_id=item.external_id,
                url=item.url,
                source=item.source,
                news_type=item.type,
                title=item.title,
                topics=item.topics,
                lang=item.lang,
                published_at=item.published_at,
                ingested_at=ingested_at,
                chunks=pairs,  # type: ignore[arg-type]
            )
            status = "created" if is_new else "updated"
            if status == "created":
                created += 1
            else:
                updated += 1
            results.append(
                IngestItemResult(
                    external_id=item.external_id, status=status, chunks=written
                )
            )

        failed = sum(1 for r in results if r.status == "failed")
        logger.info(
            "Ingest: %d принято, %d создано, %d обновлено, %d ошибок",
            len(items), created, updated, failed,
        )
        return IngestResponse(
            accepted=len(items),
            created=created,
            updated=updated,
            failed=failed,
            results=results,
        )

    async def _is_new(self, external_id: str) -> bool:
        qfilter = self._store.build_filter(external_ids=[external_id])
        items, total = await self._store.list_news(qfilter, limit=1, offset=0)
        return total == 0 and not items

    async def _embed_batch_with_fallback(
        self,
        batch: list[tuple[str, int, str]],
        errors: dict[str, str],
    ) -> list[list[float] | None]:
        """Эмбеддинг батча; при ошибке — по одному, чтобы падение не роняло весь пакет."""
        texts = [text for _, _, text in batch]
        try:
            return list(await self._llm.embed(texts))
        except LLMError as exc:
            logger.warning("Батч-эмбеддинг не удался (%s), пробую по одному", exc)

        results: list[list[float] | None] = []
        for external_id, _, text in batch:
            try:
                vector = (await self._llm.embed([text]))[0]
                results.append(vector)
            except LLMError as single_exc:
                errors[external_id] = str(single_exc)
                results.append(None)
        return results

    async def embed_query(self, text: str) -> list[float]:
        """Эмбеддинг запроса для retrieval (используется RAG)."""
        vector = await self._llm.embed([text])
        return vector[0]

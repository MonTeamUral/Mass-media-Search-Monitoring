"""RAG-пайплайн: retrieval → контекст → структурированная генерация → валидация цитат.

Шаги:
1. эмбеддинг запроса (с опциональной retrieval-инструкцией из конфига);
2. векторный поиск с фильтрами (период, источники, типы, темы) и порогом min_score;
3. дедупликация чанков по external_id (остаётся лучший чанк), смешивание
   косинусной близости со «свежестью» (time-decay), обрезка до max_documents;
4. сборка нумерованного контекста [N] и запрос к GigaChat со strict JSON-схемой;
5. проверка source_ids: номера обязаны существовать в контексте; при нарушении —
   одна повторная генерация с correction-промптом, затем «санация» ссылок;
6. если валидных выводов не осталось — фолбэк insufficient_data, но со
   списком найденных первоисточников.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone

from app.core.config import Settings
from app.models.summary import (
    SearchHit,
    SearchRequest,
    SearchResponse,
    SourceRef,
    SummaryDraft,
    SummaryMeta,
    SummaryPoint,
    SummaryRequest,
    SummaryResponse,
    SummaryUsage,
)
from app.services.chunking import context_text
from app.services.gigachat_client import LLMProtocol
from app.services.vector_store import RetrievedChunk, VectorStore

logger = logging.getLogger(__name__)

SYSTEM_PROMPT_PATH = "app/prompts/summary_system.md"

NO_DATA_INTRO = (
    "По вашему запросу в собранной базе нет релевантных материалов. "
    "Попробуйте переформулировать запрос или расширить период."
)


def inline_json_schema(schema: dict) -> dict:
    """Развернуть $defs/$ref в схеме: GigaChat strict-режим ненадёжно работает с $ref."""
    defs = schema.get("$defs", {})

    def resolve(node):
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str):
                name = ref.rsplit("/", 1)[-1]
                if name not in defs:
                    raise ValueError(f"Неизвестная ссылка $ref: {ref}")
                return resolve(defs[name])
            return {key: resolve(value) for key, value in node.items()}
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    resolved = resolve({key: value for key, value in schema.items() if key != "$defs"})
    # убираем $defs из вложенных узлов, если они там появились
    return inline_json_schema(resolved) if "$defs" in resolved else resolved


class RagService:
    def __init__(self, settings: Settings, llm: LLMProtocol, store: VectorStore) -> None:
        self._settings = settings
        self._llm = llm
        self._store = store
        self._system_prompt = self._load_system_prompt()

    @staticmethod
    def _load_system_prompt() -> str:
        import pathlib

        path = pathlib.Path(__file__).parent.parent / "prompts" / "summary_system.md"
        return path.read_text(encoding="utf-8")

    # --- retrieval ---

    async def retrieve(
        self, query: str, request: SummaryRequest, limit: int
    ) -> list[RetrievedChunk]:
        """Векторный поиск чанков с дедупликацией и time-decay сортировкой."""
        instruction = self._settings.embedding_query_instruction
        vector = (await self._llm.embed([f"{instruction}{query}"]))[0]

        qfilter = self._store.build_filter(
            date_from=request.date_from,
            date_to=request.date_to,
            sources=request.filters.sources,
            types=request.filters.types,
            topics=request.filters.topics,
        )
        fetch_limit = limit * self._settings.rag_top_k_multiplier
        hits = await self._store.search(vector, qfilter, limit=fetch_limit)

        # дедуп по external_id: остаётся чанк с лучшим score
        best: dict[str, RetrievedChunk] = {}
        for hit in hits:
            if hit.score < self._settings.rag_min_score:
                continue
            current = best.get(hit.external_id)
            if current is None or hit.score > current.score:
                best[hit.external_id] = hit

        # смешиваем близость со свежестью: свежие новости получают бонус
        weight = self._settings.rag_recency_weight
        now = datetime.now(timezone.utc)

        def _blended(chunk: RetrievedChunk) -> float:
            age_days = max((now - chunk.published_at).total_seconds() / 86400, 0.0)
            recency = math.exp(
                -age_days / self._settings.rag_recency_half_life_days
            )
            return (1 - weight) * chunk.score + weight * recency

        ranked = sorted(best.values(), key=_blended, reverse=True)
        return ranked[:limit]

    # --- генерация ---

    async def summarize(self, request: SummaryRequest) -> SummaryResponse:
        max_documents = request.max_documents or self._settings.rag_max_documents
        chunks = await self.retrieve(request.prompt, request, max_documents)

        generated_at = datetime.now(timezone.utc)
        if not chunks:
            logger.info("Retrieval пуст для запроса: %r", request.prompt[:120])
            return self._fallback_response(
                intro=NO_DATA_INTRO, chunks=[], generated_at=generated_at
            )

        # нумерованный контекст и обратный маппинг номер → чанк
        context_blocks: list[str] = []
        by_number: dict[int, RetrievedChunk] = {}
        for number, chunk in enumerate(chunks, start=1):
            by_number[number] = chunk
            date_str = chunk.published_at.strftime("%d.%m.%Y %H:%M")
            context_blocks.append(
                f"[{number}] {chunk.title}\n"
                f"Источник: {chunk.source} | Опубликовано: {date_str} | {chunk.url}\n"
                f"{context_text(chunk.title, chunk.content, self._settings.rag_doc_max_chars)}"
            )
        context = "\n\n".join(context_blocks)

        user_message = (
            f"Материалы из собранной базы новостей:\n\n{context}\n\n"
            f"Вопрос пользователя: {request.prompt}\n\n"
            "Ответь на вопрос по материалам, указывая номера источников [N] в source_ids."
        )

        draft, usage = await self._generate(
            user_message, correction_attempts=0
        )

        # валидация цитат: один повтор с correction-промптом при нарушениях
        invalid = self._invalid_ids(draft, set(by_number))
        if invalid and draft.points:
            logger.warning(
                "Модель сослалась на несуществующие источники %s, повторяю генерацию",
                sorted(invalid),
            )
            correction = (
                f"{user_message}\n\n"
                "Внимание: в прошлом ответе были ссылки на несуществующие номера "
                f"{sorted(invalid)}. Допустимые номера — только 1..{len(chunks)}. "
                "Сформируй ответ заново."
            )
            draft, retry_usage = await self._generate(correction, correction_attempts=1)
            usage = _merge_usage(usage, retry_usage)

        valid_numbers = set(by_number)
        points = self._sanitize_points(draft, valid_numbers)

        sources = [
            SourceRef(
                id=number,
                external_id=by_number[number].external_id,
                title=by_number[number].title,
                url=by_number[number].url,
                source=by_number[number].source,
                type=by_number[number].type,  # type: ignore[arg-type]
                published_at=by_number[number].published_at,
                relevance=round(by_number[number].score, 4),
            )
            for number in sorted(valid_numbers)
        ]

        insufficient = draft.insufficient_data or not points
        intro = draft.intro.strip() if draft.intro else NO_DATA_INTRO

        return SummaryResponse(
            insufficient_data=insufficient,
            intro=intro,
            points=points,
            conclusion=(draft.conclusion or "").strip(),
            sources=sources,
            meta=SummaryMeta(
                model=self._settings.gigachat_model,
                embedding_model=self._settings.gigachat_embeddings_model,
                documents_found=len(by_number),
                documents_used=len(by_number),
                generated_at=generated_at,
                usage=SummaryUsage(**usage),
            ),
        )

    async def _generate(
        self, user_message: str, *, correction_attempts: int
    ) -> tuple[SummaryDraft, dict[str, int]]:
        if correction_attempts > 1:
            raise ValueError("correction_attempts не может превышать 1")
        messages = [
            {"role": "system", "content": self._system_prompt},
            {"role": "user", "content": user_message},
        ]
        draft, usage = await self._llm.complete_structured(
            messages,
            SummaryDraft,
            json_schema=inline_json_schema(SummaryDraft.model_json_schema()),
            max_tokens=self._settings.rag_max_tokens,
            temperature=0.2,
        )
        return draft, usage

    @staticmethod
    def _invalid_ids(draft: SummaryDraft, valid: set[int]) -> set[int]:
        invalid: set[int] = set()
        for point in draft.points:
            for number in point.source_ids:
                if number not in valid:
                    invalid.add(number)
        return invalid

    @staticmethod
    def _sanitize_points(draft: SummaryDraft, valid: set[int]) -> list[SummaryPoint]:
        """Оставляем только валидные ссылки; выводы без ссылок отбрасываем."""
        points: list[SummaryPoint] = []
        max_points = 20
        for point in draft.points[:max_points]:
            kept = [n for n in point.source_ids if n in valid]
            title = point.title.strip()
            text = point.text.strip()
            if not kept or not title or not text:
                continue
            points.append(SummaryPoint(title=title, text=text, source_ids=kept))
        return points

    def _fallback_response(
        self,
        *,
        intro: str,
        chunks: list[RetrievedChunk],
        generated_at: datetime,
    ) -> SummaryResponse:
        sources = [
            SourceRef(
                id=number,
                external_id=chunk.external_id,
                title=chunk.title,
                url=chunk.url,
                source=chunk.source,
                type=chunk.type,  # type: ignore[arg-type]
                published_at=chunk.published_at,
                relevance=round(chunk.score, 4),
            )
            for number, chunk in enumerate(chunks, start=1)
        ]
        return SummaryResponse(
            insufficient_data=True,
            intro=intro,
            points=[],
            conclusion="",
            sources=sources,
            meta=SummaryMeta(
                model=self._settings.gigachat_model,
                embedding_model=self._settings.gigachat_embeddings_model,
                documents_found=len(chunks),
                documents_used=len(chunks),
                generated_at=generated_at,
            ),
        )

    # --- отладочный поиск ---

    async def search(self, request: SearchRequest) -> SearchResponse:
        summary_request = SummaryRequest(
            prompt=request.query,
            date_from=request.date_from,
            date_to=request.date_to,
            filters=request.filters,
        )
        chunks = await self.retrieve(request.query, summary_request, request.limit)
        results = [
            SearchHit(
                external_id=chunk.external_id,
                title=chunk.title,
                url=chunk.url,
                source=chunk.source,
                type=chunk.type,  # type: ignore[arg-type]
                published_at=chunk.published_at,
                topics=chunk.topics,
                relevance=round(chunk.score, 4),
                snippet=chunk.content[:300],
            )
            for chunk in chunks
        ]
        return SearchResponse(
            query=request.query, documents_found=len(chunks), results=results
        )


def _merge_usage(first: dict[str, int], second: dict[str, int]) -> dict[str, int]:
    return {key: first.get(key, 0) + second.get(key, 0) for key in set(first) | set(second)}

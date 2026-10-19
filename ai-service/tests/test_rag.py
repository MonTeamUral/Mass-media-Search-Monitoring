"""Тесты RAG-пайплайна: retrieval, валидация цитат, фолбэк, поиск."""

from __future__ import annotations

import pytest

from app.models.summary import (
    SearchRequest,
    SummaryDraft,
    SummaryPointDraft,
    SummaryRequest,
)
from app.services.rag import NO_DATA_INTRO
from tests.conftest import make_news


def _ingest(client, items):
    response = client.post("/api/v1/news", json=items)
    assert response.status_code == 200


async def test_retrieve_and_summarize(client, rag, fake_llm):
    _ingest(
        client,
        [
            make_news(
                "n1",
                title="Машиностроение получит новые субсидии",
                content="Правительство объявило о субсидиях для заводов машиностроения.",
            ),
            make_news(
                "n2",
                source="РБК",
                title="Курс рубля укрепился",
                content="Рубль укрепился после решения банка России.",
            ),
        ],
    )

    response = await rag.summarize(
        SummaryRequest(prompt="Какие субсидии получат заводы машиностроения?")
    )

    assert response.insufficient_data is False
    assert response.intro
    assert response.points
    assert response.sources

    # каждый источник, на который ссылаются points, присутствует в sources
    source_ids = {s.id for s in response.sources}
    for point in response.points:
        assert point.source_ids
        assert set(point.source_ids) <= source_ids

    # использован релевантный документ, а не случайный
    assert all(s.external_id == "n1" for s in response.sources if s.id in response.points[0].source_ids)

    assert response.meta.documents_used >= 1
    assert response.meta.usage.total_tokens == 120
    assert fake_llm.chat_calls, "LLM должна была вызваться"


async def test_summarize_empty_db_returns_fallback(client, rag):
    response = await rag.summarize(SummaryRequest(prompt="Что важного произошло?"))
    assert response.insufficient_data is True
    assert response.points == []
    assert response.sources == []
    assert response.intro == NO_DATA_INTRO


async def test_summarize_respects_date_filter(client, rag):
    from datetime import datetime, timezone

    _ingest(
        client,
        [make_news("old", published_at=datetime(2026, 1, 1, tzinfo=timezone.utc).isoformat())],
    )
    response = await rag.summarize(
        SummaryRequest(
            prompt="Машиностроение и поддержка",
            date_from=datetime(2026, 10, 1, tzinfo=timezone.utc),
        )
    )
    assert response.insufficient_data is True
    assert response.points == []


async def test_invalid_citations_trigger_retry_then_sanitize(client, rag, fake_llm):
    _ingest(client, [make_news("n1")])

    # первая попытка — с несуществующим источником [99]; вторая — валидная
    fake_llm.draft_queue = [
        SummaryDraft(
            insufficient_data=False,
            intro="Первый ответ.",
            points=[
                SummaryPointDraft(title="Плохой", text="Ссылка на выдуманный.", source_ids=[99])
            ],
        ),
        SummaryDraft(
            insufficient_data=False,
            intro="Второй ответ.",
            points=[
                SummaryPointDraft(title="Хороший", text="Ссылка на настоящий.", source_ids=[1])
            ],
        ),
    ]

    response = await rag.summarize(SummaryRequest(prompt="Меры поддержки"))

    assert len(fake_llm.chat_calls) == 2, "должна состояться повторная генерация"
    assert response.points
    assert response.points[0].source_ids == [1]


async def test_fallback_when_all_citations_invalid(client, rag, fake_llm):
    _ingest(client, [make_news("n1")])
    fake_llm.draft_queue = [
        SummaryDraft(
            insufficient_data=False,
            intro="Ответ.",
            points=[
                SummaryPointDraft(title="A", text="Без ссылок.", source_ids=[]),
                SummaryPointDraft(title="B", text="Не тот номер.", source_ids=[99]),
            ],
        ),
        SummaryDraft(
            insufficient_data=False,
            intro="Ответ.",
            points=[
                SummaryPointDraft(title="A", text="Без ссылок.", source_ids=[]),
            ],
        ),
    ]

    response = await rag.summarize(SummaryRequest(prompt="Меры поддержки"))
    assert response.points == []
    assert response.insufficient_data is True
    # первоисточники при этом показаны
    assert response.sources
    assert response.sources[0].url.startswith("https://")


async def test_search_endpoint_debug(client, rag):
    _ingest(client, [make_news("n1", title="Машиностроение получит субсидии")])
    result = await rag.search(
        SearchRequest(query="субсидии для машиностроения", limit=5)
    )
    assert result.documents_found >= 1
    assert result.results[0].external_id == "n1"
    assert 0.0 <= result.results[0].relevance <= 1.0


async def test_summary_http_endpoint(client):
    _ingest(client, [make_news("n1")])
    response = client.post(
        "/api/v1/summaries",
        json={"prompt": "Какие тенденции в машиностроении?"},
    )
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "insufficient_data", "intro", "points", "conclusion", "sources", "meta",
    }
    assert body["meta"]["model"] == "GigaChat-2-Max"
    assert body["meta"]["embedding_model"] == "Embeddings-2"


async def test_summary_validation_period(client):
    response = client.post(
        "/api/v1/summaries",
        json={
            "prompt": "Вопрос",
            "date_from": "2026-10-19T00:00:00+03:00",
            "date_to": "2026-10-12T00:00:00+03:00",
        },
    )
    assert response.status_code == 422

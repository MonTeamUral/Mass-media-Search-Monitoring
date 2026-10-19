"""Общие фикстуры: фейковый LLM и приложение с локальным Qdrant во временном каталоге."""

from __future__ import annotations

import hashlib
import math
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.summary import SummaryDraft, SummaryPointDraft

DIM = 128


def _vector(text: str) -> list[float]:
    """Детерминированный «эмбеддинг»: хеши слов в DIM-мерное пространство."""
    vec = [0.0] * DIM
    for word in text.lower().split():
        digest = hashlib.sha256(word.encode("utf-8")).digest()
        vec[digest[0] % DIM] += 1.0
        vec[digest[1] % DIM] += 0.5
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class FakeLLM:
    """LLMProtocol-совместимый фейк: детерминированные векторы и canned-ответы."""

    def __init__(self) -> None:
        self.model = "fake-model"
        self.embedding_model = "fake-embeddings"
        self.closed = False
        # очередь ответов; если пуста — возвращается default_draft
        self.draft_queue: list[SummaryDraft] = []
        self.default_draft = SummaryDraft(
            insufficient_data=False,
            intro="По результатам анализа выделяются следующие тенденции.",
            points=[
                SummaryPointDraft(
                    title="Рост поддержки",
                    text="Анонсированы новые меры поддержки.",
                    source_ids=[1],
                )
            ],
            conclusion="Стоит отслеживать развитие событий.",
        )
        self.embed_calls: list[list[str]] = []
        self.chat_calls: list[list[dict[str, str]]] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.embed_calls.append(list(texts))
        return [_vector(text) for text in texts]

    async def complete_structured(self, messages, schema, **params):
        self.chat_calls.append(list(messages))
        draft = self.draft_queue.pop(0) if self.draft_queue else self.default_draft
        usage = {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}
        return draft, usage

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        gigachat_credentials="test-key",
        gigachat_model="GigaChat-2-Max",
        gigachat_embeddings_model="Embeddings-2",
        qdrant_path=str(tmp_path / "qdrant"),
        qdrant_collection="news-test",
        embedding_dim=DIM,
        rag_min_score=0.1,  # фейковые векторы близки по построению
    )


@pytest.fixture
def fake_llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def client(settings, fake_llm):
    app = create_app(settings=settings, llm=fake_llm)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def rag(client):
    """RAG-сервис того же приложения, что и client (общая БД и LLM)."""
    return client.app.state.rag_service


def make_news(external_id: str, **overrides) -> dict:
    payload = {
        "external_id": external_id,
        "url": f"https://example.com/{external_id}",
        "source": "ТАСС",
        "type": "news",
        "title": "Минпромторг анонсировал меры поддержки машиностроения",
        "content": "Минпромторг России представил новый пакет мер поддержки отрасли.",
        "published_at": datetime(2026, 10, 19, 10, 12, tzinfo=timezone.utc).isoformat(),
        "topics": ["Экономика", "Машиностроение"],
        "lang": "ru",
    }
    payload.update(overrides)
    return payload

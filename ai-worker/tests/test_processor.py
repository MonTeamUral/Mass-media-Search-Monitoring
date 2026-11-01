"""Тесты обработки новости на фейковых базе, embedder и GigaChat."""

import json

import pytest

from app.config import Settings
from app.db import NewsRow
from app.errors import AuthError, BadResponseError, PermanentError, TransientError
from app.llm import Annotation, parse_annotation
from app.processor import EMBEDDING_ARTICLE_CHARS, Outcome, Processor

INDUSTRIES = {"finance": "Финансы и банки", "machinery": "Машиностроение", "other": "Прочее"}
LONG_TEXT = "Минпромторг расширил программу льготного лизинга для машиностроителей. " * 20


class FakeRepo:
    def __init__(self, row: NewsRow | None) -> None:
        self.row = row
        self.saved = None
        self.status = row.previous_status if row else None
        self.reason = None
        self.released = False

    async def claim(self, news_id, include_unsummarized):
        return self.row

    async def release(self, row):
        self.released = True
        self.status = row.previous_status

    async def mark_skipped(self, news_id, reason):
        self.status, self.reason = "skipped", reason

    async def mark_failed(self, news_id, reason):
        self.status, self.reason = "failed", reason

    async def save_indexed(self, news_id, summary, industry_codes, embedding, embedding_model):
        self.status = "indexed"
        self.saved = {"summary": summary, "codes": industry_codes, "dim": len(embedding), "model": embedding_model}


class FakeEmbedder:
    model = "deepvk/USER-bge-m3"

    def __init__(self, errors=()) -> None:
        self.errors = list(errors)
        self.texts = []

    async def embed(self, texts):
        if self.errors:
            raise self.errors.pop(0)
        self.texts.extend(texts)
        return [[0.1] * 1024 for _ in texts]


class FakeAnnotator:
    """Отдаёт по очереди заданные ответы: Annotation или исключение."""

    def __init__(self, *responses) -> None:
        self.responses = list(responses)
        self.calls = 0

    async def annotate(self, title, content):
        self.calls += 1
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response, 150


GOOD = Annotation(summary="Минпромторг расширил льготный лизинг. Это поддержит заводы.", industry_codes=["machinery"])


def make_row(content=LONG_TEXT, previous_status="new") -> NewsRow:
    return NewsRow(id=1, title="Льготный лизинг для машиностроения", content=content, previous_status=previous_status)


def make_processor(repo, embedder, annotator):
    settings = Settings(database_url="postgresql://x", amqp_url="amqp://x", gigachat_credentials="key")
    sleeps = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    processor = Processor(repo, embedder, annotator, settings, sleep=fake_sleep)
    return processor, sleeps


async def test_indexes_news_with_summary_industries_and_vector():
    repo, embedder, annotator = FakeRepo(make_row()), FakeEmbedder(), FakeAnnotator(GOOD)
    processor, _ = make_processor(repo, embedder, annotator)

    result = await processor.process(1)

    assert result.outcome is Outcome.INDEXED
    assert result.tokens == 150
    assert repo.saved == {"summary": GOOD.summary, "codes": ["machinery"], "dim": 1024, "model": FakeEmbedder.model}
    # в вектор идут заголовок и выжимка, они в начале текста
    assert embedder.texts[0].startswith("Льготный лизинг для машиностроения\n\n" + GOOD.summary)


async def test_empty_text_is_skipped_without_calls():
    repo, embedder, annotator = FakeRepo(make_row(content="   ")), FakeEmbedder(), FakeAnnotator()
    processor, _ = make_processor(repo, embedder, annotator)

    result = await processor.process(1)

    assert result.outcome is Outcome.SKIPPED
    assert repo.status == "skipped"
    assert annotator.calls == 0 and embedder.texts == []


async def test_short_text_is_skipped():
    repo = FakeRepo(make_row(content="Коротко о главном." * 5))
    processor, _ = make_processor(repo, FakeEmbedder(), FakeAnnotator())

    assert (await processor.process(1)).outcome is Outcome.SKIPPED


async def test_long_text_is_cut_for_embedding():
    repo, embedder = FakeRepo(make_row(content="а" * 50_000)), FakeEmbedder()
    processor, _ = make_processor(repo, embedder, FakeAnnotator(GOOD))

    await processor.process(1)

    assert len(embedder.texts[0]) <= len(make_row().title) + len(GOOD.summary) + EMBEDDING_ARTICLE_CHARS + 4


async def test_already_processed_news_costs_nothing():
    repo, embedder, annotator = FakeRepo(None), FakeEmbedder(), FakeAnnotator()
    processor, _ = make_processor(repo, embedder, annotator)

    result = await processor.process(1)

    assert result.outcome is Outcome.ALREADY_DONE
    assert annotator.calls == 0 and embedder.texts == []


async def test_transient_error_is_retried_with_growing_pause():
    annotator = FakeAnnotator(TransientError("429"), TransientError("503"), GOOD)
    repo = FakeRepo(make_row())
    processor, sleeps = make_processor(repo, FakeEmbedder(), annotator)

    result = await processor.process(1)

    assert result.outcome is Outcome.INDEXED
    assert sleeps == [2.0, 4.0]


async def test_api_error_after_all_attempts_marks_failed_with_reason():
    annotator = FakeAnnotator(*[TransientError("GigaChat: ошибка сервера (500)")] * 4)
    repo = FakeRepo(make_row())
    processor, sleeps = make_processor(repo, FakeEmbedder(), annotator)

    result = await processor.process(1)

    assert result.outcome is Outcome.FAILED
    assert repo.status == "failed" and "500" in repo.reason
    assert annotator.calls == 4 and len(sleeps) == 3


async def test_permanent_error_is_not_retried():
    annotator = FakeAnnotator(PermanentError("GigaChat отклонил запрос (413)"))
    repo = FakeRepo(make_row())
    processor, sleeps = make_processor(repo, FakeEmbedder(), annotator)

    assert (await processor.process(1)).outcome is Outcome.FAILED
    assert annotator.calls == 1 and sleeps == []


async def test_bad_response_is_retried_once():
    annotator = FakeAnnotator(BadResponseError("не JSON"), GOOD)
    repo = FakeRepo(make_row())
    processor, _ = make_processor(repo, FakeEmbedder(), annotator)

    assert (await processor.process(1)).outcome is Outcome.INDEXED
    assert annotator.calls == 2


async def test_bad_response_twice_marks_failed():
    annotator = FakeAnnotator(BadResponseError("не JSON"), BadResponseError("опять не JSON"))
    repo = FakeRepo(make_row())
    processor, _ = make_processor(repo, FakeEmbedder(), annotator)

    assert (await processor.process(1)).outcome is Outcome.FAILED
    assert annotator.calls == 2 and repo.reason == "опять не JSON"


async def test_auth_error_releases_news_and_stops():
    repo = FakeRepo(make_row(previous_status="new"))
    processor, _ = make_processor(repo, FakeEmbedder(), FakeAnnotator(AuthError("401")))

    with pytest.raises(AuthError):
        await processor.process(1)

    assert repo.released and repo.status == "new"


async def test_embedder_failure_marks_failed():
    embedder = FakeEmbedder(errors=[TransientError("embedder недоступен")] * 4)
    repo = FakeRepo(make_row())
    processor, _ = make_processor(repo, embedder, FakeAnnotator(GOOD))

    assert (await processor.process(1)).outcome is Outcome.FAILED
    assert "embedder" in repo.reason


async def test_without_gigachat_only_vector_is_saved():
    repo, embedder = FakeRepo(make_row()), FakeEmbedder()
    processor, _ = make_processor(repo, embedder, None)

    result = await processor.process(1)

    assert result.outcome is Outcome.INDEXED
    assert repo.saved["summary"] is None and repo.saved["codes"] == [] and repo.saved["dim"] == 1024


def test_unknown_industry_is_dropped():
    raw = json.dumps({"summary": "Ставка сохранена.", "industry_codes": ["finance", "space", "finance"]})

    assert parse_annotation(raw, INDUSTRIES).industry_codes == ["finance"]


def test_only_unknown_industries_is_bad_response():
    raw = json.dumps({"summary": "Ставка сохранена.", "industry_codes": ["space"]})

    with pytest.raises(BadResponseError):
        parse_annotation(raw, INDUSTRIES)


@pytest.mark.parametrize("raw", [None, "", "не JSON", json.dumps({"summary": "  ", "industry_codes": ["finance"]}),
                                 json.dumps({"industry_codes": ["finance"]})])
def test_broken_answer_is_bad_response(raw):
    with pytest.raises(BadResponseError):
        parse_annotation(raw, INDUSTRIES)

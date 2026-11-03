"""Тесты обработки новости на фейковых базе, embedder и GigaChat."""

import json

import pytest

from app.config import Settings
from app.db import NewsRow
from app.errors import AuthError, BadResponseError, PermanentError, TransientError
from app.llm import Annotation, SummaryCheck, parse_annotation, parse_check
from app.priority import priority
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

    async def save_indexed(self, news_id, summary, industry_codes, embedding, embedding_model, assessment, note=None):
        self.status = "indexed"
        self.saved = {"summary": summary, "codes": industry_codes, "dim": len(embedding), "model": embedding_model}
        self.assessment = assessment
        self.note = note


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
    """Отдаёт по очереди заданные ответы: Annotation или исключение. Сверка по умолчанию без замечаний."""

    def __init__(self, *responses, checks=()) -> None:
        self.responses = list(responses)
        self.checks = list(checks)
        self.calls = 0
        self.verify_calls = 0
        self.sources = []
        self.feedback = []

    async def annotate(self, title, content, source, feedback=None):
        self.calls += 1
        self.sources.append(source)
        self.feedback.append(feedback)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response, 150

    async def verify(self, title, content, summary):
        self.verify_calls += 1
        response = self.checks.pop(0) if self.checks else SummaryCheck(ok=True, issues=[])
        if isinstance(response, Exception):
            raise response
        return response, 50


GOOD = Annotation(summary="Минпромторг расширил льготный лизинг. Это поддержит заводы.", industry_codes=["machinery"],
                  flags=["government", "scale"], reasons=["Господдержка целой отрасли."])
WRONG = Annotation(summary="Минпромторг расширил лизинг на 900 млрд рублей.", industry_codes=["machinery"],
                   flags=["government", "scale"], reasons=["Господдержка целой отрасли."])
ISSUES = SummaryCheck(ok=False, issues=["В статье нет суммы 900 млрд рублей."])


def make_row(content=LONG_TEXT, previous_status="new", source_trust="media") -> NewsRow:
    return NewsRow(id=1, title="Льготный лизинг для машиностроения", content=content, previous_status=previous_status,
                   source="ТАСС", source_trust=source_trust)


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
    assert result.tokens == 150 + 50
    assert repo.saved == {"summary": GOOD.summary, "codes": ["machinery"], "dim": 1024, "model": FakeEmbedder.model}
    assert annotator.sources == ["ТАСС (СМИ)"]
    assert repo.assessment.priority == "high" and repo.assessment.factors == ["government", "scale"]
    assert repo.assessment.reasons == GOOD.reasons
    assert repo.assessment.summary_check == "ok" and repo.assessment.summary_issues == []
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


async def test_refusal_twice_indexes_without_summary():
    # так GigaChat отвечает на политические и военные темы: текстом вместо JSON
    annotator = FakeAnnotator(BadResponseError("не JSON"), BadResponseError("опять не JSON"))
    repo, embedder = FakeRepo(make_row()), FakeEmbedder()
    processor, _ = make_processor(repo, embedder, annotator)

    result = await processor.process(1)

    assert result.outcome is Outcome.INDEXED and annotator.calls == 2
    assert repo.saved["summary"] is None and repo.saved["dim"] == 1024 and repo.assessment is None
    assert repo.note == "выжимки нет: опять не JSON"
    # вектор считается по заголовку и тексту, статья попадает в поиск
    assert embedder.texts[0].startswith("Льготный лизинг для машиностроения\n\n")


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


async def test_summary_with_issues_is_rewritten_with_feedback():
    annotator = FakeAnnotator(WRONG, GOOD, checks=[ISSUES, SummaryCheck(ok=True, issues=[])])
    repo = FakeRepo(make_row())
    processor, _ = make_processor(repo, FakeEmbedder(), annotator)

    assert (await processor.process(1)).outcome is Outcome.INDEXED
    assert annotator.feedback == [None, ISSUES.issues]
    assert repo.saved["summary"] == GOOD.summary and repo.assessment.summary_check == "ok"


async def test_issues_left_after_rewrite_are_saved():
    annotator = FakeAnnotator(WRONG, WRONG, checks=[ISSUES, ISSUES])
    repo = FakeRepo(make_row())
    processor, _ = make_processor(repo, FakeEmbedder(), annotator)

    assert (await processor.process(1)).outcome is Outcome.INDEXED
    assert annotator.calls == 2 and annotator.verify_calls == 2
    assert repo.assessment.summary_check == "issues" and repo.assessment.summary_issues == ISSUES.issues


async def test_failed_rewrite_keeps_first_summary():
    annotator = FakeAnnotator(WRONG, BadResponseError("не JSON"), BadResponseError("опять не JSON"), checks=[ISSUES])
    repo = FakeRepo(make_row())
    processor, _ = make_processor(repo, FakeEmbedder(), annotator)

    assert (await processor.process(1)).outcome is Outcome.INDEXED
    assert repo.saved["summary"] == WRONG.summary and repo.assessment.summary_check == "issues"


async def test_failed_check_saves_unchecked_summary():
    annotator = FakeAnnotator(GOOD, checks=[PermanentError("GigaChat отклонил запрос (400)")])
    repo = FakeRepo(make_row())
    processor, _ = make_processor(repo, FakeEmbedder(), annotator)

    assert (await processor.process(1)).outcome is Outcome.INDEXED
    assert repo.saved["summary"] == GOOD.summary and repo.assessment.summary_check is None


async def test_official_source_adds_factor():
    small = Annotation(summary="Банк России опубликовал мониторинг ставок.", industry_codes=["finance"],
                       flags=["macro"], reasons=["Данные о ставках по вкладам."])
    repo = FakeRepo(make_row(source_trust="official"))
    processor, _ = make_processor(repo, FakeEmbedder(), FakeAnnotator(small))

    await processor.process(1)

    assert repo.assessment.factors == ["macro", "official"] and repo.assessment.priority == "medium"


async def test_region_without_region_places_is_dropped():
    roads = Annotation(summary="Правительство выделит средства на дороги в Дагестане.", industry_codes=["construction"],
                       flags=["government", "region", "scale"], reasons=["Решение правительства."])
    repo = FakeRepo(make_row())
    processor, _ = make_processor(repo, FakeEmbedder(), FakeAnnotator(roads))

    await processor.process(1)

    assert repo.assessment.factors == ["government", "scale"]


async def test_region_with_region_places_is_kept():
    debt = Annotation(summary="Тюменская область увеличит госдолг.", industry_codes=["macro"],
                      flags=["government", "region"], reasons=["Бюджет региона."])
    row = make_row(content="Власти Тюменской области планируют выпустить облигации. " * 10)
    repo = FakeRepo(row)
    processor, _ = make_processor(repo, FakeEmbedder(), FakeAnnotator(debt))

    await processor.process(1)

    assert repo.assessment.factors == ["government", "region"] and repo.assessment.priority == "high"


@pytest.mark.parametrize("factors, expected", [
    (["government", "scale"], "high"),
    (["region", "scale"], "high"),
    # мировые рынки и показатели без решения властей или региона: не выше среднего
    (["macro", "scale", "official"], "medium"),
    (["region", "private"], "low"),
    (["macro", "official"], "medium"),
    (["official"], "low"),
    ([], "low"),
])
def test_priority_by_factors(factors, expected):
    assert priority(factors) == expected


def test_check_without_issues_counts_as_ok():
    assert parse_check(json.dumps({"ok": False, "issues": [" "]})) == SummaryCheck(ok=True, issues=[])


async def test_without_gigachat_only_vector_is_saved():
    repo, embedder = FakeRepo(make_row()), FakeEmbedder()
    processor, _ = make_processor(repo, embedder, None)

    result = await processor.process(1)

    assert result.outcome is Outcome.INDEXED
    assert repo.saved["summary"] is None and repo.saved["codes"] == [] and repo.saved["dim"] == 1024
    assert repo.assessment is None


FLAGS = {"government": True, "macro": True, "region": False, "scale": True, "private": False,
         "reasons": ["Решение Банка России.", " "]}


def test_unknown_industry_is_dropped():
    raw = json.dumps({"summary": "Ставка сохранена.", "industry_codes": ["finance", "space", "finance"], **FLAGS})

    annotation = parse_annotation(raw, INDUSTRIES)
    assert annotation.industry_codes == ["finance"]
    assert annotation.flags == ["government", "macro", "scale"] and annotation.reasons == ["Решение Банка России."]


def test_only_unknown_industries_is_bad_response():
    raw = json.dumps({"summary": "Ставка сохранена.", "industry_codes": ["space"], **FLAGS})

    with pytest.raises(BadResponseError):
        parse_annotation(raw, INDUSTRIES)


@pytest.mark.parametrize("raw", [None, "", "не JSON",
                                 json.dumps({"summary": "  ", "industry_codes": ["finance"], **FLAGS}),
                                 json.dumps({"industry_codes": ["finance"], **FLAGS}),
                                 json.dumps({"summary": "Ставка сохранена.", "industry_codes": ["finance"]})])
def test_broken_answer_is_bad_response(raw):
    with pytest.raises(BadResponseError):
        parse_annotation(raw, INDUSTRIES)

"""Тесты обработки новости на фейковых базе, embedder и модели."""

import json
from collections import Counter
from datetime import datetime, timezone

import pytest

from app.config import Settings
from app.db import NewsRow
from app.errors import AuthError, BadResponseError, PermanentError, TransientError
from app.llm import ANNOTATION_VERSION, Annotation, SummaryCheck, clean_topic, parse_annotation, parse_check
from app.priority import (IMPACT_FACTOR, Answers, Scale, answers_from_v1, coverage_points, estimate, raw_points,
                          score)
from app.processor import EMBEDDING_ARTICLE_CHARS, Outcome, Processor

INDUSTRIES = {"finance": "Финансы и банки", "machinery": "Машиностроение", "other": "Прочее"}
REGION_NAMES = {"05": "Республика Дагестан", "66": "Свердловская область", "72": "Тюменская область"}
LONG_TEXT = "Минпромторг расширил программу льготного лизинга для машиностроителей. " * 20


class FakeRepo:
    def __init__(self, row: NewsRow | None, similarity: float = 0.0) -> None:
        self.row = row
        self.saved = None
        self.status = row.previous_status if row else None
        self.reason = None
        self.released = False
        self.regions = None
        # темы: название → id; similarity – близость, которую вернет поиск ближайшей темы
        self.topics: dict[str, int] = {}
        self.similarity = similarity
        # резонанс и соседи по событию, которые вернет поиск соседей
        self.coverage, self.neighbors = 1, []
        self.raised = None
        self.saved_coverage = None

    async def claim(self, news_id, include_unsummarized, version=0):
        return self.row

    async def release(self, row):
        self.released = True
        self.status = row.previous_status

    async def mark_skipped(self, news_id, reason):
        self.status, self.reason = "skipped", reason

    async def mark_failed(self, news_id, reason):
        self.status, self.reason = "failed", reason

    async def save_indexed(self, news_id, summary, industry_codes, embedding, embedding_model, assessment, regions,
                           note=None, coverage=None):
        self.status = "indexed"
        self.saved_coverage = coverage
        self.saved = {"summary": summary, "codes": industry_codes, "dim": len(embedding), "model": embedding_model}
        self.assessment = assessment
        self.regions = regions
        self.note = note

    async def event_neighbors(self, news_id, published_at, embedding, publisher):
        return self.coverage, self.neighbors

    async def raise_coverage(self, ids, coverage):
        self.raised = (ids, coverage)

    async def topic_by_name(self, name):
        return self.topics.get(name)

    async def nearest_topic(self, embedding):
        if not self.topics:
            return None
        name, topic_id = next(iter(self.topics.items()))
        return topic_id, name, self.similarity

    async def add_topic(self, name, embedding):
        self.topics[name] = len(self.topics) + 1
        return self.topics[name]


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
        self.places = []

    async def annotate(self, title, content, source, feedback=None, places=None):
        self.calls += 1
        self.sources.append(source)
        self.feedback.append(feedback)
        self.places.append(places)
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


FEDERAL = Answers(authority="federal", reach="country", impact="direct")


def test_prompts_are_not_tied_to_economy():
    from app import llm, search

    for prompt in (llm.SYSTEM_PROMPT, search.SYSTEM_PROMPT):
        assert "министерства экономики" not in prompt
    assert "здоровье" in llm.SYSTEM_PROMPT and "образование" in llm.SYSTEM_PROMPT


def test_answers_saved_before_version_4_are_read():
    # до версии разметки 4 ответ о последствиях хранился под ключом economy
    answers = Answers.from_dict({"authority": "none", "reach": "city", "economy": "direct", "figures": False,
                                 "abroad": "no", "trivia": False})
    assert answers.impact == "direct"
GOOD = Annotation(summary="Минпромторг расширил льготный лизинг. Это поддержит заводы.", industry_codes=["machinery"],
                  answers=FEDERAL, reasons=["Господдержка целой отрасли."], topics=["льготный лизинг"])
WRONG = Annotation(summary="Минпромторг расширил лизинг на 900 млрд рублей.", industry_codes=["machinery"],
                   answers=FEDERAL, reasons=["Господдержка целой отрасли."], topics=["льготный лизинг"])
ISSUES = SummaryCheck(ok=False, issues=["В статье нет суммы 900 млрд рублей."])


def make_row(content=LONG_TEXT, previous_status="new", source_trust="media", title="Льготный лизинг для машиностроения",
             source_region=None) -> NewsRow:
    return NewsRow(id=1, title=title, content=content, previous_status=previous_status,
                   source="ТАСС", source_trust=source_trust, source_region=source_region,
                   published_at=datetime(2026, 11, 12, 9, 0, tzinfo=timezone.utc), publisher="tass.ru")


def make_processor(repo, embedder, annotator):
    settings = Settings(database_url="postgresql://x", amqp_url="amqp://x", gigachat_credentials="key")
    sleeps = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    processor = Processor(repo, embedder, annotator, settings, sleep=fake_sleep, region_names=REGION_NAMES)
    return processor, sleeps


async def test_indexes_news_with_summary_industries_and_vector():
    repo, embedder, annotator = FakeRepo(make_row()), FakeEmbedder(), FakeAnnotator(GOOD)
    processor, _ = make_processor(repo, embedder, annotator)

    result = await processor.process(1)

    assert result.outcome is Outcome.INDEXED
    assert result.tokens == 150 + 50
    assert repo.saved == {"summary": GOOD.summary, "codes": ["machinery"], "dim": 1024, "model": FakeEmbedder.model}
    assert annotator.sources == ["ТАСС (СМИ)"]
    assert repo.assessment.priority == "high" and repo.assessment.score == 8
    assert repo.assessment.factors == ["authority_federal", "reach_country", "impact_direct"]
    assert repo.assessment.abroad == "no" and repo.assessment.version == ANNOTATION_VERSION
    assert repo.assessment.reasons == GOOD.reasons
    assert repo.assessment.summary_check == "ok" and repo.assessment.summary_issues == []
    # в вектор идут заголовок и выжимка, они в начале текста
    assert embedder.texts[-1].startswith("Льготный лизинг для машиностроения\n\n" + GOOD.summary)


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

    assert len(embedder.texts[-1]) <= len(make_row().title) + len(GOOD.summary) + EMBEDDING_ARTICLE_CHARS + 4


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
    assert embedder.texts[-1].startswith("Льготный лизинг для машиностроения\n\n")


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


def annotation(answers: Answers, regions=None, topics=()) -> Annotation:
    return Annotation(summary="Выжимка.", industry_codes=["other"], answers=answers, reasons=["Причина."],
                      topics=list(topics), regions=regions)


async def test_official_source_adds_point():
    figures = Answers(reach="country", impact="direct", figures=True)
    repo = FakeRepo(make_row(source_trust="official"))
    processor, _ = make_processor(repo, FakeEmbedder(), FakeAnnotator(annotation(figures)))

    await processor.process(1)

    assert "official" in repo.assessment.factors
    assert repo.assessment.raw == pytest.approx(score(figures, official=False).raw + 1)


async def test_places_are_offered_to_model_and_only_confirmed_are_kept():
    # Екатеринбург упомянут случайно: модель оставляет только Тюменскую область
    row = make_row(title="Тюменская область увеличит госдолг",
                   content="Власти Тюменской области выпустят облигации. Эксперт из Екатеринбурга оценил план. " * 5)
    regional = Answers(authority="regional", reach="region", impact="direct")
    repo = FakeRepo(row)
    annotator = FakeAnnotator(annotation(regional, regions=["72"]))
    processor, _ = make_processor(repo, FakeEmbedder(), annotator)

    await processor.process(1)

    assert annotator.places == [{"72": "Тюменская область", "66": "Свердловская область"}]
    assert repo.regions == ["72"]
    # решение властей региона важнее для самого региона, чем для всех
    assert repo.assessment.score_local > repo.assessment.score


async def test_model_cannot_add_region_without_places():
    # «дороги в Дагестане»: в тексте Дагестан, модель отвечает Свердловской областью – она не из мест статьи
    row = make_row(title="Дороги в Дагестане", content="Правительство выделит средства на дороги в Дагестане. " * 10)
    repo = FakeRepo(row)
    annotator = FakeAnnotator(annotation(FEDERAL, regions=[]))
    processor, _ = make_processor(repo, FakeEmbedder(), annotator)

    await processor.process(1)

    assert annotator.places == [{"05": "Республика Дагестан"}]
    assert repo.regions == []


async def test_article_without_places_gets_source_region():
    row = make_row(title="Возле кольцевой фура снесла внедорожник",
                   content="Авария произошла утром, пострадавших нет, движение затруднено. " * 10, source_region="66")
    repo = FakeRepo(row)
    processor, _ = make_processor(repo, FakeEmbedder(),
                                  FakeAnnotator(annotation(Answers(reach="object", trivia=True))))

    await processor.process(1)

    assert repo.regions == ["66"]
    assert repo.assessment.score == 1


async def test_abroad_news_has_no_regions_and_low_score():
    abroad = Answers(reach="country", impact="direct", figures=True, abroad="only")
    row = make_row(title="Индекс настроений потребителей в США вырос",
                   content="Индекс потребительских настроений в США в ноябре неожиданно вырос. " * 10, source_region="66")
    repo = FakeRepo(row)
    processor, _ = make_processor(repo, FakeEmbedder(), FakeAnnotator(annotation(abroad)))

    await processor.process(1)

    assert repo.regions == [] and repo.assessment.abroad == "only"
    assert repo.assessment.score <= 3 and "abroad_only" in repo.assessment.factors


async def test_without_model_regions_come_from_places():
    row = make_row(title="В Екатеринбурге открыли сквер", content="Новый сквер открыли в центре Екатеринбурга. " * 10)
    repo = FakeRepo(row)
    processor, _ = make_processor(repo, FakeEmbedder(), None)

    await processor.process(1)

    assert repo.regions == ["66"] and repo.assessment is None


async def test_new_topic_is_added_and_same_topic_is_reused():
    repo = FakeRepo(make_row())
    processor, _ = make_processor(repo, FakeEmbedder(),
                                  FakeAnnotator(annotation(FEDERAL, topics=["льготный лизинг", "льготный лизинг"])))

    await processor.process(1)

    assert repo.topics == {"льготный лизинг": 1} and repo.assessment.topic_ids == [1]


async def test_close_topic_is_merged_and_far_topic_is_new():
    # близость синонимов у EmbeddingsGigaR – 0,95 и выше
    repo = FakeRepo(make_row(), similarity=0.96)
    repo.topics = {"цены на топливо": 7}
    processor, _ = make_processor(repo, FakeEmbedder(),
                                  FakeAnnotator(annotation(FEDERAL, topics=["стоимость топлива"])))
    await processor.process(1)
    assert repo.assessment.topic_ids == [7] and "стоимость топлива" not in repo.topics

    # 0,9 у EmbeddingsGigaR – уже разные темы: так близки, например, «тюменская область» и «омская область»
    far = FakeRepo(make_row(), similarity=0.9)
    far.topics = {"цены на топливо": 7}
    processor, _ = make_processor(far, FakeEmbedder(), FakeAnnotator(annotation(FEDERAL, topics=["непогода"])))
    await processor.process(1)
    assert far.assessment.topic_ids == [far.topics["непогода"]] and far.topics["непогода"] != 7


def raw(answers, coverage=1, local=False):
    return raw_points(answers, False, coverage, local)


def test_raw_points_order_events_sensibly():
    federal = Answers(authority="federal", reach="country", impact="direct")
    statement = Answers(reach="country", impact="indirect")
    yard = Answers(reach="object", trivia=True)
    regional = Answers(authority="regional", reach="region", impact="direct")
    usa = Answers(reach="country", impact="direct", figures=True, abroad="only")
    # решение правительства важнее заявления, заявление важнее беседок во дворе
    assert raw(federal) > raw(statement) > raw(yard)
    # решение властей региона для самого региона весит как федеральное, для страны – намного меньше
    assert raw(regional, local=True) >= raw(federal, local=True) - 1 and raw(regional) < raw(federal) - 2
    # показатели США: решения и цифры чужие, балл мал
    assert raw(usa) < raw(Answers(reach="country", impact="direct", figures=True)) / 2
    # «мелочь» считается, только если у события нет последствий для людей: цены в городе – не мелочь
    prices = Answers(reach="city", impact="direct")
    assert raw(Answers(reach="city", impact="direct", trivia=True)) == raw(prices)


def test_coverage_adds_point_for_each_doubling():
    statement = Answers(reach="country", impact="direct")
    # 8 изданий – 3 очка, больше 16 изданий балл не растет
    assert raw(statement, coverage=8) == pytest.approx(raw(statement) + 3)
    assert coverage_points(64) == coverage_points(16) == 4
    assert coverage_points(1) == 0


def test_scale_spreads_scores_over_week():
    raws = [float(value) for value in range(1000)]
    scale = Scale.calibrate(raws, raws)
    steps = Counter(Scale.step(value, scale.general) for value in raws)
    # 10 – верхний 1% недели, 9 – следующие 2%, все ступени заняты
    assert (steps[10], steps[9]) == (9, 20) and set(steps) == set(range(1, 11))


def test_equal_raw_points_on_threshold_go_down():
    # 60% статей с одинаковым маленьким баллом: все они 1, а не 4
    raws = [1.0] * 600 + [float(value) for value in range(2, 402)]
    scale = Scale.calibrate(raws, raws)
    assert Scale.step(1.0, scale.general) == 1


def test_few_articles_use_default_scale():
    assert Scale.calibrate([1.0] * 10, []) == Scale()


def test_answers_estimated_from_similar_articles():
    federal = Answers(authority="federal", reach="country", impact="direct")
    yard = Answers(reach="city", trivia=True)
    estimated = estimate([(federal, 0.9), (federal, 0.8), (yard, 0.95)])
    assert (estimated.authority, estimated.reach, estimated.trivia) == ("federal", "country", False)
    assert estimate([]) is None


@pytest.mark.parametrize("value, expected", [(10, "high"), (7, "high"), (6, "medium"), (4, "medium"), (3, "low")])
def test_band(value, expected):
    assert score(Answers(), False).band == "low"
    from app.priority import band
    assert band(value) == expected


def test_answers_from_old_flags():
    answers = answers_from_v1(["government", "scale"])
    assert (answers.authority, answers.reach, answers.impact) == ("federal", "country", "direct")
    assert answers_from_v1(["region", "private"]).trivia is True


def test_check_without_issues_counts_as_ok():
    assert parse_check(json.dumps({"ok": False, "issues": [" "]})) == SummaryCheck(ok=True, issues=[])


async def test_without_gigachat_only_vector_is_saved():
    repo, embedder = FakeRepo(make_row()), FakeEmbedder()
    processor, _ = make_processor(repo, embedder, None)

    result = await processor.process(1)

    assert result.outcome is Outcome.INDEXED
    assert repo.saved["summary"] is None and repo.saved["codes"] == [] and repo.saved["dim"] == 1024
    assert repo.assessment is None


ANSWER = {"authority": "federal", "reach": "country", "impact": "direct", "figures": True, "abroad": "no",
          "trivia": False, "topics": ["Ключевая ставка.", "ключевая  ставка"], "reasons": ["Решение Банка России.", " "]}


def test_unknown_industry_is_dropped():
    raw = json.dumps({"summary": "Ставка сохранена.", "industry_codes": ["finance", "space", "finance"], **ANSWER})

    annotation = parse_annotation(raw, INDUSTRIES)
    assert annotation.industry_codes == ["finance"]
    assert annotation.answers == Answers(authority="federal", reach="country", impact="direct", figures=True)
    assert annotation.reasons == ["Решение Банка России."]
    # одинаковые темы в разном написании сводятся в одну
    assert annotation.topics == ["ключевая ставка"] and annotation.regions is None


def test_authority_needs_named_decision():
    statement = json.dumps({"summary": "Мишустин призвал развивать космос.", "industry_codes": ["finance"], **ANSWER,
                            "decision": " "})
    assert parse_annotation(statement, INDUSTRIES).answers.authority == "none"
    # вместо пустой строки модель пишет «none»
    teacher = json.dumps({"summary": "Педагог победил в конкурсе.", "industry_codes": ["finance"], **ANSWER,
                          "decision": "none"})
    assert parse_annotation(teacher, INDUSTRIES).answers.authority == "none"

    decision = json.dumps({"summary": "Ставка сохранена.", "industry_codes": ["finance"], **ANSWER,
                           "decision": "сохранить ключевую ставку"})
    annotation = parse_annotation(decision, INDUSTRIES)
    assert (annotation.answers.authority, annotation.decision) == ("federal", "сохранить ключевую ставку")


async def test_coverage_of_event_raises_importance_and_neighbors():
    statement = Answers(reach="country", impact="indirect")
    alone = FakeRepo(make_row())
    processor, _ = make_processor(alone, FakeEmbedder(), FakeAnnotator(annotation(statement)))
    await processor.process(1)

    # о том же событии написали еще 7 изданий: у статьи балл выше, у соседей резонанс поднимается до 8
    covered = FakeRepo(make_row())
    covered.coverage, covered.neighbors = 8, [5, 6]
    processor, _ = make_processor(covered, FakeEmbedder(), FakeAnnotator(annotation(statement)))
    await processor.process(1)

    assert covered.saved_coverage == 8 and covered.raised == ([5, 6], 8)
    assert covered.assessment.raw == pytest.approx(alone.assessment.raw + 3 * IMPACT_FACTOR["indirect"])
    assert "coverage" in covered.assessment.factors and "coverage" not in alone.assessment.factors


def test_regions_are_mapped_from_place_names():
    raw = json.dumps({"summary": "Ставка сохранена.", "industry_codes": ["finance"], **ANSWER,
                      "regions": ["Тюменская область", "Москва"]})

    annotation = parse_annotation(raw, INDUSTRIES, {"72": "Тюменская область", "66": "Свердловская область"})
    assert annotation.regions == ["72"]


def test_clean_topic():
    assert clean_topic(" «Цены на топливо». ") == "цены на топливо"


def test_only_unknown_industries_is_bad_response():
    raw = json.dumps({"summary": "Ставка сохранена.", "industry_codes": ["space"], **ANSWER})

    with pytest.raises(BadResponseError):
        parse_annotation(raw, INDUSTRIES)


@pytest.mark.parametrize("raw", [None, "", "не JSON",
                                 json.dumps({"summary": "  ", "industry_codes": ["finance"], **ANSWER}),
                                 json.dumps({"industry_codes": ["finance"], **ANSWER}),
                                 json.dumps({"summary": "Ставка сохранена.", "industry_codes": ["finance"]}),
                                 json.dumps({"summary": "Ставка.", "industry_codes": ["finance"],
                                             **{**ANSWER, "reach": "galaxy"}})])
def test_broken_answer_is_bad_response(raw):
    with pytest.raises(BadResponseError):
        parse_annotation(raw, INDUSTRIES)

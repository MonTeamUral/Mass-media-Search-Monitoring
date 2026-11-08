"""Разметка поисковых запросов жителей на фейковых базе, embedder и модели."""

import json

import pytest

from app.config import Settings
from app.errors import BadResponseError, TransientError
from app.search import (
    NO_SPHERE,
    SEARCH_VERSION,
    QueryRow,
    SearchAnnotator,
    Sphere,
    is_site,
    parse_labels,
    request_text,
    response_schema,
    system_prompt,
)

SPHERES = [Sphere(1, "Цены", "подорожание"), Sphere(4, "Жилье и ЖКХ", "ипотека, тарифы")]
ROWS = [
    QueryRow(10, "ипотека", [{"title": "Ипотека рухнула почти вдвое в октябре", "url": "https://n.test/1"}]),
    QueryRow(11, "енисей динамо"),
    QueryRow(12, "германия", [{"title": "Германия не поставит Patriot"}, {"title": " "}]),
]


def settings(**values) -> Settings:
    return Settings(database_url="postgresql://test", amqp_url="amqp://test", **values)


class FakeRepo:
    def __init__(self, rows: list[QueryRow]) -> None:
        self.rows = rows
        self.saved: dict[int, tuple] = {}
        self.failed: dict[int, str] = {}

    async def search_queries_to_annotate(self, version, max_attempts, limit):
        return self.rows[:limit]

    async def search_spheres(self):
        return SPHERES

    async def save_search_label(self, query_id, label, embedding, version):
        self.saved[query_id] = (label, embedding, version)

    async def search_failed(self, query_ids, error):
        for query_id in query_ids:
            self.failed[query_id] = error


class FakeEmbedder:
    def __init__(self) -> None:
        self.texts: list[str] = []

    async def embed(self, texts):
        self.texts.extend(texts)
        return [[0.1] * 4 for _ in texts]


class FakeAnnotator:
    def __init__(self, answers: list) -> None:
        self.answers = answers
        self.requests: list[str] = []

    async def complete_json(self, system, user, name, schema):
        self.requests.append(user)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer, 100


def answer(*items) -> str:
    return json.dumps({"items": list(items)}, ensure_ascii=False)


def item(n, kind, sphere=NO_SPHERE, concern="calm", summary="пояснение"):
    return {"n": n, "kind": kind, "sphere": sphere, "concern": concern, "summary": summary}


def test_sites_are_navigation():
    assert is_site("vk.com")
    assert is_site("сбербанк онлайн www")
    assert is_site("https сайт")
    assert is_site("почта mail.ru вход")
    assert not is_site("ипотека")
    assert not is_site("цены на бензин 2026")
    assert not is_site("коммуналка")


def test_schema_and_prompt_take_spheres_from_base():
    schema = response_schema(["Цены", "Жилье и ЖКХ"])
    sphere = schema["properties"]["items"]["items"]["properties"]["sphere"]
    assert sphere["enum"] == ["Цены", "Жилье и ЖКХ", NO_SPHERE]
    prompt = system_prompt(SPHERES)
    assert "Цены: подорожание" in prompt and "Жилье и ЖКХ: ипотека, тарифы" in prompt


def test_request_lists_queries_with_news():
    text = request_text(ROWS)
    assert "1. «ипотека»" in text
    assert "Ипотека рухнула почти вдвое в октябре" in text
    assert "2. «енисей динамо»\n   Новостей нет." in text
    # пустые заголовки не попадают в запрос
    assert "3. «германия»\n   Новости: Германия не поставит Patriot." in text


def test_parse_labels_keeps_sphere_and_concern_only_for_mood():
    raw = answer(
        item(1, "mood", "жилье и жкх", "worry", "ипотека дорожает"),
        item(2, "entertainment", "Цены", "alarm"),
        item(3, "mood", "Неизвестная сфера", "calm"),
        item(7, "mood"),
        {"n": "x"},
    )
    labels = parse_labels(raw, ROWS, SPHERES)
    assert set(labels) == {10, 11, 12}
    assert (labels[10].kind, labels[10].sphere_id, labels[10].concern) == ("mood", 4, 1)
    assert labels[10].summary == "ипотека дорожает"
    assert (labels[11].sphere_id, labels[11].concern) == (None, None)
    # сфера не из списка – настроение без сферы
    assert (labels[12].kind, labels[12].sphere_id, labels[12].concern) == ("mood", None, 0)


@pytest.mark.parametrize("raw", [None, "", "не json", json.dumps({"items": "нет"}), json.dumps({"x": []})])
def test_parse_labels_rejects_bad_answers(raw):
    with pytest.raises(BadResponseError):
        parse_labels(raw, ROWS, SPHERES)


async def test_run_once_labels_queries_and_marks_sites_without_model():
    repo = FakeRepo([QueryRow(9, "vk.com"), *ROWS])
    embedder = FakeEmbedder()
    annotator = FakeAnnotator([
        answer(item(1, "mood", "Жилье и ЖКХ", "worry", "ипотека дорожает"), item(2, "entertainment"),
               item(3, "navigation"))
    ])
    stats = await SearchAnnotator(repo, embedder, annotator, settings(search_batch_size=8)).run_once()

    assert stats == {"site": 1, "labeled": 3, "failed": 0, "tokens": 100}
    assert repo.saved[9][0].kind == "navigation" and repo.saved[9][1] is None
    assert len(annotator.requests) == 1 and "vk.com" not in annotator.requests[0]
    label, vector, version = repo.saved[10]
    assert (label.kind, label.sphere_id, version) == ("mood", 4, SEARCH_VERSION)
    assert vector is not None
    # вектор – по запросу с пояснением; переходу на сайт (vk.com) вектор не нужен
    assert embedder.texts == ["ипотека. ипотека дорожает", "енисей динамо. пояснение", "германия. пояснение"]
    # переход на сайт решают правила: если модель все же его назвала, это «прочее»
    assert repo.saved[12][0].kind == "other"


def test_model_does_not_choose_navigation():
    from app.search import MODEL_KINDS

    kind = response_schema(["Цены"])["properties"]["items"]["items"]["properties"]["kind"]
    assert kind["enum"] == list(MODEL_KINDS) and "navigation" not in kind["enum"]
    assert "navigation" not in system_prompt(SPHERES)


async def test_run_once_counts_failures_and_missing_answers():
    repo = FakeRepo(ROWS)
    annotator = FakeAnnotator([TransientError("таймаут"), answer(item(1, "other"))])
    stats = await SearchAnnotator(repo, FakeEmbedder(), annotator, settings(search_batch_size=2)).run_once()

    # первая пачка (10, 11) упала, во второй (12) модель ответила
    assert stats["failed"] == 2 and stats["labeled"] == 1
    assert set(repo.failed) == {10, 11}
    assert repo.saved[12][0].kind == "other"


async def test_run_once_without_model_only_marks_sites():
    repo = FakeRepo([QueryRow(9, "ozon.ru"), *ROWS])
    stats = await SearchAnnotator(repo, FakeEmbedder(), None, settings()).run_once()
    assert stats["site"] == 1 and set(repo.saved) == {9}
    assert not repo.failed


async def test_run_once_reports_missing_queries():
    repo = FakeRepo(ROWS)
    annotator = FakeAnnotator([answer(item(1, "event"))])
    stats = await SearchAnnotator(repo, FakeEmbedder(), annotator, settings()).run_once()
    assert stats["labeled"] == 1 and stats["failed"] == 2
    assert repo.failed[11] == "модель не ответила про этот запрос"


UA_NEWS = [{"title": "ТЦК изменили тактику на блокпостах", "url": "https://fakty.ua/ru/481780-tck", "source": "ФАКТЫ"},
           {"title": "Ответственность за вмешательство в работу ТЦК", "url": "https://kiev.politeka.net.ua/ru/1"}]


def test_request_shows_news_sites():
    text = request_text([QueryRow(1, "блокпост", UA_NEWS)])
    assert "ТЦК изменили тактику на блокпостах (fakty.ua)" in text
    assert "(kiev.politeka.net.ua)" in text


def test_foreign_news_only_when_all_sites_are_foreign():
    from app.search import foreign_news

    assert foreign_news(QueryRow(1, "блокпост", UA_NEWS), ("ua",))
    mixed = UA_NEWS + [{"title": "Новость", "url": "https://www.e1.ru/text/1"}]
    assert not foreign_news(QueryRow(2, "блокпост", mixed), ("ua",))
    assert not foreign_news(QueryRow(3, "ипотека"), ("ua",))
    assert not foreign_news(QueryRow(1, "блокпост", UA_NEWS), ())


async def test_query_about_other_country_is_not_residents_concern():
    repo = FakeRepo([QueryRow(20, "блокпост", UA_NEWS), QueryRow(21, "ипотека", ROWS[0].context)])
    annotator = FakeAnnotator([answer(item(1, "mood", "Цены", "worry", "штрафы ТЦК"),
                                      item(2, "mood", "Жилье и ЖКХ", "worry", "ипотека дорожает"))])
    await SearchAnnotator(repo, FakeEmbedder(), annotator, settings()).run_once()
    blockpost = repo.saved[20][0]
    assert (blockpost.kind, blockpost.sphere_id, blockpost.concern) == ("event", None, None)
    # пояснение модели остается: его видно в разделе «Скрыто»
    assert blockpost.summary == "штрафы ТЦК"
    assert repo.saved[21][0].kind == "mood"


def test_summary_comes_before_kind():
    # модель пишет пояснение раньше, чем решает, что это за запрос
    properties = list(response_schema(["Цены"])["properties"]["items"]["items"]["properties"])
    assert properties[:3] == ["n", "summary", "kind"]

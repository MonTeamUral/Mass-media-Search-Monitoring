"""Чат ассистента: проверки запроса, ответ без модели и поток ответа с поддельной моделью.

Поддельная модель отвечает шаблонным отказом GigaChat, если в запросе есть материал со словом «Спорная»:
так настоящая модель отказывает на страницы с чувствительными темами.
"""

import itertools
import json
import re

import httpx
import pytest

from app.schemas import ChatRequest
from app.services import assistant
from tests.helpers import add_news, add_source, register, set_focus

CHAT_URL = "/api/assistant/chat"
_users = itertools.count()


async def ask(client, body: dict) -> httpx.Response:
    """Вопрос от вошедшего пользователя: без входа ассистент не отвечает."""
    headers = await register(client, f"assistant{next(_users)}@example.ru")
    return await client.post(CHAT_URL, json=body, headers=headers)


def question(text: str) -> dict:
    return {"messages": [{"role": "user", "content": text}]}


def parse_events(body: str) -> list[tuple[str, object]]:
    """Поток text/event-stream: [(имя события, данные), ...]."""
    events = []
    for block in body.strip().split("\n\n"):
        name = re.search(r"^event: (.*)$", block, re.MULTILINE).group(1)
        data = json.loads(re.search(r"^data: (.*)$", block, re.MULTILINE).group(1))
        events.append((name, data))
    return events


GIGACHAT_REFUSAL = ("Генеративные языковые модели не обладают собственным мнением – их ответы являются обобщением "
                    "информации, находящейся в открытом доступе. Чтобы избежать ошибок и неправильного толкования, "
                    "разговоры на чувствительные темы могут быть ограничены.")


@pytest.fixture
def fake_model(monkeypatch):
    """Модель с API в формате OpenAI: отвечает двумя кусками текста или шаблонным отказом. Запросы к ней видны."""
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        requests.append(payload)
        refused = any("Спорная" in message["content"] for message in payload["messages"])
        parts = [GIGACHAT_REFUSAL[:60], GIGACHAT_REFUSAL[60:]] if refused else ["Ставку сохранили ", "[1]."]
        if not payload.get("stream"):
            # короткая проверка материала – обычный ответ, не поток
            return httpx.Response(200, json={"choices": [{"message": {"content": "".join(parts)[:120]}}]})
        chunks = [{"choices": [{"delta": {"content": text}}]} for text in parts]
        body = "".join(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        assistant.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs)
    )

    # решение о поиске – отдельный короткий запрос, здесь он не нужен
    async def no_search(request, articles, profile=None):
        return ""

    monkeypatch.setattr(assistant, "plan_search", no_search)
    return requests


async def test_last_message_must_be_question(client):
    response = await ask(client, {"messages": [{"role": "assistant", "content": "Здравствуйте!"}]})

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["field"] == "messages"
    assert error["message"] == "Последнее сообщение должно быть вопросом."


async def test_unknown_article_is_404(client):
    response = await ask(client, {**question("О чем статья?"), "article_id": 999999})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_embedder_down_is_503(client, fake_embeddings):
    fake_embeddings.fail = True

    response = await ask(client, question("Что со ставкой?"))

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "embedder_unavailable"


async def test_without_materials_model_answers_from_knowledge(client, fake_model):
    # статей по вопросу нет, поиск в интернете не настроен: раньше ассистент отвечал заготовкой и не звал модель
    response = await ask(client, question("Что такое ключевая ставка?"))

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert [name for name, _ in parse_events(response.text)] == ["sources", "delta", "done"]
    assert assistant.NO_MATERIALS in fake_model[0]["messages"][-2]["content"]
    assert "по своим знаниям" in fake_model[0]["messages"][0]["content"]


async def test_answer_streams_with_article_sources(client, db, fake_model):
    source_id = await add_source(db, "Банк России", trust="official")
    news_id = await add_news(db, source_id, "Банк России сохранил ключевую ставку", ["finance"])

    response = await ask(client, question("Что решили со ставкой?"))

    events = parse_events(response.text)
    # короткий ответ приходит одним куском: начало придерживается, пока не ясно, что это не шаблонный отказ
    assert [name for name, _ in events] == ["sources", "delta", "done"]
    sources = events[0][1]
    assert sources[0]["kind"] == "article" and sources[0]["id"] == news_id
    assert "".join(data["text"] for name, data in events if name == "delta") == "Ставку сохранили [1]."
    # статьи идут модели в последнем сообщении пользователя, между метками
    last_user = fake_model[0]["messages"][-2]
    assert last_user["role"] == "user"
    assert "<материалы>" in last_user["content"]
    assert "Банк России сохранил ключевую ставку (Банк России, официальный источник" in last_user["content"]


async def test_refused_material_is_dropped_and_answer_built_on_the_rest(client, db, fake_model):
    source_id = await add_source(db, "Банк России", trust="official")
    kept = await add_news(db, source_id, "Банк России сохранил ключевую ставку", ["finance"])
    await add_news(db, source_id, "Спорная заметка про ставку", ["finance"])

    response = await ask(client, question("Что решили со ставкой?"))

    events = parse_events(response.text)
    names = [name for name, _ in events]
    assert names == ["sources", "status", "sources", "delta", "done"]
    assert len(events[0][1]) == 2  # сначала оба материала
    assert [source["id"] for source in events[2][1]] == [kept]  # после проверки остался один
    assert events[3][1]["text"] == "Ставку сохранили [1]."
    assert "собственным мнением" not in response.text  # шаблонный отказ пользователь не видит
    # первый ответ, две проверки материалов по одному и ответ по оставшемуся
    assert [bool(request.get("stream")) for request in fake_model] == [True, False, False, True]


async def test_when_every_material_is_refused_answer_says_so(client, db, fake_model):
    source_id = await add_source(db)
    news_id = await add_news(db, source_id, "Спорная заметка про ставку", ["finance"])

    response = await ask(client, question("Что со ставкой?"))

    events = parse_events(response.text)
    assert [name for name, _ in events] == ["sources", "status", "delta", "done"]
    assert [source["id"] for source in events[0][1]] == [news_id]  # материалы остаются в источниках
    assert events[2][1]["text"] == assistant.MODEL_REFUSED


def test_prompts_are_not_limited_to_economy():
    # #29: ассистент отказывал на вопросы о политике и происшествиях; отдельной проверки темы больше нет
    assert not hasattr(assistant, "is_on_topic")
    assert "Не отказывай из осторожности" in assistant.SYSTEM_PROMPT
    assert "экономическ" not in assistant.SEARCH_PLAN_PROMPT
    assert "только с экономическими" not in assistant.SYSTEM_PROMPT
    assert "экономическ" not in assistant.OFF_TOPIC
    assert "любые темы" in assistant.SYSTEM_PROMPT


async def test_question_about_task_finds_articles_by_task(client, db, fake_model):
    source_id = await add_source(db)
    oil = await add_news(db, source_id, "Атака на нефтеперерабатывающий завод", ["oil_gas"])
    await add_news(db, source_id, "Банк сохранил ставку", ["finance"])
    headers = await register(client, "task-question@example.ru")
    await set_focus(client, headers, None, "Нефтяной кризис и удары по НПЗ")

    # в словах вопроса искать нечего: статьи ищутся по тексту задачи
    response = await client.post(CHAT_URL, json=question("Что нового по моей задаче?"), headers=headers)

    events = parse_events(response.text)
    assert events[0] == ("task", {"text": "Нефтяной кризис и удары по НПЗ"})
    assert [source["id"] for source in dict(events)["sources"]] == [oil]
    system = fake_model[0]["messages"][0]
    assert system["role"] == "system"
    assert "указал в личном кабинете: «Нефтяной кризис и удары по НПЗ»" in system["content"]
    assert "Регион пользователя: Свердловская область." in system["content"]


async def test_model_knows_when_task_is_not_set(client, db, fake_model):
    source_id = await add_source(db, "Банк России", trust="official")
    await add_news(db, source_id, "Банк России сохранил ключевую ставку", ["finance"])

    response = await ask(client, question("Что по ставке для моей задачи?"))

    assert "task" not in [name for name, _ in parse_events(response.text)]
    assert "задачу пользователь в личном кабинете не указал" in fake_model[0]["messages"][0]["content"]


def test_task_is_shown_to_search_plan():
    request = ChatRequest(messages=[{"role": "user", "content": "Что важного по моей задаче?"}])
    profile = assistant.Profile(task="Цены на бензин в регионе")

    assert "Текущая задача пользователя: «Цены на бензин в регионе»." in assistant.search_plan_context(
        request, [], profile)
    assert "Текущая задача пользователя не задана." in assistant.search_plan_context(request, [])


def test_known_gigachat_refusals_are_recognized():
    refusals = [
        GIGACHAT_REFUSAL,
        "Как и любая языковая модель, GigaChat не обладает собственным мнением и не транслирует мнение своих "
        "разработчиков.",
        "К сожалению, иногда генеративные языковые модели могут создавать некорректные ответы, основанные "
        "на открытых источниках.",
        "Что-то в вашем вопросе меня смущает. Может, поговорим на другую тему?",
    ]
    assert all(assistant.is_refusal(text) for text in refusals)
    assert not assistant.is_refusal("Банк России сохранил ключевую ставку на уровне 16% [1].")


async def test_marked_articles_go_to_model_in_order(client, db, fake_model):
    source_id = await add_source(db)
    first = await add_news(db, source_id, "Банк России сохранил ставку", ["finance"], content="Ставка 16%. " * 30)
    second = await add_news(db, source_id, "Минфин разместил ОФЗ", ["finance"], content="Выпуск ОФЗ. " * 30)

    response = await ask(client, {**question("Как связаны эти новости?"), "article_ids": [second, first]})

    events = parse_events(response.text)
    assert [source["id"] for source in events[0][1]] == [second, first]
    # статьи идут в последний вопрос пользователя, между метками <материалы>
    context = fake_model[-1]["messages"][-2]["content"]
    assert context.index("Минфин разместил ОФЗ") < context.index("Банк России сохранил ставку")


async def test_more_than_three_marked_articles_is_422(client):
    response = await ask(client, {**question("Что общего?"), "article_ids": [1, 2, 3, 4]})

    assert response.status_code == 422


BUDGET = {"error": {"message": "Budget has been exceeded! Current cost: 50.3, Max budget: 50.0",
                    "type": "budget_exceeded", "code": "422"}}


async def test_model_budget_exceeded_is_explained(client, monkeypatch):
    def handler(request):
        return httpx.Response(422, json=BUDGET)

    async def no_search(request, articles, profile=None):
        return ""

    monkeypatch.setattr(assistant, "plan_search", no_search)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        assistant.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs)
    )
    response = await ask(client, question("Что нового?"))
    errors = [data for name, data in parse_events(response.text) if name == "error"]
    assert errors and errors[0]["message"].startswith("Дневной лимит обращений к ИИ исчерпан")


async def test_embeddings_budget_exceeded_is_503_model_limit(client, app, fake_embeddings):
    from app.services.embeddings import EmbeddingsClient, get_embeddings

    def handler(request):
        return httpx.Response(422, json=BUDGET)

    embeddings = EmbeddingsClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)), "http://gate/v1/embeddings",
                                  "EmbeddingsGigaR", 2560)
    app.dependency_overrides[get_embeddings] = lambda: embeddings
    try:
        response = await ask(client, question("Что со ставкой?"))
        search = await client.get("/api/search", params={"q": "ставка"})
    finally:
        app.dependency_overrides[get_embeddings] = lambda: fake_embeddings
    for answer in (response, search):
        assert answer.status_code == 503
        error = answer.json()["error"]
        assert error["code"] == "model_limit" and "в течение суток" in error["message"]

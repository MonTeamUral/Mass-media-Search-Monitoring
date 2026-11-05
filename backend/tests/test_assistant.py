"""Чат ассистента: проверки запроса, ответ без модели и поток ответа с поддельной моделью."""

import json
import re

import httpx
import pytest

from app.services import assistant
from tests.helpers import add_news, add_source

CHAT_URL = "/api/assistant/chat"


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


@pytest.fixture
def fake_model(monkeypatch):
    """Модель с API в формате OpenAI, которая отвечает двумя кусками текста. В запросы к ней можно заглянуть."""
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        chunks = [{"choices": [{"delta": {"content": text}}]} for text in ("Ставку сохранили ", "[1].")]
        body = "".join(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        assistant.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs)
    )

    # проверка темы и решение о поиске – отдельные короткие запросы, здесь они не нужны
    async def on_topic(request, articles):
        return True

    async def no_search(request, articles):
        return ""

    monkeypatch.setattr(assistant, "is_on_topic", on_topic)
    monkeypatch.setattr(assistant, "plan_search", no_search)
    return requests


async def test_last_message_must_be_question(client):
    response = await client.post(CHAT_URL, json={"messages": [{"role": "assistant", "content": "Здравствуйте!"}]})

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["field"] == "messages"
    assert error["message"] == "Последнее сообщение должно быть вопросом."


async def test_unknown_article_is_404(client):
    response = await client.post(CHAT_URL, json={**question("О чем статья?"), "article_id": 999999})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_embedder_down_is_503(client, fake_embeddings):
    fake_embeddings.fail = True

    response = await client.post(CHAT_URL, json=question("Что со ставкой?"))

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "embedder_unavailable"


async def test_without_articles_and_web_search_answers_without_model(client):
    # статей в базе нет, поиск в интернете не настроен (WEB_SEARCH_URL пустой): модель не вызывается
    response = await client.post(CHAT_URL, json=question("Напиши стихотворение"))

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert parse_events(response.text) == [
        ("sources", []),
        ("delta", {"text": assistant.OFF_TOPIC}),
        ("done", {}),
    ]


async def test_answer_streams_with_article_sources(client, db, fake_model):
    source_id = await add_source(db, "Банк России", trust="official")
    news_id = await add_news(db, source_id, "Банк России сохранил ключевую ставку", ["finance"])

    response = await client.post(CHAT_URL, json=question("Что решили со ставкой?"))

    events = parse_events(response.text)
    assert [name for name, _ in events] == ["sources", "delta", "delta", "done"]
    sources = events[0][1]
    assert sources[0]["kind"] == "article" and sources[0]["id"] == news_id
    assert "".join(data["text"] for name, data in events if name == "delta") == "Ставку сохранили [1]."
    # статьи идут модели в последнем сообщении пользователя, между метками
    last_user = fake_model[0]["messages"][-2]
    assert last_user["role"] == "user"
    assert "<материалы>" in last_user["content"]
    assert "Банк России сохранил ключевую ставку (Банк России, официальный источник" in last_user["content"]

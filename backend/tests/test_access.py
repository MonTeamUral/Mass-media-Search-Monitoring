"""Перед открытием кабинета в интернет: регистрация по коду приглашения, ИИ только после входа, лимит вопросов."""

from app.config import settings
from app.routers import assistant
from tests.helpers import PASSWORD, create_token, register

CHAT = {"messages": [{"role": "user", "content": "Напиши стихотворение"}]}


async def test_registration_is_open_without_code(client):
    assert (await client.get("/api/auth/registration")).json() == {"invite_required": False}
    response = await client.post("/api/auth/register", json={"email": "free@example.ru", "password": PASSWORD})
    assert response.status_code == 201


async def test_registration_needs_invite_code(client, monkeypatch):
    monkeypatch.setattr(settings, "registration_code", " Урал-2026 ")
    assert (await client.get("/api/auth/registration")).json() == {"invite_required": True}

    body = {"email": "guest@example.ru", "password": PASSWORD}
    response = await client.post("/api/auth/register", json=body)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "invite_required"
    assert response.json()["error"]["field"] == "invite_code"
    wrong = await client.post("/api/auth/register", json={**body, "invite_code": "урал-2026"})
    assert wrong.status_code == 403

    response = await client.post("/api/auth/register", json={**body, "invite_code": "  Урал-2026"})
    assert response.status_code == 201
    # вход по-прежнему без кода
    assert (await client.post("/api/auth/login", json=body)).status_code == 200


async def test_assistant_and_digest_need_login(client):
    response = await client.post("/api/assistant/chat", json=CHAT)
    assert response.status_code == 401
    assert (await client.get("/api/news/digest")).status_code == 401

    headers = await register(client)
    assert (await client.post("/api/assistant/chat", json=CHAT, headers=headers)).status_code == 200
    # ключ доступа (Telegram-бот) тоже подходит
    key = {"Authorization": f"Bearer {(await create_token(client, headers))['token']}"}
    assert (await client.post("/api/assistant/chat", json=CHAT, headers=key)).status_code == 200


async def test_questions_per_hour_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "assistant_per_hour", 2)
    assistant._questions.clear()
    headers = await register(client)
    for _ in range(2):
        assert (await client.post("/api/assistant/chat", json=CHAT, headers=headers)).status_code == 200
    response = await client.post("/api/assistant/chat", json=CHAT, headers=headers)
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "too_many_requests"
    assert "Не больше 2 вопросов в час" in response.json()["error"]["message"]
    assert int(response.headers["Retry-After"]) > 3500
    # у другого пользователя свой счет
    other = await register(client, "other@example.ru")
    assert (await client.post("/api/assistant/chat", json=CHAT, headers=other)).status_code == 200


def test_limit_window_moves():
    assistant._questions.clear()
    old = settings.assistant_per_hour
    settings.assistant_per_hour = 1
    try:
        assistant.check_limit(7, now=0.0)
        try:
            assistant.check_limit(7, now=100.0)
            raise AssertionError("второй вопрос в тот же час должен упереться в лимит")
        except Exception as exc:
            assert exc.__class__.__name__ == "TooManyRequestsError"
        # через час старый вопрос уходит из счета
        assistant.check_limit(7, now=3600.0)
    finally:
        settings.assistant_per_hour = old
        assistant._questions.clear()

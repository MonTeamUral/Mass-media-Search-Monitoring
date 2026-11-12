"""Журнал действий пользователей и аналитика для администратора."""

import asyncio

from sqlalchemy import text

from app.config import settings
from app.routers import admin
from app.services import events
from tests.helpers import PASSWORD, add_news, add_source, create_token, register


async def flush() -> None:
    """Дождаться, пока журнал запишет события: он пишет в фоне."""
    while events._tasks:
        await asyncio.gather(*list(events._tasks))


async def logged(db, where: str = "TRUE", params: dict | None = None) -> list[dict]:
    await flush()
    result = await db.execute(text(f"SELECT * FROM user_events WHERE {where} ORDER BY id"), params or {})
    return [dict(row._mapping) for row in result]


async def test_requests_are_logged_with_user_client_and_filters(client, db):
    headers = await register(client, "reader@example.ru")
    web = {**headers, "X-Client": "web", "X-Visitor": "browser-1"}
    await client.get("/api/news", params={"q": "бензин", "region": ["66", "74"], "utc_offset": 300}, headers=web)
    await client.get("/api/news/999999", headers=web)
    # справочники в журнал не пишутся
    await client.get("/api/regions", headers=web)

    rows = await logged(db, "kind = 'request' AND name LIKE '%/api/news%'")
    news, missing = rows
    user_id = await db.scalar(text("SELECT id FROM users WHERE email = 'reader@example.ru'"))
    assert (news["name"], news["client"], news["visitor"], news["user_id"], news["status"]) == (
        "GET /api/news", "web", "browser-1", user_id, 200)
    assert news["details"] == {"q": "бензин", "region": ["66", "74"]}
    # адрес – по шаблону маршрута, номер статьи – в подробностях
    assert (missing["name"], missing["status"], missing["details"]) == ("GET /api/news/{id}", 404, {"id": "999999"})
    assert not await logged(db, "name LIKE '%/api/regions'")


async def test_bot_key_and_anonymous_clients(client, db):
    headers = await register(client)
    key = {"Authorization": f"Bearer {(await create_token(client, headers))['token']}"}
    await client.get("/api/news", headers={**key, "X-Client": "bot"})
    await client.get("/api/news", headers=key)
    await client.get("/api/news")
    clients = [(row["client"], row["user_id"] is not None) for row in await logged(db, "name = 'GET /api/news'")]
    assert clients == [("bot", True), ("api", True), ("api", False)]


async def test_login_register_and_question_details(client, db, monkeypatch):
    await client.post("/api/auth/login", json={"email": "nobody@example.ru", "password": PASSWORD})
    headers = await register(client, "asker@example.ru")
    await client.post("/api/assistant/chat", headers=headers,
                      json={"messages": [{"role": "user", "content": "Напиши стихотворение"}]})

    failed = (await logged(db, "name = 'POST /api/auth/login'"))[0]
    assert (failed["status"], failed["details"]) == (401, {"email": "nobody@example.ru"})
    registered = (await logged(db, "name = 'POST /api/auth/register'"))[0]
    assert registered["user_id"] is not None and registered["status"] == 201
    question = (await logged(db, "name = 'POST /api/assistant/chat'"))[0]
    assert question["details"]["question"] == "Напиши стихотворение"


async def test_cabinet_pages_and_actions(client, db, monkeypatch):
    response = await client.post("/api/events", json={"kind": "page", "name": "/events"},
                                 headers={"X-Visitor": "browser-2"})
    assert response.status_code == 204
    await client.post("/api/events", json={"kind": "action", "name": "pdf_download", "details": {"period": "week"}})
    rows = await logged(db, "kind IN ('page', 'action')")
    assert [(row["kind"], row["name"], row["client"]) for row in rows] == [
        ("page", "/events", "web"), ("action", "pdf_download", "web")]
    assert rows[0]["visitor"] == "browser-2" and rows[1]["details"] == {"period": "week"}
    # сам POST /api/events в журнал запросов не попадает
    assert not await logged(db, "name = 'POST /api/events'")

    monkeypatch.setattr(admin, "EVENTS_PER_MINUTE", 1)
    admin._recent.clear()
    await client.post("/api/events", json={"kind": "page", "name": "/"})
    assert (await client.post("/api/events", json={"kind": "page", "name": "/"})).status_code == 429
    admin._recent.clear()


async def test_admin_only_for_admin_emails(client, monkeypatch):
    headers = await register(client, "boss@example.ru")
    assert (await client.get("/api/me", headers=headers)).json()["is_admin"] is False
    response = await client.get("/api/admin/overview", headers=headers)
    assert response.status_code == 403 and response.json()["error"]["code"] == "forbidden"
    assert (await client.get("/api/admin/overview")).status_code == 401

    monkeypatch.setattr(settings, "admin_emails", "other@example.ru, BOSS@example.ru")
    assert (await client.get("/api/me", headers=headers)).json()["is_admin"] is True
    assert (await client.get("/api/admin/overview", headers=headers)).status_code == 200


async def test_admin_analytics(client, db, monkeypatch):
    monkeypatch.setattr(settings, "admin_emails", "boss@example.ru")
    boss = await register(client, "boss@example.ru")
    user = await register(client, "worker@example.ru")
    source = await add_source(db)
    await add_news(db, source, "Цены на бензин", ["energy"], days_ago=0)
    await client.post("/api/events", json={"kind": "page", "name": "/"}, headers={**user, "X-Visitor": "w"})
    await client.post("/api/events", json={"kind": "action", "name": "pdf_download"}, headers=user)
    await client.get("/api/news", params={"q": "Бензин"}, headers={**user, "X-Client": "web"})
    await client.post("/api/assistant/chat", headers=user,
                      json={"messages": [{"role": "user", "content": "Напиши стихотворение"}]})
    await client.get("/api/news/999999", headers=user)
    await flush()

    data = (await client.get("/api/admin/overview", headers=boss)).json()
    totals = data["totals"]
    assert (totals["users_total"], totals["users_new"], totals["page_views"], totals["questions"], totals["searches"],
            totals["downloads"]) == (2, 2, 1, 1, 1, 1)
    assert totals["active_users"] >= 1
    assert data["days"][-1]["page_views"] == 1 and len(data["days"]) == 30
    assert {"name": "бензин", "count": 1, "users": 1} in data["searches"]
    assert data["questions"][0]["email"] == "worker@example.ru"
    assert data["questions"][0]["question"] == "Напиши стихотворение"
    assert any(item["name"] == "404 GET /api/news/{id}" for item in data["errors"])

    users = {row["email"]: row for row in (await client.get("/api/admin/users", headers=boss)).json()}
    worker = users["worker@example.ru"]
    assert (worker["page_views"], worker["questions"], worker["searches"]) == (1, 1, 1)
    assert worker["last_seen"] is not None and "web" in worker["clients"]

    page = (await client.get("/api/admin/events", headers=boss,
                             params={"user_id": worker["id"], "errors": True})).json()
    assert page["total"] == 1 and page["items"][0]["status"] == 404
    assert page["items"][0]["email"] == "worker@example.ru"
    pages = (await client.get("/api/admin/events", headers=boss, params={"kind": "page"})).json()
    assert [item["name"] for item in pages["items"]] == ["/"]
    # просмотры самой аналитики в журнал не пишутся
    assert not await logged(db, "name LIKE 'GET /api/admin/%'")


async def test_admin_deletes_journal_records(client, db, monkeypatch):
    monkeypatch.setattr(settings, "admin_emails", "boss@example.ru")
    boss = await register(client, "boss@example.ru")
    user = await register(client, "rude@example.ru")
    await client.post("/api/assistant/chat", headers=user,
                      json={"messages": [{"role": "user", "content": "Неприличный вопрос"}]})
    await client.get("/api/news", params={"q": "неприличн"}, headers=user)
    await client.get("/api/news", params={"q": "бензин"}, headers=user)
    await flush()

    # одна запись: вопрос пропадает и из журнала, и из обзора
    question = (await client.get("/api/admin/overview", headers=boss)).json()["questions"][0]
    assert (await client.delete(f"/api/admin/events/{question['id']}", headers=boss)).status_code == 204
    assert (await client.get("/api/admin/overview", headers=boss)).json()["questions"] == []
    assert (await client.delete(f"/api/admin/events/{question['id']}", headers=boss)).status_code == 404

    # по словам в подробностях: найти и удалить все записи с ними
    found = (await client.get("/api/admin/events", headers=boss, params={"text": "НЕПРИЛИЧН"})).json()
    assert found["total"] == 1 and found["items"][0]["details"] == {"q": "неприличн"}
    deleted = await client.delete("/api/admin/events", headers=boss, params={"text": "неприличн"})
    assert deleted.json() == {"deleted": 1}
    assert not await logged(db, "details::text ILIKE '%неприличн%'")
    assert await logged(db, "details->>'q' = 'бензин'")

    # без отбора удалять нельзя, а обычному пользователю – вовсе
    assert (await client.delete("/api/admin/events", headers=boss)).status_code == 422
    assert (await client.delete("/api/admin/events", headers=user, params={"text": "бензин"})).status_code == 403

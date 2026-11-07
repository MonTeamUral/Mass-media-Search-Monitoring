"""Ключ доступа из кабинета в REST API (#31): по нему работают внешние клиенты, например Telegram-бот."""

from sqlalchemy import text

from app.config import settings
from tests.helpers import add_news, add_source, create_token, register, set_focus


async def test_key_works_like_cabinet_login(client, db):
    headers = await register(client, "bot-owner@example.ru")
    await set_focus(client, headers, None, "", region="74")
    key = {"Authorization": f"Bearer {(await create_token(client, headers, 'Telegram-бот'))['token']}"}

    me = await client.get("/api/me", headers=key)
    assert me.status_code == 200 and me.json()["email"] == "bot-owner@example.ru"
    assert (await client.get("/api/focus", headers=key)).json()["region_code"] == "74"
    # когда ключом пользовались, видно в кабинете
    assert await db.scalar(text("SELECT last_used_at IS NOT NULL FROM api_tokens")) is True


async def test_key_gives_my_region_in_open_endpoints(client, db):
    headers = await register(client)
    await set_focus(client, headers, None, "", region="74")
    key = {"Authorization": f"Bearer {(await create_token(client, headers))['token']}"}
    source = await add_source(db)
    await add_news(db, source, "Челябинский завод расширил производство", ["metal"], score=4, score_local=9,
                   regions=["74"])

    mine = (await client.get("/api/news", headers=key)).json()["items"][0]
    anonymous = (await client.get("/api/news")).json()["items"][0]
    # для Челябинской области статья важная, для региона по умолчанию – обычная
    assert (mine["my_priority_score"], anonymous["my_priority_score"]) == (9, 4)


async def test_revoked_or_unknown_key_is_401(client):
    headers = await register(client)
    created = await create_token(client, headers)
    key = {"Authorization": f"Bearer {created['token']}"}
    assert (await client.delete(f"/api/tokens/{created['id']}", headers=headers)).status_code == 204

    assert (await client.get("/api/me", headers=key)).status_code == 401
    unknown = {"Authorization": "Bearer msmm_00000000000000000000000000000000"}
    assert (await client.get("/api/me", headers=unknown)).status_code == 401
    # открытые экраны с отозванным ключом работают как без входа
    assert (await client.get("/api/news", headers=key)).status_code == 200


async def test_key_cannot_manage_keys(client):
    headers = await register(client)
    key = {"Authorization": f"Bearer {(await create_token(client, headers))['token']}"}

    assert (await client.get("/api/tokens", headers=key)).status_code == 401
    assert (await client.post("/api/tokens", json={"name": "еще"}, headers=key)).status_code == 401
    assert len((await client.get("/api/tokens", headers=headers)).json()) == 1


async def test_telegram_bot_address(client, monkeypatch):
    assert (await client.get("/api/telegram")).json() == {"username": None}
    monkeypatch.setattr(settings, "telegram_bot_username", " @msmm_economy_bot ")
    assert (await client.get("/api/telegram")).json() == {"username": "msmm_economy_bot"}

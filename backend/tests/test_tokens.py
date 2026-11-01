import hashlib
import re

from sqlalchemy import text

from tests.helpers import create_token, register


async def test_tokens_require_auth(client):
    assert (await client.get("/api/tokens")).status_code == 401
    assert (await client.post("/api/tokens", json={"name": "x"})).status_code == 401
    assert (await client.delete("/api/tokens/1")).status_code == 401


async def test_create_token_returns_key_once(client):
    headers = await register(client)

    created = await create_token(client, headers, "  Рабочий ноутбук  ")

    assert re.fullmatch(r"msmm_[0-9a-f]{32}", created["token"])
    assert created["name"] == "Рабочий ноутбук"
    assert created["last_used_at"] is None
    listed = (await client.get("/api/tokens", headers=headers)).json()
    assert listed == [{key: created[key] for key in ("id", "name", "created_at", "last_used_at")}]


async def test_only_hash_is_stored(client, db):
    headers = await register(client)
    created = await create_token(client, headers)

    stored = await db.scalar(text("SELECT token_hash FROM api_tokens"))

    assert stored == hashlib.sha256(created["token"].encode()).hexdigest()
    assert created["token"] not in stored


async def test_list_newest_first(client):
    headers = await register(client)
    first = await create_token(client, headers, "Первый")
    second = await create_token(client, headers, "Второй")

    listed = (await client.get("/api/tokens", headers=headers)).json()

    assert [item["id"] for item in listed] == [second["id"], first["id"]]


async def test_revoke_token(client, db):
    headers = await register(client)
    created = await create_token(client, headers)

    response = await client.delete(f"/api/tokens/{created['id']}", headers=headers)

    assert response.status_code == 204
    assert response.content == b""
    assert (await client.get("/api/tokens", headers=headers)).json() == []
    # строка осталась, отмечена отозванной
    assert await db.scalar(text("SELECT revoked_at IS NOT NULL FROM api_tokens"))


async def test_revoke_twice_is_not_found(client):
    headers = await register(client)
    created = await create_token(client, headers)
    await client.delete(f"/api/tokens/{created['id']}", headers=headers)

    response = await client.delete(f"/api/tokens/{created['id']}", headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_cannot_revoke_other_users_token(client):
    owner = await register(client, "owner@example.ru")
    stranger = await register(client, "stranger@example.ru")
    created = await create_token(client, owner)

    response = await client.delete(f"/api/tokens/{created['id']}", headers=stranger)

    assert response.status_code == 404
    assert len((await client.get("/api/tokens", headers=owner)).json()) == 1


async def test_users_see_only_own_tokens(client):
    owner = await register(client, "owner@example.ru")
    stranger = await register(client, "stranger@example.ru")
    await create_token(client, owner)

    assert (await client.get("/api/tokens", headers=stranger)).json() == []


async def test_blank_name_is_rejected(client):
    headers = await register(client)

    response = await client.post("/api/tokens", json={"name": "   "}, headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["field"] == "name"


async def test_non_numeric_id_is_rejected(client):
    headers = await register(client)

    response = await client.delete("/api/tokens/abc", headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"

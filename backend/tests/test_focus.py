from sqlalchemy import text

from tests.helpers import register, set_focus


async def test_focus_empty_by_default(client):
    headers = await register(client)

    response = await client.get("/api/focus", headers=headers)

    assert response.status_code == 200
    assert response.json() == {"industry_code": None, "task_text": "", "region_code": None, "updated_at": None}


async def test_focus_requires_token(client):
    assert (await client.get("/api/focus")).status_code == 401
    assert (await client.put("/api/focus", json={"industry_code": None, "task_text": ""})).status_code == 401


async def test_save_and_read_focus(client):
    headers = await register(client)

    saved = await set_focus(client, headers, "energy", "  Риски поставок газа в Европу  ")

    assert saved["industry_code"] == "energy"
    assert saved["task_text"] == "Риски поставок газа в Европу"  # пробелы по краям обрезаны
    assert saved["updated_at"] is not None
    assert (await client.get("/api/focus", headers=headers)).json() == saved


async def test_save_focus_twice_updates_row(client, db):
    headers = await register(client)
    await set_focus(client, headers, "energy", "Газ")

    second = await set_focus(client, headers, None, "")

    assert second["industry_code"] is None
    assert second["task_text"] == ""
    assert await db.scalar(text("SELECT count(*) FROM user_config")) == 1


async def test_task_vector_is_saved(client, db, fake_embeddings):
    headers = await register(client)

    await set_focus(client, headers, "energy", "Риски поставок газа")

    assert await db.scalar(text("SELECT vector_dims(task_embedding) FROM user_config")) == 1024
    assert fake_embeddings.calls == [["Риски поставок газа"]]


async def test_empty_task_is_not_embedded(client, db, fake_embeddings):
    headers = await register(client)

    await set_focus(client, headers, "energy", "   ")

    assert await db.scalar(text("SELECT task_embedding IS NULL FROM user_config"))
    assert fake_embeddings.calls == []


async def test_focus_saved_even_if_embedder_is_down(client, db, fake_embeddings):
    headers = await register(client)
    fake_embeddings.fail = True

    saved = await set_focus(client, headers, "energy", "Риски поставок газа")

    assert saved["task_text"] == "Риски поставок газа"
    assert await db.scalar(text("SELECT task_embedding IS NULL FROM user_config"))


async def test_unknown_industry(client):
    headers = await register(client)

    response = await client.put("/api/focus", json={"industry_code": "space", "task_text": ""}, headers=headers)

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "unknown_industry"
    assert error["field"] == "industry_code"


async def test_task_too_long(client):
    headers = await register(client)

    response = await client.put(
        "/api/focus", json={"industry_code": None, "task_text": "а" * 2001}, headers=headers
    )

    assert response.status_code == 422
    assert response.json()["error"]["field"] == "task_text"

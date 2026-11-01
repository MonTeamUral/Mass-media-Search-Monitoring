from tests.helpers import add_news, add_source, register


async def test_health(client):
    response = await client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_industries_sorted_other_last(client):
    response = await client.get("/api/industries")

    assert response.status_code == 200
    industries = response.json()
    assert len(industries) == 14
    assert set(industries[0]) == {"code", "name"}
    assert industries[-1]["code"] == "other"
    names = [item["name"] for item in industries[:-1]]
    assert names == sorted(names)


async def test_unknown_path_returns_error_format(client):
    response = await client.get("/api/nothing")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_stats_requires_token(client):
    response = await client.get("/api/stats")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


async def test_stats_empty_database(client):
    headers = await register(client)

    response = await client.get("/api/stats", headers=headers)

    assert response.status_code == 200
    assert response.json() == {
        "news_total": 0,
        "news_by_status": {"new": 0, "processing": 0, "indexed": 0, "skipped": 0, "failed": 0},
        "sources_enabled": 0,
        "last_collected_at": None,
        "last_indexed_at": None,
    }


async def test_stats_counts_news_by_status(client, db):
    headers = await register(client)
    source_id = await add_source(db, "Включённый")
    await add_source(db, "Выключенный", enabled=False)
    await add_news(db, source_id, "Газ 1", ["energy"])
    await add_news(db, source_id, "Газ 2", ["energy"])
    await add_news(db, source_id, "Сырая", ["energy"], status="new")
    await add_news(db, source_id, "Ошибка", ["energy"], status="failed")

    stats = (await client.get("/api/stats", headers=headers)).json()

    assert stats["news_total"] == 4
    assert stats["news_by_status"] == {"new": 1, "processing": 0, "indexed": 2, "skipped": 0, "failed": 1}
    assert stats["sources_enabled"] == 1
    assert stats["last_collected_at"] is not None
    assert stats["last_indexed_at"] is not None

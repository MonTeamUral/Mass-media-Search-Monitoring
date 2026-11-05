"""Новости и источники для экранов кабинета: лента, карточка статьи, сохраненная страница и поиск."""

from app.services import raw_pages
from tests.helpers import add_news, add_source


async def test_news_list_newest_first_without_token(client, db):
    source_id = await add_source(db, "РБК-тест")
    old = await add_news(db, source_id, "Старая новость про газ", ["energy"], days_ago=3)
    new = await add_news(db, source_id, "Свежая новость про нефть", ["oil_gas"], days_ago=1, priority="high")

    response = await client.get("/api/news")

    assert response.status_code == 200
    items = response.json()
    assert [item["id"] for item in items] == [new, old]
    assert items[0]["source"] == "РБК-тест"
    assert items[0]["source_trust"] == "media"
    assert items[0]["priority"] == "high"
    assert items[0]["priority_reasons"] == ["Причина: Свежая новость про нефть"]
    assert items[0]["excerpt"].startswith("Свежая новость про нефть")


async def test_news_list_limit(client, db):
    source_id = await add_source(db)
    await add_news(db, source_id, "Первая", ["energy"], days_ago=2)
    await add_news(db, source_id, "Вторая", ["energy"], days_ago=1)

    assert len((await client.get("/api/news", params={"limit": 1})).json()) == 1
    wrong = await client.get("/api/news", params={"limit": 0})
    assert wrong.status_code == 422
    assert wrong.json()["error"]["code"] == "validation_error"


async def test_news_detail_with_similar_and_original_flag(client, db):
    source_id = await add_source(db)
    gas = await add_news(db, source_id, "Газ: поставки снизились", ["energy"], raw_key="raw/1.html")
    # та же новость с другого адреса
    copy = await add_news(db, source_id, "Газ: поставки снизились", ["energy"], url="https://example.com/copy")
    gas_prices = await add_news(db, source_id, "Газ: цены выросли", ["energy"])
    await add_news(db, source_id, "Сталь подешевела", ["metals"])

    response = await client.get(f"/api/news/{gas}")

    assert response.status_code == 200
    item = response.json()
    assert item["content"].startswith("Газ: поставки снизились")
    assert item["has_original"] is True
    similar_ids = [similar["id"] for similar in item["similar"]]
    assert gas not in similar_ids and copy not in similar_ids
    assert similar_ids[0] == gas_prices
    assert 0.5 < item["similar"][0]["similarity"] <= 1


async def test_unknown_news_is_404(client):
    response = await client.get("/api/news/999999")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_original_without_saved_page_is_404(client, db):
    news_id = await add_news(db, await add_source(db), "Без страницы", ["energy"])

    response = await client.get(f"/api/news/{news_id}/original")

    assert response.status_code == 404
    assert "не сохранил" in response.json()["error"]["message"]


async def test_original_without_storage_is_503(client, db, monkeypatch):
    monkeypatch.setattr(raw_pages, "configured", lambda: False)
    news_id = await add_news(db, await add_source(db), "Со страницей", ["energy"], raw_key="raw/2.html")

    response = await client.get(f"/api/news/{news_id}/original")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "storage_unavailable"


async def test_original_page_gets_base_and_sandbox(client, db, monkeypatch):
    async def fetch(raw_key: str) -> bytes:
        assert raw_key == "raw/3.html"
        return "<html><head><title>Статья</title></head><body>Текст</body></html>".encode()

    monkeypatch.setattr(raw_pages, "configured", lambda: True)
    monkeypatch.setattr(raw_pages, "fetch", fetch)
    news_id = await add_news(db, await add_source(db), "Страница", ["energy"], raw_key="raw/3.html")

    response = await client.get(f"/api/news/{news_id}/original")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.headers["content-security-policy"].startswith("sandbox")
    # относительные адреса картинок и стилей ведут на сайт статьи
    assert '<head><base href="https://example.com/news/Страница"><title>' in response.text


async def test_sources_with_counters(client, db):
    bank = await add_source(db, "Банк России", trust="official")
    await add_news(db, bank, "Решение по ставке", ["finance"], priority="high", summary_check="issues")
    await add_news(db, bank, "Курс рубля", ["finance"], priority="low", summary_check="ok")
    await add_source(db, "Пустой источник")

    response = await client.get("/api/sources")

    assert response.status_code == 200
    sources = {item["name"]: item for item in response.json()}
    assert sources["Банк России"]["trust"] == "official"
    assert sources["Банк России"]["news_total"] == 2
    assert sources["Банк России"]["news_24h"] == 2
    assert sources["Банк России"]["summary_issues"] == 1
    assert sources["Банк России"]["high_priority"] == 1
    assert sources["Пустой источник"]["news_total"] == 0


async def test_search_by_meaning_skips_unprocessed(client, db):
    source_id = await add_source(db)
    gas = await add_news(db, source_id, "Газ: поставки снизились", ["energy"])
    steel = await add_news(db, source_id, "Сталь подешевела", ["metals"])
    raw = await add_news(db, source_id, "Газ: еще не обработана", ["energy"], status="new")

    response = await client.get("/api/search", params={"q": "поставки газа", "limit": 5})

    assert response.status_code == 200
    ids = [item["id"] for item in response.json()]
    assert ids[0] == gas
    assert steel in ids and raw not in ids


async def test_search_with_embedder_down_is_503(client, fake_embeddings):
    fake_embeddings.fail = True

    response = await client.get("/api/search", params={"q": "газ"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "embedder_unavailable"

"""Поисковые запросы жителей (#33): настроения по сферам, скрытые запросы, решения человека, слова-фильтры."""

import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text

from app.services.search_queries import MOSCOW, Period, make_period, normalize
from tests.fakes import fake_vector
from tests.helpers import add_news, add_source, register

TODAY = datetime.now(MOSCOW).date()
WEEK = {"date_from": str(TODAY - timedelta(days=6)), "date_to": str(TODAY)}


async def add_query(db, query: str, *stats: tuple, kind: str | None = None, sphere: str | None = None,
                    concern: int | None = None, summary: str | None = None, decision: str | None = None,
                    news: list[dict] | None = None, vector_of: str | None = None) -> int:
    """Запрос, как его оставляют collector и ai-worker. stats – (дней назад, число поисков, регион или None)."""
    query_id = await db.scalar(
        text("""
            INSERT INTO search_queries (text, kind, sphere_id, concern, summary, decision, context, embedding,
                                        first_seen_at, last_seen_at)
            VALUES (:text, :kind, (SELECT id FROM search_spheres WHERE name = :sphere), :concern, :summary,
                    :decision, CAST(:context AS jsonb), CAST(:embedding AS halfvec),
                    now() - interval '2 days', now())
            RETURNING id
        """),
        {"text": query, "kind": kind, "sphere": sphere, "concern": concern, "summary": summary,
         "decision": decision, "context": json.dumps(news or []),
         "embedding": str(fake_vector(vector_of)) if vector_of else None},
    )
    for days_ago, traffic, region in stats:
        await db.execute(
            text("""
                INSERT INTO search_query_stats (query_id, provider, region_code, day, traffic, started_at)
                VALUES (:id, 'google_trends', :region, :day, :traffic, now())
            """),
            {"id": query_id, "region": region, "day": TODAY - timedelta(days=days_ago), "traffic": traffic},
        )
    await db.commit()
    return query_id


async def fill(db) -> dict[str, int]:
    return {
        "mortgage": await add_query(db, "ипотека", (1, 500, "66"), (0, 300, "66"), (1, 5000, None),
                                    kind="mood", sphere="Жилье и ЖКХ", concern=1, summary="ипотека дорожает",
                                    news=[{"title": "Ипотека рухнула", "url": "https://n.test/1", "source": "n.test"},
                                          {"title": "Без адреса", "url": "", "source": ""}]),
        "buckwheat": await add_query(db, "цены на гречку", (2, 200, "66"), kind="mood", sphere="Цены", concern=0),
        "noname": await add_query(db, "куда жаловаться", (3, 50, "66"), kind="mood", concern=2),
        "match": await add_query(db, "енисей динамо", (0, 1000, "66"), kind="entertainment"),
        "portal": await add_query(db, "госуслуги вход", (0, 2000, "66"), kind="mood", sphere="Пенсии и пособия"),
        "fresh": await add_query(db, "новый запрос", (0, 100, "66")),
        # прошлая неделя
        "rent": await add_query(db, "аренда квартиры", (8, 100, "66"), kind="mood", sphere="Жилье и ЖКХ"),
        "old_prices": await add_query(db, "цены на бензин", (9, 400, "66"), (10, 100, "66"), kind="mood",
                                      sphere="Цены", concern=1),
    }


def test_period_defaults_and_previous_period():
    period = make_period(None, None)
    assert period.date_to == TODAY and period.date_from == TODAY - timedelta(days=6)
    assert Period(date(2026, 11, 2), date(2026, 11, 8)).prev == Period(date(2026, 10, 26), date(2026, 11, 1))


def test_stop_phrases_are_normalized_like_queries():
    assert normalize("  Госуслуги!  ") == "госуслуги"
    assert normalize("Личный  кабинет") == "личный кабинет"
    assert normalize("vk.com - Вход.") == "vk.com вход"
    assert normalize("Ёлка_2026") == "елка 2026"


async def test_moods_by_sphere_with_previous_period(client, db):
    await fill(db)
    response = await client.get("/api/queries/moods", params={"region": "66", **WEEK})
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["region"] == {"code": "66", "name": "Свердловская область"}
    assert data["available"] is True
    assert data["prev_to"] == str(TODAY - timedelta(days=7))
    spheres = {sphere["name"]: sphere for sphere in data["spheres"]}
    housing = spheres["Жилье и ЖКХ"]
    # вся Россия (5000) в регион не попадает
    assert (housing["queries"], housing["traffic"], housing["worried"]) == (1, 800, 1)
    assert (housing["prev_queries"], housing["prev_traffic"]) == (1, 100)
    assert housing["top"] == ["ипотека"]
    prices = spheres["Цены"]
    assert (prices["queries"], prices["traffic"], prices["prev_queries"], prices["prev_traffic"]) == (1, 200, 1, 500)
    # настроение без сферы – «Другое»
    assert spheres["Другое"]["queries"] == 1 and spheres["Другое"]["id"] is None
    # сферы без запросов тоже есть, но в конце; сначала – по числу поисков
    assert [sphere["name"] for sphere in data["spheres"][:3]] == ["Жилье и ЖКХ", "Цены", "Другое"]
    assert spheres["Образование"]["queries"] == 0
    assert data["total"] == {"queries": 3, "traffic": 1050, "prev_queries": 2, "prev_traffic": 600}
    # развлечение и слово-фильтр – скрыты, неразмеченный – ждет разбора
    assert (data["hidden"], data["pending"]) == (2, 1)
    assert data["updated_at"] is not None


async def test_moods_for_whole_country_and_regions_without_data(client, db):
    await fill(db)
    data = (await client.get("/api/queries/moods", params=WEEK)).json()
    assert data["region"] is None
    assert data["total"]["traffic"] == 5000

    # у Google нет отдельных данных по Крыму
    crimea = (await client.get("/api/queries/moods", params={"region": "91", **WEEK})).json()
    assert crimea["available"] is False and crimea["total"]["queries"] == 0

    response = await client.get("/api/queries/moods", params={"region": "00"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_region"
    response = await client.get("/api/queries/moods", params={"date_from": "2026-11-08", "date_to": "2026-11-01"})
    assert response.status_code == 422


async def test_list_moods_and_hidden_with_reasons(client, db):
    ids = await fill(db)
    moods = (await client.get("/api/queries", params={"region": "66", **WEEK})).json()
    assert [item["text"] for item in moods["items"]] == ["ипотека", "цены на гречку", "куда жаловаться"]
    mortgage = moods["items"][0]
    assert mortgage["traffic"] == 800 and mortgage["days"] == 2
    assert mortgage["sphere"]["name"] == "Жилье и ЖКХ" and mortgage["summary"] == "ипотека дорожает"
    # новость без адреса не показывается
    assert mortgage["news"] == [{"title": "Ипотека рухнула", "url": "https://n.test/1", "source": "n.test"}]

    hidden = (await client.get("/api/queries", params={"region": "66", "view": "hidden", **WEEK})).json()
    reasons = {item["text"]: (item["hidden_reason"], item["stop_phrase"]) for item in hidden["items"]}
    assert reasons == {
        "госуслуги вход": ("stoplist", "госуслуги"),
        "енисей динамо": ("entertainment", None),
        "новый запрос": ("pending", None),
    }

    other = (await client.get("/api/queries", params={"region": "66", "sphere": 0, **WEEK})).json()
    assert [item["id"] for item in other["items"]] == [ids["noname"]]
    page = (await client.get("/api/queries", params={"region": "66", "view": "all", "limit": 2, "offset": 1, **WEEK})).json()
    assert page["total"] == 6 and len(page["items"]) == 2


async def test_decision_overrides_model_and_stoplist(client, db):
    ids = await fill(db)
    url = f"/api/queries/{ids['match']}/decision"
    assert (await client.put(url, json={"decision": "show"})).status_code == 401

    headers = await register(client)
    assert (await client.put(url, json={"decision": "show"}, headers=headers)).status_code == 204
    assert (await client.put(f"/api/queries/{ids['portal']}/decision", json={"decision": "show"},
                             headers=headers)).status_code == 204
    assert (await client.put(f"/api/queries/{ids['mortgage']}/decision", json={"decision": "hide"},
                             headers=headers)).status_code == 204
    moods = (await client.get("/api/queries", params={"region": "66", **WEEK})).json()
    texts = [item["text"] for item in moods["items"]]
    assert "енисей динамо" in texts and "госуслуги вход" in texts and "ипотека" not in texts
    hidden = (await client.get("/api/queries", params={"region": "66", "view": "hidden", **WEEK})).json()
    assert {"ипотека": "decision"}.items() <= {item["text"]: item["hidden_reason"] for item in hidden["items"]}.items()

    # null – снова решение модели
    assert (await client.put(url, json={"decision": None}, headers=headers)).status_code == 204
    moods = (await client.get("/api/queries", params={"region": "66", **WEEK})).json()
    assert "енисей динамо" not in [item["text"] for item in moods["items"]]

    response = await client.put("/api/queries/999999/decision", json={"decision": "hide"}, headers=headers)
    assert response.status_code == 404


async def test_stoplist_hides_and_returns_queries(client, db):
    await fill(db)
    phrases = (await client.get("/api/queries/stoplist")).json()
    assert {"госуслуги", "яндекс"} <= {item["phrase"] for item in phrases}
    assert (await client.post("/api/queries/stoplist", json={"phrase": "гречка"})).status_code == 401

    headers = await register(client)
    response = await client.post("/api/queries/stoplist", json={"phrase": "  Цены на ГРЕЧКУ! "}, headers=headers)
    assert response.status_code == 201, response.text
    added = response.json()
    assert added["phrase"] == "цены на гречку"
    again = await client.post("/api/queries/stoplist", json={"phrase": "цены на гречку"}, headers=headers)
    assert again.json()["id"] == added["id"]

    moods = (await client.get("/api/queries", params={"region": "66", **WEEK})).json()
    assert "цены на гречку" not in [item["text"] for item in moods["items"]]
    # фраза совпадает только с целыми словами: «гречк» не скроет «цены на гречку»
    partial = await client.post("/api/queries/stoplist", json={"phrase": "ипотек"}, headers=headers)
    assert partial.status_code == 201
    moods = (await client.get("/api/queries", params={"region": "66", **WEEK})).json()
    assert "ипотека" in [item["text"] for item in moods["items"]]

    response = await client.post("/api/queries/stoplist", json={"phrase": "!!"}, headers=headers)
    assert response.status_code == 422
    assert response.json()["error"]["field"] == "phrase"

    assert (await client.delete(f"/api/queries/stoplist/{added['id']}", headers=headers)).status_code == 204
    moods = (await client.get("/api/queries", params={"region": "66", **WEEK})).json()
    assert "цены на гречку" in [item["text"] for item in moods["items"]]


async def test_query_detail_with_series_and_related_news(client, db):
    source = await add_source(db)
    gas = await add_news(db, source, "Тарифы на газ вырастут", ["energy"], days_ago=1)
    await add_news(db, source, "Урожай зерна рекордный", ["agro"], days_ago=1)
    await add_news(db, source, "Газ подорожал зимой", ["energy"], days_ago=30)
    query_id = await add_query(db, "газ тарифы", (1, 200, "66"), (0, 100, "66"), (0, 900, None),
                               kind="mood", sphere="Жилье и ЖКХ", vector_of="газ")

    detail = (await client.get(f"/api/queries/{query_id}", params={"region": "66"})).json()
    assert detail["traffic"] == 300
    assert detail["series"] == [{"day": str(TODAY - timedelta(days=1)), "traffic": 200},
                                {"day": str(TODAY), "traffic": 100}]
    # старая статья не попадает: она за месяц до запроса
    assert [news["id"] for news in detail["related"]] == [gas]

    # в регионе запроса не было – объем по всем регионам
    elsewhere = (await client.get(f"/api/queries/{query_id}", params={"region": "74"})).json()
    assert elsewhere["traffic"] == 1200
    assert (await client.get("/api/queries/999999")).status_code == 404


async def test_spheres_come_from_base(client):
    spheres = (await client.get("/api/queries/spheres")).json()
    assert spheres[0]["name"] == "Цены" and spheres[0]["hint"]
    assert len(spheres) == 11

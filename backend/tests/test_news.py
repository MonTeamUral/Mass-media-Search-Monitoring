"""Новости и источники для экранов кабинета: лента, сводка для главной, карточка статьи, сохраненная страница
и поиск.

Дни в отборе считаются в часовом поясе пользователя; в тестах он UTC (utc_offset=0), а даты берутся от момента
публикации тестовой новости, поэтому тесты не зависят от часового пояса компьютера.
"""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import text

from app.services import digest, raw_pages
from tests.helpers import add_news, add_source, add_topic, register, set_focus

UTC = {"utc_offset": 0}


def utc_day(days_ago: float = 0) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).date().isoformat()


async def test_news_list_newest_first_without_token(client, db):
    source_id = await add_source(db, "РБК-тест")
    old = await add_news(db, source_id, "Старая новость про газ", ["energy"], days_ago=3)
    new = await add_news(db, source_id, "Свежая новость про нефть", ["oil_gas"], days_ago=1, priority="high",
                         image_url="https://img.example.com/oil.jpg")

    response = await client.get("/api/news")

    assert response.status_code == 200
    page = response.json()
    assert page["total"] == 2
    items = page["items"]
    assert [item["id"] for item in items] == [new, old]
    assert items[0]["source"] == "РБК-тест"
    assert items[0]["source_trust"] == "media"
    assert items[0]["priority"] == "high"
    assert items[0]["priority_reasons"] == ["Причина: Свежая новость про нефть"]
    assert items[0]["excerpt"].startswith("Свежая новость про нефть")
    # картинку кабинет грузит с сайта источника; у статьи без картинки null
    assert items[0]["image_url"] == "https://img.example.com/oil.jpg"
    assert items[1]["image_url"] is None


async def test_site_stub_image_is_not_returned(client, db):
    source_id = await add_source(db, "URA-тест")
    stub = "https://img.example.com/stub.webp"
    for n in range(6):
        await add_news(db, source_id, f"Новость без фото {n}", ["other"], days_ago=1, image_url=stub)
    photo = "https://img.example.com/photo.webp"
    first = await add_news(db, source_id, "Фото 1", ["other"], days_ago=1, image_url=photo)
    await add_news(db, source_id, "Фото 2", ["other"], days_ago=1, image_url=photo)

    items = (await client.get("/api/news", params={"limit": 20})).json()["items"]
    detail = (await client.get(f"/api/news/{first}")).json()

    # одна картинка у шести статей – заглушка сайта; одно фото у двух статей – обычное дело
    images = {item["title"]: item["image_url"] for item in items}
    assert all(images[f"Новость без фото {n}"] is None for n in range(6))
    assert images["Фото 1"] == images["Фото 2"] == photo
    assert detail["image_url"] == photo


async def test_news_list_pages(client, db):
    source_id = await add_source(db)
    first = await add_news(db, source_id, "Первая", ["energy"], days_ago=3)
    second = await add_news(db, source_id, "Вторая", ["energy"], days_ago=2)
    third = await add_news(db, source_id, "Третья", ["energy"], days_ago=1)

    page_one = (await client.get("/api/news", params={"limit": 2})).json()
    page_two = (await client.get("/api/news", params={"limit": 2, "offset": 2})).json()

    assert [item["id"] for item in page_one["items"]] == [third, second]
    assert [item["id"] for item in page_two["items"]] == [first]
    assert page_one["total"] == page_two["total"] == 3
    wrong = await client.get("/api/news", params={"limit": 0})
    assert wrong.status_code == 422
    assert wrong.json()["error"]["code"] == "validation_error"


async def test_news_list_filters(client, db):
    rbc = await add_source(db, "РБК-тест")
    bank = await add_source(db, "Банк России", trust="official")
    gas = await add_news(db, rbc, "Газ подешевел", ["energy"], days_ago=1)
    rate = await add_news(db, bank, "Ставку сохранили", ["finance"], days_ago=1, priority="high")
    old = await add_news(db, rbc, "Старая новость про газ", ["energy"], days_ago=10)

    async def ids(**params) -> list[int]:
        response = await client.get("/api/news", params={**UTC, **params})
        assert response.status_code == 200, response.text
        return [item["id"] for item in response.json()["items"]]

    assert set(await ids()) == {gas, rate, old}  # без отбора лимита по датам нет
    assert set(await ids(date_from=utc_day(1), date_to=utc_day(1))) == {gas, rate}
    assert await ids(date_from=utc_day(10), date_to=utc_day(10)) == [old]
    assert await ids(source_id=bank) == [rate]
    assert await ids(priority="high") == [rate]
    assert set(await ids(q="ГАЗ")) == {gas, old}  # слова ищутся без учета регистра
    # тема из дерева тем находит статью по названию отрасли, как раньше в кабинете
    assert set(await ids(topics=["Энергетика"])) == {gas, old}
    assert set(await ids(topics=["Энергетика", "Финансы"])) == {gas, rate, old}


async def test_news_list_wrong_period_is_422(client):
    response = await client.get("/api/news", params={"date_from": "2026-11-05", "date_to": "2026-11-01"})

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["field"] == "date_from"
    assert error["message"].startswith("Начало периода позже конца")


async def test_overview_has_news_by_task(client, db):
    source_id = await add_source(db)
    oil = await add_news(db, source_id, "Пожар на нефтебазе", ["oil_gas"], days_ago=0)
    await add_news(db, source_id, "Банк сохранил ставку", ["finance"], days_ago=0)
    headers = await register(client, "overview-task@example.ru")
    await set_focus(client, headers, None, "Нефть и топливо")
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}

    overview = (await client.get("/api/news/overview", params=params, headers=headers)).json()

    assert overview["task"] == "Нефть и топливо"
    # статья о ставке далека от задачи и в блок не попадает
    assert [item["id"] for item in overview["task_events"]] == [oil]
    anonymous = (await client.get("/api/news/overview", params=params)).json()
    assert anonymous["task"] is None and anonymous["task_events"] == []


async def test_task_block_skips_local_news_of_other_regions(client, db):
    federal = await add_source(db, "Федеральное агентство")
    lnr = await add_source(db, "Лента новостей ЛНР", region="81")
    mine = await add_source(db, "Екатеринбургские новости", region="66")
    country = await add_news(db, federal, "Нефть подорожала", ["oil_gas"], days_ago=0)
    other_by_federal = await add_news(db, federal, "Нефть в Ленинградской области", ["oil_gas"], days_ago=0,
                                      regions=["47"])
    await add_news(db, lnr, "Нефтебаза в Луганске", ["oil_gas"], days_ago=0, regions=["81"])
    await add_news(db, lnr, "Нефть: новости Луганска", ["oil_gas"], days_ago=0)
    about_me = await add_news(db, lnr, "Нефть для Екатеринбурга", ["oil_gas"], days_ago=0, regions=["66"])
    my_local = await add_news(db, mine, "Нефтебаза в Екатеринбурге", ["oil_gas"], days_ago=0)
    await add_news(db, federal, "Нефть в Норвегии", ["oil_gas"], days_ago=0, abroad="only")
    headers = await register(client, "task-scope@example.ru")
    await set_focus(client, headers, None, "Нефть и топливо", region="66")
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}
    expected = {country, other_by_federal, about_me, my_local}

    overview = (await client.get("/api/news/overview", params=params, headers=headers)).json()
    # местные новости ЛНР и новость только о загранице в блок не попадают; федеральная новость о другом регионе –
    # попадает, новость о моем регионе из любого источника – тоже
    assert {item["id"] for item in overview["task_events"]} == expected
    # «Все по задаче» в ленте – те же статьи
    page = (await client.get("/api/news", params={**params, "task": "true"}, headers=headers)).json()
    assert page["total"] == 4 and {item["id"] for item in page["items"]} == expected
    # без входа задачи нет – и статей по ней нет
    assert (await client.get("/api/news", params={**params, "task": "true"})).json()["total"] == 0


async def test_trends_by_share_when_weeks_comparable(client, db):
    source_id = await add_source(db)
    now = [await add_news(db, source_id, f"Новость недели {n}", ["finance"], days_ago=1) for n in range(6)]
    before = [await add_news(db, source_id, f"Новость прошлой недели {n}", ["finance"], days_ago=9) for n in range(4)]
    rate = await add_topic(db, "ключевая ставка", *now[:4], *before[:2])
    await add_topic(db, "цены на газ", *now[4:], *before[2:])
    mortgage = await add_topic(db, "ипотека", *now[4:])

    overview = (await client.get("/api/news/overview", params={**UTC, "date_from": utc_day(), "date_to": utc_day()})).json()

    # неделей ранее 4 статьи против 6 – недели сравнимы. Доля ставки выросла с 1/2 до 2/3 (+33%), доля газа упала
    # с 1/2 до 1/3, хотя статей столько же; ипотеки неделей ранее не было
    assert overview["trends_comparable"] is True
    assert overview["trends"] == [
        {"id": rate, "name": "ключевая ставка", "now": 4, "before": 2, "change": 33},
        {"id": mortgage, "name": "ипотека", "now": 2, "before": 0, "change": None},
    ]


async def test_overview_for_home(client, db):
    source_id = await add_source(db)
    high = await add_news(db, source_id, "Решение по ставке", ["finance"], days_ago=0, priority="high")
    medium = await add_news(db, source_id, "Курс рубля", ["finance"], days_ago=0, priority="medium")
    low = await add_news(db, source_id, "Мелкая новость", ["finance"], days_ago=0, priority="low")
    old = await add_news(db, source_id, "Старое решение", ["finance"], days_ago=2, priority="high")
    gas = await add_news(db, source_id, "Газ подешевел", ["energy"], days_ago=9)
    rate = await add_topic(db, "ключевая ставка", high, medium, low, old)
    await add_topic(db, "цены на газ", gas)

    response = await client.get("/api/news/overview", params={**UTC, "date_from": utc_day(), "date_to": utc_day()})

    assert response.status_code == 200, response.text
    overview = response.json()
    assert overview["total"] == 3 and overview["high"] == 1 and overview["important"] == 1
    assert [item["id"] for item in overview["key_events"]] == [high, medium, low]
    # неделей ранее одна статья против четырех – недели не сравнить: вместо роста самые частые темы недели.
    # Газ – одна статья, и та старше недели
    assert overview["trends_comparable"] is False
    assert overview["trends"] == [{"id": rate, "name": "ключевая ставка", "now": 4, "before": 0, "change": None}]
    assert overview["region"] == {"code": "66", "name": "Свердловская область"}
    assert overview["days"][0] == {"date": utc_day(2), "total": 1, "high": 1}
    assert [day["date"] for day in overview["days"]] == [utc_day(2), utc_day(9)]


async def test_overview_for_several_days_starts_with_best_of_each_day(client, db):
    source_id = await add_source(db)
    await add_news(db, source_id, "Сегодня, еще решение", ["finance"], days_ago=0, priority="high")
    # баллы у всех равные, поэтому за день первой идет самая свежая
    today_first = await add_news(db, source_id, "Сегодня, решение властей", ["finance"], days_ago=0, priority="high")
    yesterday_first = await add_news(db, source_id, "Вчера, решение", ["finance"], days_ago=1, priority="high")

    params = {**UTC, "date_from": utc_day(6), "date_to": utc_day(), "key_events": 2}
    overview = (await client.get("/api/news/overview", params=params)).json()

    # не две сегодняшние новости, а главное из каждого дня
    assert [item["id"] for item in overview["key_events"]] == [today_first, yesterday_first]


async def test_overview_follows_topics_and_key_events_limit(client, db):
    source_id = await add_source(db)
    for n in range(3):
        await add_news(db, source_id, f"Газ {n}", ["energy"], days_ago=0, priority="medium")
    await add_news(db, source_id, "Ставка", ["finance"], days_ago=0, priority="high")

    params = {**UTC, "date_from": utc_day(), "date_to": utc_day(), "topics": ["Энергетика"], "key_events": 2}
    overview = (await client.get("/api/news/overview", params=params)).json()

    assert overview["total"] == 3 and overview["high"] == 0
    assert len(overview["key_events"]) == 2


async def test_news_detail_with_similar_and_original_flag(client, db):
    source_id = await add_source(db)
    gas = await add_news(db, source_id, "Газ: поставки снизились", ["energy"], raw_key="raw/1.html",
                         content_html="<p>Поставки <b>снизились</b></p>")
    # та же новость с другого адреса
    copy = await add_news(db, source_id, "Газ: поставки снизились", ["energy"], url="https://example.com/copy")
    gas_prices = await add_news(db, source_id, "Газ: цены выросли", ["energy"])
    await add_news(db, source_id, "Сталь подешевела", ["metals"])

    response = await client.get(f"/api/news/{gas}")

    assert response.status_code == 200
    item = response.json()
    assert item["content"].startswith("Газ: поставки снизились")
    assert item["has_original"] is True
    assert item["content_html"] == "<p>Поставки <b>снизились</b></p>"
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


async def test_original_feed_item_becomes_readable_page(client, db, monkeypatch):
    item = (
        "<item><title><![CDATA[Самолеты получили сообщения об угрозе]]></title>"
        "<link>https://www.rbc.ru/politics/1</link><pubDate>Fri, 06 Nov 2026 14:25:47 +0300</pubDate>"
        "<description><![CDATA[Анонс]]></description>"
        '<enclosure url="https://s0.rbk.ru/pic/1.jpeg" type="image/jpeg" length="0" />'
        "<rbc_news:full-text><![CDATA[Первый абзац &laquo;с кавычками&raquo;.\n\nВторой абзац: 2 < 3.]]></rbc_news:full-text>"
        "</item>"
    ).encode()

    async def fetch(raw_key: str) -> bytes:
        return item

    monkeypatch.setattr(raw_pages, "configured", lambda: True)
    monkeypatch.setattr(raw_pages, "fetch", fetch)
    news_id = await add_news(db, await add_source(db), "Из ленты", ["energy"], raw_key="raw/rbc.html")

    response = await client.get(f"/api/news/{news_id}/original")

    assert response.status_code == 200
    assert response.headers["content-security-policy"].startswith("sandbox")
    page = response.text
    assert "<item>" not in page
    assert "<h1>Самолеты получили сообщения об угрозе</h1>" in page
    assert "<p>Первый абзац «с кавычками».</p>" in page
    assert "<p>Второй абзац: 2 &lt; 3.</p>" in page
    assert '<img src="https://s0.rbk.ru/pic/1.jpeg"' in page
    assert "Анонс" not in page  # полный текст длиннее анонса и берется вместо него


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


async def test_my_priority_uses_local_score_for_my_region(client, db):
    source_id = await add_source(db)
    # цены на бензин в Екатеринбурге: для всех 3, для Свердловской области 6
    fuel = await add_news(db, source_id, "Цены на бензин в Екатеринбурге", ["oil_gas"], days_ago=0,
                          score=3, score_local=6, regions=["66"])
    tyumen = await add_news(db, source_id, "Беседки в Тюмени", ["other"], days_ago=0, score=1, score_local=2,
                            regions=["72"])
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}

    items = {item["id"]: item for item in (await client.get("/api/news", params=params)).json()["items"]}
    # без входа – регион по умолчанию, Свердловская область
    assert (items[fuel]["priority_score"], items[fuel]["my_priority_score"]) == (3, 6)
    assert items[tyumen]["my_priority_score"] == 1

    headers = await register(client)
    await set_focus(client, headers, None, "", region="72")
    items = {item["id"]: item for item in (await client.get("/api/news", params=params, headers=headers)).json()["items"]}
    assert items[fuel]["my_priority_score"] == 3 and items[tyumen]["my_priority_score"] == 2

    mine = await client.get("/api/news", params={**params, "min_score": 5})
    general = await client.get("/api/news", params={**params, "min_score": 5, "score": "general"})
    assert [item["id"] for item in mine.json()["items"]] == [fuel] and general.json()["total"] == 0


async def test_for_you_follows_task_region_and_sphere(client, db):
    source_id = await add_source(db)
    # по задаче, средняя важность
    oil = await add_news(db, source_id, "Пожар на нефтебазе", ["oil_gas"], days_ago=0, score=5)
    # о моем регионе, не по задаче, важное для региона
    square = await add_news(db, source_id, "Сквер в Екатеринбурге", ["other"], days_ago=0, score=2, score_local=9,
                            regions=["66"])
    # очень важное для страны, но с задачей, регионом и сферой не связано
    rate = await add_news(db, source_id, "Банк сохранил ставку", ["finance"], days_ago=0, score=9)
    headers = await register(client, "for-you@example.ru")
    await set_focus(client, headers, None, "Нефть и топливо", region="66")
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}

    page = (await client.get("/api/news", params={**params, "sort": "mine"}, headers=headers)).json()["items"]
    items = {item["id"]: item for item in page}

    assert (items[oil]["my_priority_score"], items[oil]["my_task_match"]) == (7, 1.0)
    assert (items[square]["my_priority_score"], items[square]["my_region"]) == (6, True)
    # важность 9, а «для вас» не выше 3
    assert (items[rate]["my_priority_score"], items[rate]["priority_score"]) == (3, 9)
    assert items[rate]["my_task_match"] == 0 and not items[rate]["my_region"] and not items[rate]["my_sphere"]
    assert [item["id"] for item in page] == [oil, square, rate]
    general = (await client.get("/api/news", params={**params, "sort": "general"}, headers=headers)).json()["items"]
    assert [item["id"] for item in general] == [rate, oil, square]

    overview = (await client.get("/api/news/overview", params=params, headers=headers)).json()
    assert [item["id"] for item in overview["task_events"]] == [oil]
    # главное в регионе – по важности для региона
    assert [item["id"] for item in overview["region_events"]] == [square]
    assert (overview["high"], overview["important"]) == (1, 1)


async def test_article_listing_many_regions_is_not_about_my_region(client, db):
    source_id = await add_source(db)
    await add_news(db, source_id, "Семейная ипотека переезжает в регионы", ["finance"], days_ago=0, score=4,
                   score_local=10, regions=["77", "78", "50", "66", "74"])
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}

    item = (await client.get("/api/news", params=params)).json()["items"][0]

    # обзор пяти регионов не о Свердловской области: важность для страны, а не для региона
    assert (item["my_priority_score"], item["my_region"]) == (4, False)
    assert (await client.get("/api/news/overview", params=params)).json()["region_events"] == []


async def test_sphere_from_cabinet_counts_for_you(client, db):
    source_id = await add_source(db)
    plant = await add_news(db, source_id, "Завод расширил производство", ["metals"], days_ago=0, score=6)
    square = await add_news(db, source_id, "Открыли новый сквер", ["other"], days_ago=0, score=6)
    headers = await register(client, "sphere@example.ru")
    await set_focus(client, headers, "metals", "")
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}

    items = {item["id"]: item for item in (await client.get("/api/news", params=params, headers=headers)).json()["items"]}

    assert (items[plant]["my_priority_score"], items[plant]["my_sphere"]) == (4, True)
    assert (items[square]["my_priority_score"], items[square]["my_sphere"]) == (2, False)
    assert items[plant]["my_task_match"] is None


async def test_task_scale_is_per_user(client, db):
    source_id = await add_source(db)
    for n in range(240):
        await add_news(db, source_id, f"Сквер номер {n}", ["other"], days_ago=0.5)
    for n in range(10):
        await add_news(db, source_id, f"Нефть {n}", ["oil_gas"], days_ago=0.5)
    headers = await register(client, "scale@example.ru")

    await set_focus(client, headers, None, "Нефть и топливо")

    low, high = (await db.execute(text("SELECT task_sim_low, task_sim_high FROM user_config"))).one()
    # низ шкалы – 90-й процентиль недели (случайные статьи, близость около 0,47), но не ниже 0,55;
    # верх – статьи о нефти
    assert low == pytest.approx(0.55) and high == pytest.approx(1.0, abs=0.01)


async def test_news_item_shows_coverage_and_decision(client, db):
    source_id = await add_source(db)
    news_id = await add_news(db, source_id, "Правительство продлило ипотеку", ["finance"], days_ago=0, score=9)
    await db.execute(
        text("UPDATE news SET coverage = 12, priority_answers = CAST(:answers AS jsonb) WHERE id = :id"),
        {"id": news_id, "answers": json.dumps({"authority": "federal", "decision": "продлить льготную ипотеку"})},
    )
    await db.commit()

    item = (await client.get(f"/api/news/{news_id}")).json()

    assert (item["coverage"], item["priority_decision"], item["priority_estimated"]) == (
        12, "продлить льготную ипотеку", False)


@pytest.mark.parametrize("url, publisher", [
    ("https://magas.bezformata.com/listnews/", "bezformata.com"),
    ("https://www.e1.ru/text/", "e1.ru"),
    ("https://minfin.gov.ru/ru/press-center/", "minfin.gov.ru"),
    ("https://t.me/s/rbc_news", "t.me/rbc_news"),
])
async def test_source_publisher_joins_sites_of_one_media(db, url, publisher):
    # резонанс считается по изданиям: поддомены одной сети – одно издание
    assert await db.scalar(text("SELECT source_publisher(:url)"), {"url": url}) == publisher


async def test_filters_by_region_abroad_topic_and_source_scope(client, db):
    federal = await add_source(db, "Федеральное")
    city = await add_source(db, "Городское", region="66")
    ekb = await add_news(db, city, "Сквер в Екатеринбурге", ["other"], days_ago=0, score=2, regions=["66"])
    chel = await add_news(db, federal, "Завод в Челябинске", ["metals"], days_ago=0, score=5, regions=["74"])
    usa = await add_news(db, federal, "Настроения в США", ["macro"], days_ago=0, score=3, abroad="only")
    topic = await add_topic(db, "благоустройство", ekb)
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}

    async def ids(**extra):
        response = await client.get("/api/news", params={**params, **extra})
        assert response.status_code == 200, response.text
        return sorted(item["id"] for item in response.json()["items"])

    assert await ids(region=["66", "74"]) == sorted([ekb, chel])
    assert await ids(abroad="exclude") == sorted([ekb, chel])
    assert await ids(abroad="only") == [usa]
    assert await ids(topic=[topic]) == [ekb]
    assert await ids(source_scope="regional") == [ekb]
    assert await ids(industry=["metals"]) == [chel]

    topics = (await client.get("/api/topics", params=params)).json()
    assert topics == [{"id": topic, "name": "благоустройство", "count": 1}]


async def test_hidden_source_is_left_out_only_for_that_user(client, db):
    shown = await add_source(db, "Видимый")
    hidden = await add_source(db, "Скрытый", region="74")
    await add_news(db, shown, "Новость видимого", ["other"], days_ago=0, score=4)
    await add_news(db, hidden, "Новость скрытого", ["other"], days_ago=0, score=4)
    headers = await register(client)
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}

    assert (await client.put(f"/api/sources/{hidden}/hidden")).status_code == 401
    assert (await client.put(f"/api/sources/{hidden}/hidden", headers=headers)).status_code == 204
    assert (await client.put("/api/sources/999999/hidden", headers=headers)).status_code == 404

    assert (await client.get("/api/news", params=params, headers=headers)).json()["total"] == 1
    assert (await client.get("/api/news", params=params)).json()["total"] == 2
    sources = {item["name"]: item for item in (await client.get("/api/sources", headers=headers)).json()}
    assert sources["Скрытый"]["hidden"] and not sources["Видимый"]["hidden"]
    assert sources["Скрытый"]["region"] == {"code": "74", "name": "Челябинская область"}
    assert sources["Видимый"]["region"] is None and sources["Видимый"]["state"] == "waiting"

    assert (await client.delete(f"/api/sources/{hidden}/hidden", headers=headers)).status_code == 204
    assert (await client.get("/api/news", params=params, headers=headers)).json()["total"] == 2


async def test_regions_and_focus_region(client):
    regions = (await client.get("/api/regions")).json()
    assert len(regions) == 89
    assert {"code": "66", "name": "Свердловская область", "federal_district": "Уральский"} in regions

    headers = await register(client)
    assert (await set_focus(client, headers, None, "", region="66"))["region_code"] == "66"
    response = await client.put("/api/focus", json={"industry_code": None, "task_text": "", "region_code": "00"},
                                headers=headers)
    assert response.status_code == 422 and response.json()["error"]["code"] == "unknown_region"


async def test_map_has_only_articles_with_regions_most_important_first(client, db):
    source_id = await add_source(db)
    city = await add_news(db, source_id, "Сквер в Екатеринбурге", ["other"], days_ago=0, score=2, score_local=4,
                          regions=["66"])
    plant = await add_news(db, source_id, "Завод в Челябинске", ["metals"], days_ago=0, score=6, regions=["74", "66"])
    await add_news(db, source_id, "Решение правительства", ["macro"], days_ago=0, score=9)
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}

    response = await client.get("/api/news/map", params=params)

    assert response.status_code == 200, response.text
    data = response.json()
    assert (data["with_regions"], data["without_region"]) == (2, 1)
    # без входа – Свердловская область: у сквера балл для региона 4, у завода 6
    assert [(item["id"], item["my_priority_score"]) for item in data["items"]] == [(plant, 6), (city, 4)]
    assert data["items"][0]["regions"] == ["74", "66"]
    assert len((await client.get("/api/news/map", params={**params, "limit": 1})).json()["items"]) == 1
    # по общему приоритету: сквер (2) ниже завода (6), от 5 – только завод
    general = (await client.get("/api/news/map", params={**params, "score": "general", "min_score": 5})).json()
    assert [item["id"] for item in general["items"]] == [plant]


@pytest.fixture
def digest_model(monkeypatch):
    """Модель для сводки: отвечает заданными пунктами, запросы к ней видны. Кэш сводок пустой."""
    calls = []
    answer = {"main": [{"text": "Решение по ставке сохраняет дорогие кредиты.", "refs": [1, 99]},
                       {"text": "  ", "refs": [1]}],
              "task": [{"text": "По топливу важен пожар на нефтебазе.", "refs": [2]}],
              "region": [{"text": "Для области важен завод.", "refs": [2]}], "trends": [], "watch": []}

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer, ensure_ascii=False)}}]})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(digest.httpx, "AsyncClient",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    digest._cache.clear()
    return calls


async def test_digest_points_refer_to_existing_articles_and_are_cached(client, db, digest_model):
    source_id = await add_source(db)
    await add_news(db, source_id, "Решение по ставке", ["finance"], days_ago=0, score=9, score_local=9)
    await add_news(db, source_id, "Завод в Екатеринбурге", ["metals"], days_ago=0, score=4, score_local=7, regions=["66"])
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}
    headers = await register(client)

    data = (await client.get("/api/news/digest", params=params, headers=headers)).json()

    assert data["available"] is True
    assert [article["title"] for article in data["articles"]] == ["Решение по ставке", "Завод в Екатеринбурге"]
    # ссылка на несуществующую статью 99 и пустой пункт отброшены
    assert data["main"] == [{"text": "Решение по ставке сохраняет дорогие кредиты.", "refs": [1]}]
    assert data["region_points"] == [{"text": "Для области важен завод.", "refs": [2]}]
    assert data["region"] == {"code": "66", "name": "Свердловская область"}
    assert "[2] Завод в Екатеринбурге" in digest_model[0]["messages"][1]["content"]

    await client.get("/api/news/digest", params=params, headers=headers)
    assert len(digest_model) == 1


async def test_digest_has_section_for_task(client, db, digest_model):
    source_id = await add_source(db)
    await add_news(db, source_id, "Решение по ставке", ["finance"], days_ago=0, score=9)
    await add_news(db, source_id, "Пожар на нефтебазе", ["oil_gas"], days_ago=0, score=3)
    headers = await register(client, "digest-task@example.ru")
    await set_focus(client, headers, None, "Нефть и топливо в регионе")
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}

    data = (await client.get("/api/news/digest", params=params, headers=headers)).json()

    assert data["task"] == "Нефть и топливо в регионе"
    assert data["task_points"] == [{"text": "По топливу важен пожар на нефтебазе.", "refs": [2]}]
    content = digest_model[0]["messages"][1]["content"]
    assert "Текущая задача пользователя: «Нефть и топливо в регионе»." in content
    # статья по задаче помечена для модели
    assert "[2] Пожар на нефтебазе" in content and "; по задаче)" in content
    assert "[1] Решение по ставке" in content and content.count("; по задаче)") == 1


async def test_digest_drops_articles_model_refuses_on(client, db, monkeypatch):
    # GigaChat отвечает шаблонным отказом, если в запросе есть статья на «чувствительную» тему
    refusal = ("Генеративные языковые модели не обладают собственным мнением – их ответы являются обобщением "
               "информации, находящейся в открытом доступе.")
    answer = {"main": [{"text": "Ставку сохранили.", "refs": [1]}], "task": [], "region": [], "trends": [],
              "watch": []}
    calls = []

    def handler(request):
        payload = json.loads(request.content)
        calls.append(payload)
        refused = "Спорная" in payload["messages"][1]["content"]
        if "max_tokens" in payload:
            content = refusal if refused else "Хорошо, напишу."
        else:
            content = refusal if refused else json.dumps(answer, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(digest.httpx, "AsyncClient",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    digest._cache.clear()
    source_id = await add_source(db)
    await add_news(db, source_id, "Решение по ставке", ["finance"], days_ago=0, score=9)
    await add_news(db, source_id, "Спорная статья об ударах по НПЗ", ["oil_gas"], days_ago=0, score=8)
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}

    data = (await client.get("/api/news/digest", params=params, headers=await register(client, "refuse@example.ru"))).json()

    assert data["available"] is True
    assert [article["title"] for article in data["articles"]] == ["Решение по ставке"]
    assert data["main"] == [{"text": "Ставку сохранили.", "refs": [1]}]
    # сводка, две проверки по одной статье, сводка без спорной статьи
    assert len(calls) == 4 and sum("max_tokens" in call for call in calls) == 2


async def test_digest_without_model_has_articles_only(client, db, monkeypatch):
    def handler(request):
        return httpx.Response(503)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(digest.httpx, "AsyncClient",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    digest._cache.clear()
    source_id = await add_source(db)
    await add_news(db, source_id, "Решение по ставке", ["finance"], days_ago=0, score=9)

    data = (await client.get("/api/news/digest", params={**UTC, "date_from": utc_day(), "date_to": utc_day()},
                             headers=await register(client))).json()

    assert data["available"] is False and data["main"] == [] and len(data["articles"]) == 1


async def test_news_since_moment(client, db):
    source_id = await add_source(db)
    await add_news(db, source_id, "Новость", ["other"], days_ago=0)
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}

    assert (await client.get("/api/news", params={**params, "since": "2000-01-01T00:00:00Z"})).json()["total"] == 1
    assert (await client.get("/api/news", params={**params, "since": "2100-01-01T00:00:00Z"})).json()["total"] == 0


async def test_words_match_in_any_order(client, db):
    source_id = await add_source(db)
    news_id = await add_news(db, source_id, "В Екатеринбурге взлетели цены на бензин", ["oil_gas"], days_ago=0)
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}

    found = (await client.get("/api/news", params={**params, "q": "бензин в Екатер"})).json()
    assert [item["id"] for item in found["items"]] == [news_id]
    assert (await client.get("/api/news", params={**params, "q": "бензин Москва"})).json()["total"] == 0


async def test_important_first_sorting(client, db):
    source_id = await add_source(db)
    newer = await add_news(db, source_id, "Свежая мелочь", ["other"], days_ago=0.01, score=2)
    older = await add_news(db, source_id, "Важное решение", ["macro"], days_ago=0.2, score=9)
    params = {**UTC, "date_from": utc_day(), "date_to": utc_day()}

    by_date = (await client.get("/api/news", params=params)).json()["items"]
    by_score = (await client.get("/api/news", params={**params, "sort": "important"})).json()["items"]
    assert [item["id"] for item in by_date] == [newer, older]
    assert [item["id"] for item in by_score] == [older, newer]


async def test_digest_explains_model_budget_exceeded(client, db, monkeypatch):
    source_id = await add_source(db)
    await add_news(db, source_id, "Решение по ставке", ["finance"], days_ago=0, score=9, score_local=9)
    headers = await register(client, "limit@example.ru")

    def handler(request):
        return httpx.Response(422, json={"error": {"message": "Budget has been exceeded!", "type": "budget_exceeded"}})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(digest.httpx, "AsyncClient",
                        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs))
    digest._cache.clear()
    data = (await client.get("/api/news/digest", params={**UTC, "date_from": utc_day(), "date_to": utc_day()},
                             headers=headers)).json()
    # статьи на месте, выводов нет, и понятно почему
    assert data["available"] is False and len(data["articles"]) == 1
    assert data["note"].startswith("Дневной лимит обращений к ИИ исчерпан")
    digest._cache.clear()

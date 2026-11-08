from datetime import date, datetime

from app import texts
from app.feed import Feed
from app.store import Chat
from tests.fakes import GOOD_KEY, TZ, FakeApi, FakeStore, FixedService, news, settings

NOW = datetime(2026, 11, 7, 12, 0, tzinfo=TZ)


def service(chats):
    api, store = FakeApi(), FakeStore(chats)
    return FixedService(api, store, settings(cabinet_url="https://cab.test"), NOW), api, store


def buttons(screen) -> list[str]:
    return [button.callback_data or button.url for row in screen.markup.inline_keyboard for button in row]


async def test_connected_chat_uses_key_and_region():
    svc, api, store = service([Chat(1, api_token=GOOD_KEY, user_id=1)])
    greeting = await svc.greeting(store.chats[1])
    assert "Бот подключен к кабинету user@example.ru. Ваш регион: Челябинская область." in greeting

    await svc.queries_screen(store.chats[1])
    name, token, params = api.calls[-1]
    assert (name, token, params["region"], params["view"]) == ("queries", GOOD_KEY, "74", "mood")


async def test_anonymous_chat_uses_default_region():
    svc, api, store = service([Chat(1)])
    assert "регион по умолчанию: Свердловская область" in await svc.greeting(store.chats[1])
    await svc.queries_screen(store.chats[1])
    assert api.calls[-1][2]["region"] == "66"
    # вся Россия – без региона
    await svc.queries_screen(store.chats[1], scope="r", period="m", sphere="1")
    params = api.calls[-1][2]
    assert "region" not in params and params["sphere"] == "1" and params["date_from"] == "2026-10-09"


async def test_revoked_key_falls_back_with_notice():
    svc, api, store = service([Chat(1, api_token=GOOD_KEY, user_id=1)])
    await svc.feed_screen(store.chats[1])
    assert api.calls[-1][1] == GOOD_KEY

    # ключ отозвали в кабинете, прошлая проверка ключа устарела
    api.revoked = True
    svc._key_checked.clear()
    screen = await svc.feed_screen(store.chats[1])
    assert screen.text.startswith(texts.REVOKED)
    assert store.chats[1].api_token is None
    assert api.calls[-1][1] is None


async def test_digest_falls_back_to_yesterday_and_past_day():
    svc, api, store = service([Chat(1, api_token=GOOD_KEY, user_id=1)])
    api.digests = [{"available": False, "articles": []},
                   {"available": True, "main": [{"text": "Вывод", "refs": [1]}], "region": None,
                    "articles": [{"n": 1, "id": 1, "title": "Статья", "source": "РБК", "url": "https://r.test"}]}]
    parts = await svc.digest(store.chats[1])
    assert "Сводка за 6 ноября" in parts[0] and "Сегодня статей пока нет" in parts[0]
    assert [call[2]["date_from"] for call in api.calls if call[0] == "digest"] == ["2026-11-07", "2026-11-06"]

    await svc.digest(store.chats[1], day=date(2026, 11, 3))
    assert (api.calls[-1][2]["date_from"], api.calls[-1][2]["date_to"]) == ("2026-11-03", "2026-11-03")


async def test_feed_keeps_filters_and_pages():
    svc, api, store = service([Chat(1)])
    api.news_pages = [{"items": [news(n, f"Новость {n}") for n in range(1, 11)], "total": 25}]
    await svc.set_filter(store.chats[1], "min", "7")
    await svc.set_filter(store.chats[1], "region", "mine")
    feed = await svc.feed(store.chats[1])
    feed.page = 1
    await svc.save_feed(store.chats[1], feed)
    screen = await svc.feed_screen(store.chats[1])

    params = api.calls[-1][2]
    assert (params["min_score"], params["region"], params["offset"], params["limit"]) == (7, "66", 10, 10)
    assert "страница 2 из 3" in screen.text
    assert "a:1" in buttons(screen) and "f:pg:0" in buttons(screen) and "f:pg:2" in buttons(screen)
    assert "Фильтры (2)" in [button.text for row in screen.markup.inline_keyboard for button in row]


async def test_page_out_of_range_goes_to_first():
    svc, api, store = service([Chat(1)])
    await svc.save_feed(store.chats[1], Feed(page=5))
    api.news_pages = [{"items": [], "total": 3}, {"items": [news(1, "Одна")], "total": 3}]
    await svc.feed_screen(store.chats[1])
    assert api.calls[-1][2]["offset"] == 0
    assert (await svc.feed(store.chats[1])).page == 0


async def test_topic_and_source_filters_keep_names():
    svc, api, store = service([Chat(1)])
    await svc.set_filter(store.chats[1], "topic", "3")
    await svc.set_filter(store.chats[1], "src", "2")
    feed = await svc.feed(store.chats[1])
    assert (feed.topic, feed.topic_name, feed.source, feed.source_name) == (3, "цены на топливо", "2", "E1.RU")
    # темы считаются без отбора по самой теме
    assert "topic" not in [call for call in api.calls if call[0] == "topics"][-1][2]
    await svc.set_filter(store.chats[1], "topic", "-")
    assert (await svc.feed(store.chats[1])).topic is None


async def test_search_and_important_today():
    svc, api, store = service([Chat(1)])
    await svc.search(store.chats[1], "  бензин Екатеринбург ")
    assert api.calls[-1][2]["q"] == "бензин Екатеринбург"
    await svc.important_today(store.chats[1])
    params = api.calls[-1][2]
    assert (params["date_from"], params["min_score"], params["sort"]) == ("2026-11-07", 7, "important")
    assert "q" not in params


async def test_home_falls_back_to_yesterday():
    svc, api, store = service([Chat(1)])
    api.overviews = [
        {"total": 0, "high": 0, "region": None, "region_events": [], "country_events": []},
        {"total": 5, "high": 1, "region": {"code": "66", "name": "Свердловская область"},
         "region_events": [news(1, "В регионе")], "country_events": [news(1, "В регионе"), news(2, "По стране")]},
    ]
    screen = await svc.home(store.chats[1])
    assert "Главное за 6 ноября" in screen.text and "Сегодня статей пока нет" in screen.text
    # статья из обоих списков показывается один раз
    assert screen.text.count("В регионе\n") == 1 and screen.text.count("<b>1.</b>") == 1
    assert buttons(screen)[:2] == ["a:1", "a:2"]


async def test_article_screens_and_marks_for_question():
    svc, api, store = service([Chat(1, api_token=GOOD_KEY, user_id=1)])
    screen = await svc.article(store.chats[1], 5)
    assert "Статья 5" in screen.text and "Темы: цены на топливо" in screen.text
    assert {"ab:5", "as:5", "aq:5", "https://news.test/5", "https://cab.test/#/event/5"} <= set(buttons(screen))
    assert "Второй абзац" in (await svc.article_body(store.chats[1], 5))[0]
    assert buttons(await svc.similar(store.chats[1], 5)) == ["a:9"]

    for news_id in (5, 6, 7, 8):
        await svc.mark(store.chats[1], news_id)
    await svc.answer(store.chats[1], "Что общего?")
    # до трех статей, первая вытеснена; после вопроса отметки снимаются
    assert api.calls[-1][3] == [6, 7, 8]
    await svc.answer(store.chats[1], "А еще?")
    assert api.calls[-1][3] == []


async def test_answer_keeps_short_history():
    svc, api, store = service([Chat(1, api_token=GOOD_KEY, user_id=1)])
    parts = await svc.answer(store.chats[1], "Что с ценами?")
    assert parts[0].startswith("<b>Ответ</b> по статьям [1]")
    assert '1. <a href="https://cab.test/#/event/5">Статья</a> – E1.RU' in parts[0]
    await svc.answer(store.chats[1], "А в регионе?")
    messages = api.calls[-1][2]
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]
    svc.forget_history(1)
    await svc.answer(store.chats[1], "Новый вопрос")
    assert len(api.calls[-1][2]) == 1


async def test_sources_and_region_need_cabinet():
    svc, api, store = service([Chat(1), Chat(2, api_token=GOOD_KEY, user_id=1)])
    assert await svc.toggle_source(store.chats[1], 2) is False
    assert await svc.set_region(store.chats[1], "77") is False

    assert await svc.toggle_source(store.chats[2], 2) is True
    assert api.hidden == {2}
    screen = await svc.sources_screen(store.chats[2])
    assert "скрыт у вас" in screen.text and "s:h:2" in buttons(screen)
    assert await svc.toggle_source(store.chats[2], 2) is True and api.hidden == set()

    assert await svc.set_region(store.chats[2], "77") is True
    assert api.focus_region == "77" and store.chats[2].alerts_checked_at is None


async def test_query_detail_opens_articles():
    svc, api, store = service([Chat(1)])
    screen = await svc.query(store.chats[1], 4, "m")
    assert api.calls[-1][2] == (4, {"region": "66"})
    assert "Бензин подорожал" in screen.text and buttons(screen) == ["a:7"]


async def test_ai_needs_cabinet_connection():
    svc, api, store = service([Chat(1)])
    assert await svc.answer(store.chats[1], "Что с ценами?") == [texts.NEED_CABINET_AI]
    assert await svc.digest(store.chats[1]) == [texts.NEED_CABINET_AI]
    # в API не ходили: без входа он все равно не ответит
    assert not [call for call in api.calls if call[0] in ("chat", "digest")]

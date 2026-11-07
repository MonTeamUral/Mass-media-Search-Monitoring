from datetime import datetime

from app import texts
from app.store import Chat
from tests.fakes import GOOD_KEY, TZ, FakeApi, FakeStore, FixedService, news, settings

NOW = datetime(2026, 11, 7, 12, 0, tzinfo=TZ)


def service(chats):
    api, store = FakeApi(), FakeStore(chats)
    return FixedService(api, store, settings(cabinet_url="https://cab.test"), NOW), api, store


async def test_connected_chat_uses_key_and_region():
    svc, api, store = service([Chat(1, api_token=GOOD_KEY, user_id=1)])
    greeting = await svc.greeting(store.chats[1])
    assert "Бот подключен к кабинету user@example.ru. Ваш регион: Челябинская область." in greeting

    await svc.queries(store.chats[1])
    name, token, params = api.calls[-1]
    assert (name, token, params["region"], params["view"]) == ("queries", GOOD_KEY, "74", "mood")


async def test_anonymous_chat_uses_default_region():
    svc, api, store = service([Chat(1)])
    assert "регион по умолчанию: Свердловская область" in await svc.greeting(store.chats[1])
    await svc.queries(store.chats[1])
    assert api.calls[-1][2]["region"] == "66"


async def test_revoked_key_falls_back_with_notice():
    svc, api, store = service([Chat(1, api_token=GOOD_KEY, user_id=1)])
    await svc.important(store.chats[1])
    assert api.calls[-1][1] == GOOD_KEY

    # ключ отозвали в кабинете, прошлая проверка ключа устарела
    api.revoked = True
    svc._key_checked.clear()
    parts = await svc.important(store.chats[1])
    assert parts[0].startswith(texts.REVOKED)
    assert store.chats[1].api_token is None
    # открытый раздел запрошен уже без ключа
    assert api.calls[-1][1] is None


async def test_digest_falls_back_to_yesterday():
    svc, api, store = service([Chat(1)])
    api.digests = [{"available": False, "articles": []},
                   {"available": True, "main": [{"text": "Вывод", "refs": [1]}], "region": None,
                    "articles": [{"n": 1, "id": 1, "title": "Статья", "source": "РБК", "url": "https://r.test"}]}]
    parts = await svc.digest(store.chats[1])
    assert "Сводка за 6 ноября" in parts[0] and "Сегодня статей пока нет" in parts[0]
    assert [call[2]["date_from"] for call in api.calls] == ["2026-11-07", "2026-11-06"]


async def test_important_falls_back_to_most_important_of_rest():
    svc, api, store = service([Chat(1)])
    api.news_pages = [{"items": [], "total": 0}, {"items": [news(1, "Обычная", score=5)], "total": 1}]
    parts = await svc.important(store.chats[1])
    assert "Новостей с приоритетом от 7 сегодня пока нет" in parts[0] and "Обычная" in parts[0]
    assert "min_score" in api.calls[0][2] and "min_score" not in api.calls[1][2]


async def test_answer_keeps_short_history():
    svc, api, store = service([Chat(1)])
    parts = await svc.answer(store.chats[1], "Что с ценами?")
    assert parts[0].startswith("<b>Ответ</b> по статьям [1]")
    assert '1. <a href="https://cab.test/#/event/5">Статья</a> – E1.RU' in parts[0]
    await svc.answer(store.chats[1], "А в регионе?")
    messages = api.calls[-1][2]
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]
    assert messages[-1]["content"] == "А в регионе?"
    svc.forget_history(1)
    await svc.answer(store.chats[1], "Новый вопрос")
    assert len(api.calls[-1][2]) == 1

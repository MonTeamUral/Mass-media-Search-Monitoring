from datetime import datetime

from app import jobs, texts
from app.store import Chat
from tests.fakes import GOOD_KEY, TZ, FakeApi, FakeStore, FixedService, Outbox, news, settings

DAY = datetime(2026, 11, 7, 12, 0, tzinfo=TZ)
NIGHT = datetime(2026, 11, 7, 23, 0, tzinfo=TZ)


def service(chats, now=DAY, **values):
    api, store = FakeApi(), FakeStore(chats)
    return FixedService(api, store, settings(**values), now), api, store


async def test_new_subscriber_is_not_flooded_with_old_news():
    svc, api, store = service([Chat(1)])
    api.news_pages = [{"items": [news(1, "Старая важная")], "total": 1}]
    outbox = Outbox()

    assert await jobs.check_alerts(svc, outbox) == 0
    assert outbox.messages == []
    assert store.sent[1] == {1} and store.chats[1].alerts_checked_at is not None


async def test_fresh_news_sent_once_and_rest_summarized():
    svc, api, store = service([Chat(1, alerts_checked_at=DAY)], alerts_per_check=2)
    store.sent[1] = {1}
    items = [news(n, f"Новость {n}") for n in range(1, 6)]
    api.news_pages = [{"items": items, "total": 5}, {"items": items, "total": 5}]
    outbox = Outbox()

    assert await jobs.check_alerts(svc, outbox) == 2
    sent_titles = [text for _, text in outbox.messages]
    assert "Новость 2" in sent_titles[0] and "Новость 3" in sent_titles[1]
    assert sent_titles[2] == texts.more_alerts(2)
    # запрос – вчера и сегодня, важное для меня, сначала самое важное
    params = api.calls[0][2]
    assert (params["date_from"], params["date_to"], params["min_score"], params["sort"]) == (
        "2026-11-06", "2026-11-07", 7, "important")
    # повторно не присылаются
    outbox.messages.clear()
    assert await jobs.check_alerts(svc, outbox) == 0 and outbox.messages == []


async def test_no_alerts_at_night():
    svc, api, store = service([Chat(1, alerts_checked_at=DAY)], now=NIGHT)
    api.news_pages = [{"items": [news(1, "Ночная")], "total": 1}]
    assert await jobs.check_alerts(svc, Outbox()) == 0
    assert api.calls == []


async def test_revoked_key_unlinks_and_warns():
    svc, api, store = service([Chat(1, api_token=GOOD_KEY, user_id=1, alerts_checked_at=DAY)])
    api.revoked = True
    api.news_pages = [{"items": [news(1, "Важная")], "total": 1}]
    outbox = Outbox()

    await jobs.check_alerts(svc, outbox)
    assert store.chats[1].api_token is None
    # чат начинает считаться заново: предупреждение есть, а старые новости не сыплются
    assert outbox.messages == [(1, texts.REVOKED)]
    assert api.calls[-1][1] is None


async def test_blocked_bot_forgets_chat():
    svc, api, store = service([Chat(1, alerts_checked_at=DAY), Chat(2, alerts_checked_at=DAY)])
    api.news_pages = [{"items": [news(1, "Важная")], "total": 1}, {"items": [news(1, "Важная")], "total": 1}]
    outbox = Outbox(gone={1})

    assert await jobs.check_alerts(svc, outbox) == 1
    assert store.forgotten == [1] and outbox.messages[0][0] == 2


async def test_morning_digest_once_per_day_at_chosen_hour():
    morning = datetime(2026, 11, 7, 9, 5, tzinfo=TZ)
    svc, api, store = service([Chat(1, api_token=GOOD_KEY, user_id=1, digest_hour=9), Chat(2, digest_hour=10),
                               Chat(3, digest_hour=None)], now=morning)
    api.digests = [{"available": True, "region": None, "main": [{"text": "Главное", "refs": [1]}],
                    "articles": [{"n": 1, "id": 1, "title": "Статья", "source": "РБК", "url": "https://r.test"}]}]
    outbox = Outbox()

    assert await jobs.send_digests(svc, outbox) == 1
    assert outbox.messages[0][0] == 1 and "Сводка за 6–7 ноября" in outbox.messages[0][1]
    assert [call for call in api.calls if call[0] == "digest"][0][2]["date_from"] == "2026-11-06"
    assert await jobs.send_digests(svc, outbox) == 0


async def test_morning_without_cabinet_sends_home():
    morning = datetime(2026, 11, 7, 9, 5, tzinfo=TZ)
    svc, api, store = service([Chat(1, digest_hour=9)], now=morning)
    outbox = Outbox()
    assert await jobs.send_digests(svc, outbox) == 1
    assert "Главное за" in outbox.messages[0][1]
    assert not [call for call in api.calls if call[0] == "digest"]

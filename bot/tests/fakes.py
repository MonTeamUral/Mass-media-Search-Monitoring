"""Подмены API и базы для тестов: бот проверяется без Telegram, backend и PostgreSQL."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.api import Answer, Unauthorized
from app.config import Settings
from app.service import Service
from app.store import Chat

TZ = ZoneInfo("Asia/Yekaterinburg")
REGION_LIST = [
    {"code": "66", "name": "Свердловская область", "federal_district": "Уральский"},
    {"code": "74", "name": "Челябинская область", "federal_district": "Уральский"},
    {"code": "77", "name": "Москва", "federal_district": "Центральный"},
]
REGIONS = {region["code"]: region["name"] for region in REGION_LIST}
GOOD_KEY = "msmm_" + "a" * 32


def settings(**values) -> Settings:
    return Settings(database_url="postgresql://test", **values)


def news(news_id: int, title: str, score: int = 8, **extra) -> dict:
    return {
        "id": news_id, "title": title, "url": f"https://news.test/{news_id}", "source": "E1.RU",
        "published_at": "2026-11-07T09:30:00+00:00", "summary": f"Выжимка: {title}", "my_priority_score": score,
        "priority_score": score, "regions": ["66"], "priority_reasons": ["Решение властей региона"], **extra,
    }


class FakeApi:
    def __init__(self) -> None:
        self.news_pages: list[dict] = []
        self.digests: list[dict] = []
        self.overviews: list[dict] = []
        self.calls: list[tuple] = []
        self.revoked = False
        self.focus_region = "74"
        self.hidden: set[int] = set()
        self.topic_list = [{"id": 3, "name": "цены на топливо", "count": 12}]
        self.source_list = [
            {"id": 1, "name": "РБК", "region": None, "state": "ok", "news_24h": 10, "hidden": False},
            {"id": 2, "name": "E1.RU", "region": {"code": "66", "name": "Свердловская область"}, "state": "late",
             "news_24h": 4, "hidden": False},
        ]
        self.chat_answer = Answer(text="**Ответ** по статьям [1]", sources=[
            {"n": 1, "kind": "article", "id": 5, "title": "Статья", "source": "E1.RU"}])

    def _auth(self, token):
        if token and (self.revoked or token != GOOD_KEY):
            raise Unauthorized(401, "Сеанс истёк")

    async def regions(self):
        return REGION_LIST

    async def me(self, token):
        self._auth(token)
        return {"id": 1, "email": "user@example.ru"}

    async def focus(self, token):
        self._auth(token)
        return {"region_code": self.focus_region, "industry_code": None, "task_text": ""}

    async def set_region(self, token, region):
        self._auth(token)
        self.calls.append(("set_region", token, region))
        self.focus_region = region

    # открытые разделы, как настоящий API: с отозванным ключом отвечают как без входа, без 401

    async def news(self, token, **params):
        self.calls.append(("news", token, params))
        return self.news_pages.pop(0) if self.news_pages else {"items": [], "total": 0}

    async def overview(self, token, **params):
        self.calls.append(("overview", token, params))
        return self.overviews.pop(0) if self.overviews else {
            "total": 0, "high": 0, "region": None, "region_events": [], "country_events": [], "trends": [], "days": []}

    async def digest(self, token, **params):
        # сводка ИИ, как и вопросы, – только после входа
        if token is None:
            raise Unauthorized(401, "Сеанс истёк. Войдите снова.")
        self._auth(token)
        self.calls.append(("digest", token, params))
        return self.digests.pop(0) if self.digests else {"available": False, "articles": []}

    async def article(self, token, news_id):
        self.calls.append(("article", token, news_id))
        return news(news_id, f"Статья {news_id}", content="Первый абзац.\n\nВторой абзац.",
                    topics=[{"id": 3, "name": "цены на топливо"}], summary_issues=[],
                    similar=[{"id": 9, "title": "Похожая", "source": "РБК", "published_at": "2026-11-06T10:00:00+00:00",
                              "similarity": 0.8}])

    async def topics(self, token, **params):
        self.calls.append(("topics", token, params))
        return self.topic_list

    async def sources(self, token):
        self.calls.append(("sources", token, None))
        return [source | {"hidden": source["id"] in self.hidden} for source in self.source_list]

    async def hide_source(self, token, source_id, hidden):
        self._auth(token)
        self.calls.append(("hide_source", token, (source_id, hidden)))
        (self.hidden.add if hidden else self.hidden.discard)(source_id)

    async def moods(self, token, **params):
        self.calls.append(("moods", token, params))
        return {"region": {"code": params["region"], "name": REGIONS[params["region"]]} if params.get("region") else None,
                "available": True, "spheres": [{"id": 1, "name": "Цены", "queries": 1, "worried": 1, "prev_queries": 0}]}

    async def queries(self, token, **params):
        self.calls.append(("queries", token, params))
        return {"items": [{"id": 4, "text": "бензин", "summary": "Цены растут", "sphere": {"id": 1, "name": "Цены"},
                           "traffic": 200, "concern": 1}], "total": 1}

    async def query(self, token, query_id, **params):
        self.calls.append(("query", token, (query_id, params)))
        return {"id": query_id, "text": "бензин", "sphere": {"id": 1, "name": "Цены"}, "traffic": 300, "concern": 1,
                "first_day": "2026-11-06", "last_day": "2026-11-07", "summary": "Цены растут",
                "news": [{"title": "Бензин подорожал", "url": "https://n.test/1", "source": "n.test"}],
                "related": [{"id": 7, "title": "АЗС подняли цены", "source": "E1.RU"}]}

    async def chat(self, token, messages, on_status=None, article_ids=None):
        if token is None:
            raise Unauthorized(401, "Сеанс истёк. Войдите снова.")
        self._auth(token)
        self.calls.append(("chat", token, messages, article_ids or []))
        return self.chat_answer


class FakeStore:
    def __init__(self, chats: list[Chat] | None = None) -> None:
        self.chats = {chat.chat_id: chat for chat in chats or []}
        self.sent: dict[int, set[int]] = {}
        self.forgotten: list[int] = []
        self.digests: dict[int, date] = {}
        self.feeds: dict[int, dict] = {}

    async def get(self, chat_id):
        return self.chats.get(chat_id)

    async def ensure(self, chat_id):
        return self.chats.setdefault(chat_id, Chat(chat_id))

    async def unlink(self, chat_id):
        chat = self.chats[chat_id]
        chat.api_token, chat.user_id, chat.alerts_checked_at = None, None, None

    async def set_alerts(self, chat_id, on):
        chat = self.chats[chat_id]
        chat.alerts, chat.alerts_checked_at = on, None

    async def alert_chats(self):
        return [chat for chat in self.chats.values() if chat.alerts]

    async def digest_due(self, hour, today):
        return [chat for chat in self.chats.values()
                if chat.digest_hour == hour and self.digests.get(chat.chat_id) != today]

    async def mark_digest(self, chat_id, today):
        self.digests[chat_id] = today

    async def mark_checked(self, chat_id):
        self.chats[chat_id].alerts_checked_at = datetime.now(TZ)

    async def sent_ids(self, chat_id, ids):
        return self.sent.get(chat_id, set()) & set(ids)

    async def mark_sent(self, chat_id, ids):
        self.sent.setdefault(chat_id, set()).update(ids)

    async def forget(self, chat_id):
        self.forgotten.append(chat_id)
        self.chats.pop(chat_id, None)

    async def get_feed(self, chat_id):
        return dict(self.feeds.get(chat_id, {}))

    async def set_feed(self, chat_id, feed):
        self.feeds[chat_id] = dict(feed)


class FixedService(Service):
    """Сервис с подставленным временем."""

    def __init__(self, api, store, settings, now: datetime) -> None:
        super().__init__(api, store, settings)
        self._now = now

    def now(self) -> datetime:
        return self._now


class Outbox:
    def __init__(self, gone: set[int] | None = None) -> None:
        self.messages: list[tuple[int, str]] = []
        self.markups: list = []
        self.gone = gone or set()

    async def __call__(self, chat_id, text, markup=None):
        from app.jobs import ChatGone

        if chat_id in self.gone:
            raise ChatGone()
        self.messages.append((chat_id, text))
        self.markups.append(markup)

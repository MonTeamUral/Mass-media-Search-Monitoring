"""Подмены API и базы для тестов: бот проверяется без Telegram, backend и PostgreSQL."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.api import Answer, Unauthorized
from app.config import Settings
from app.service import Service
from app.store import Chat

TZ = ZoneInfo("Asia/Yekaterinburg")
REGIONS = {"66": "Свердловская область", "74": "Челябинская область"}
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
        self.calls: list[tuple] = []
        self.revoked = False
        self.focus_region = "74"
        self.chat_answer = Answer(text="**Ответ** по статьям [1]", sources=[
            {"n": 1, "kind": "article", "id": 5, "title": "Статья", "source": "E1.RU"}])

    def _auth(self, token):
        if token and (self.revoked or token != GOOD_KEY):
            raise Unauthorized(401, "Сеанс истёк")

    async def regions(self):
        return REGIONS

    async def me(self, token):
        self._auth(token)
        return {"id": 1, "email": "user@example.ru"}

    async def focus(self, token):
        self._auth(token)
        return {"region_code": self.focus_region}

    async def news(self, token, **params):
        # как настоящий API: открытый раздел с отозванным ключом отвечает как без входа, без 401
        self.calls.append(("news", token, params))
        return self.news_pages.pop(0) if self.news_pages else {"items": [], "total": 0}

    async def digest(self, token, **params):
        self.calls.append(("digest", token, params))
        return self.digests.pop(0) if self.digests else {"available": False, "articles": []}

    async def queries(self, token, **params):
        self.calls.append(("queries", token, params))
        return {"items": [], "total": 0}

    async def chat(self, token, messages, on_status=None):
        self._auth(token)
        self.calls.append(("chat", token, messages))
        return self.chat_answer


class FakeStore:
    def __init__(self, chats: list[Chat] | None = None) -> None:
        self.chats = {chat.chat_id: chat for chat in chats or []}
        self.sent: dict[int, set[int]] = {}
        self.forgotten: list[int] = []
        self.digests: dict[int, date] = {}

    async def get(self, chat_id):
        return self.chats.get(chat_id)

    async def ensure(self, chat_id):
        return self.chats.setdefault(chat_id, Chat(chat_id))

    async def unlink(self, chat_id):
        chat = self.chats[chat_id]
        chat.api_token, chat.user_id, chat.alerts_checked_at = None, None, None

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
        self.gone = gone or set()

    async def __call__(self, chat_id, text):
        from app.jobs import ChatGone

        if chat_id in self.gone:
            raise ChatGone()
        self.messages.append((chat_id, text))

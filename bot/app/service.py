"""Что бот отвечает: сводка, важное, запросы жителей, ответы ассистента. Общее для кнопок и рассылок.

Все данные – из REST API. Если ключ чата отозван в кабинете (401), чат отключается от кабинета, запрос
повторяется без ключа, а к ответу добавляется предупреждение.
"""

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app import texts
from app.api import Api, Unauthorized
from app.config import Settings
from app.store import Chat, Store

IMPORTANT_LIMIT = 10
FALLBACK_LIMIT = 5
QUERIES_DAYS = 7
QUERIES_LIMIT = 7
# Открытые разделы API с отозванным ключом отвечают как без входа, а не 401. Поэтому ключ проверяется
# отдельно через /api/me, не чаще раза в столько секунд на чат
KEY_CHECK_SEC = 300


@dataclass
class Viewer:
    region: str
    email: str | None = None
    notice: str | None = None


@dataclass
class History:
    messages: list[dict] = field(default_factory=list)
    updated: float = 0.0


class Service:
    def __init__(self, api: Api, store: Store, settings: Settings) -> None:
        self.api = api
        self.store = store
        self.settings = settings
        self.tz = ZoneInfo(settings.bot_timezone)
        self._regions: dict[str, str] = {}
        self._history: dict[int, History] = {}
        # когда ключ чата последний раз проверялся: chat_id → time.monotonic()
        self._key_checked: dict[int, float] = {}

    # --- время по часовому поясу бота ---

    def now(self) -> datetime:
        return datetime.now(self.tz)

    def today(self) -> date:
        return self.now().date()

    def utc_offset(self) -> int:
        return int(self.now().utcoffset().total_seconds() // 60)

    def period(self, start: date, end: date) -> dict[str, Any]:
        return {"date_from": start.isoformat(), "date_to": end.isoformat(), "utc_offset": self.utc_offset()}

    # --- кто спрашивает ---

    async def regions(self) -> dict[str, str]:
        if not self._regions:
            self._regions = await self.api.regions()
        return self._regions

    async def region_name(self, code: str) -> str:
        return (await self.regions()).get(code, code)

    async def _unlink(self, chat: Chat) -> None:
        await self.store.unlink(chat.chat_id)
        chat.api_token, chat.user_id, chat.alerts_checked_at = None, None, None
        self._key_checked.pop(chat.chat_id, None)

    async def key_valid(self, chat: Chat) -> bool:
        """Ключ чата еще действует; отозван – чат отключается от кабинета."""
        if not chat.api_token:
            return False
        checked = self._key_checked.get(chat.chat_id)
        if checked is not None and time.monotonic() - checked < KEY_CHECK_SEC:
            return True
        try:
            await self.api.me(chat.api_token)
        except Unauthorized:
            await self._unlink(chat)
            return False
        self._key_checked[chat.chat_id] = time.monotonic()
        return True

    async def with_token(self, chat: Chat, request: Callable[[str | None], Awaitable[Any]]) -> tuple[Any, str | None]:
        """Запрос с ключом чата; ключ отозван – отключить чат, запросить без ключа и предупредить."""
        if chat.api_token:
            if await self.key_valid(chat):
                try:
                    return await request(chat.api_token), None
                except Unauthorized:
                    await self._unlink(chat)
            return await request(None), texts.REVOKED
        return await request(None), None

    async def viewer(self, chat: Chat) -> Viewer:
        if not chat.api_token:
            return Viewer(region=self.settings.default_region)
        try:
            me = await self.api.me(chat.api_token)
            focus = await self.api.focus(chat.api_token)
        except Unauthorized:
            await self._unlink(chat)
            return Viewer(region=self.settings.default_region, notice=texts.REVOKED)
        self._key_checked[chat.chat_id] = time.monotonic()
        return Viewer(region=focus.get("region_code") or self.settings.default_region, email=me.get("email"))

    # --- ответы ---

    async def greeting(self, chat: Chat) -> str:
        viewer = await self.viewer(chat)
        text = texts.greeting(chat.connected, viewer.email, await self.region_name(viewer.region))
        return f"{viewer.notice}\n\n{text}" if viewer.notice else text

    async def settings_text(self, chat: Chat) -> str:
        viewer = await self.viewer(chat)
        text = texts.settings(chat.connected, viewer.email, await self.region_name(viewer.region), chat.alerts,
                              chat.digest_hour)
        return f"{viewer.notice}\n\n{text}" if viewer.notice else text

    async def digest(self, chat: Chat, morning: bool = False) -> list[str]:
        """Сводка за сегодня; утренняя – за вчера и сегодня. Сегодня статей нет – за вчера."""
        today = self.today()
        start = today - timedelta(days=1) if morning else today
        data, notice = await self.with_token(chat, lambda token: self.api.digest(token, **self.period(start, today)))
        note = ""
        if not data.get("articles") and not morning:
            start = today = today - timedelta(days=1)
            data, _ = await self.with_token(chat, lambda token: self.api.digest(token, **self.period(start, today)))
            note = "Сегодня статей пока нет, вот сводка за вчера."
        text = texts.digest(data, texts.period_label(start, today), self.settings.cabinet_url, note)
        return texts.split(f"{notice}\n\n{text}" if notice else text)

    async def important(self, chat: Chat) -> list[str]:
        today = self.today()
        params = self.period(today, today) | {"sort": "important"}
        page, notice = await self.with_token(chat, lambda token: self.api.news(
            token, **params, min_score=self.settings.alerts_min_score, limit=IMPORTANT_LIMIT))
        title, note = f"Важное за {texts.day_label(today)}", ""
        if not page["items"]:
            page, _ = await self.with_token(chat, lambda token: self.api.news(token, **params, limit=FALLBACK_LIMIT))
            note = (f"Новостей с приоритетом от {self.settings.alerts_min_score} сегодня пока нет. "
                    "Самые важные из остальных:" if page["items"] else "Сегодня новостей пока нет.")
        text = texts.news_list(title, page["items"], await self.regions(), self.tz, today,
                               self.settings.cabinet_url, note)
        return texts.split(f"{notice}\n\n{text}" if notice else text)

    async def queries(self, chat: Chat) -> list[str]:
        viewer = await self.viewer(chat)
        today = self.today()
        start = today - timedelta(days=QUERIES_DAYS - 1)
        page, _ = await self.with_token(chat, lambda token: self.api.queries(
            token, region=viewer.region, date_from=start.isoformat(), date_to=today.isoformat(), view="mood",
            limit=QUERIES_LIMIT))
        text = texts.queries(page, await self.region_name(viewer.region), texts.period_label(start, today))
        return texts.split(f"{viewer.notice}\n\n{text}" if viewer.notice else text)

    async def answer(self, chat: Chat, question: str,
                     on_status: Callable[[str], Awaitable[None]] | None = None) -> list[str]:
        """Ответ ассистента. Последние сообщения разговора помнятся, после долгой паузы – забываются."""
        history = self._history.get(chat.chat_id)
        if history is None or time.monotonic() - history.updated > self.settings.chat_forget_min * 60:
            history = self._history[chat.chat_id] = History()
        messages = (history.messages + [{"role": "user", "content": question}])[-self.settings.chat_history:]
        # последним должен быть вопрос: обрезка могла оставить первым ответ ассистента – это не мешает
        result, notice = await self.with_token(chat, lambda token: self.api.chat(token, messages, on_status))
        history.messages = (messages + [{"role": "assistant", "content": result.text}])[-self.settings.chat_history:]
        history.updated = time.monotonic()
        text = texts.answer(result.text, result.sources, self.settings.cabinet_url)
        return texts.split(f"{notice}\n\n{text}" if notice else text)

    def forget_history(self, chat_id: int) -> None:
        self._history.pop(chat_id, None)

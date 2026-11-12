"""Что бот показывает: главное, новости с фильтрами, статьи, запросы жителей, источники, ответы ассистента.
Общее для кнопок и рассылок.

Все данные – из REST API. Если ключ чата отозван в кабинете, чат отключается от кабинета, запрос повторяется
без ключа, а к ответу добавляется предупреждение.
"""

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from aiogram.types import InlineKeyboardMarkup

from app import texts, views
from app.api import Api, Unauthorized
from app.config import Settings
from app.feed import Feed
from app.store import Chat, Store

QUERIES_LIMIT = 10
TOPICS_LIMIT = 12
MAX_MARKED = 3
# Открытые разделы API с отозванным ключом отвечают как без входа, а не 401. Поэтому ключ проверяется
# отдельно через /api/me, не чаще раза в столько секунд на чат
KEY_CHECK_SEC = 300


@dataclass
class Screen:
    """Сообщение бота: текст и кнопки под ним. parts – продолжение длинного текста отдельными сообщениями."""
    text: str
    markup: InlineKeyboardMarkup | None = None
    parts: list[str] = field(default_factory=list)


@dataclass
class Viewer:
    region: str
    email: str | None = None
    notice: str | None = None


@dataclass
class History:
    messages: list[dict] = field(default_factory=list)
    updated: float = 0.0


def with_notice(notice: str | None, text: str) -> str:
    return f"{notice}\n\n{text}" if notice else text


class Service:
    def __init__(self, api: Api, store: Store, settings: Settings) -> None:
        self.api = api
        self.store = store
        self.settings = settings
        self.tz = ZoneInfo(settings.bot_timezone)
        self._regions: list[dict] = []
        self._history: dict[int, History] = {}
        # когда ключ чата последний раз проверялся: chat_id → time.monotonic()
        self._key_checked: dict[int, float] = {}
        # статьи, отмеченные для вопроса ИИ: chat_id → [(id, заголовок)]
        self._marked: dict[int, list[tuple[int, str]]] = {}
        # чаты, от которых ждем слова для поиска
        self.searching: set[int] = set()

    # --- время по часовому поясу бота ---

    def now(self) -> datetime:
        return datetime.now(self.tz)

    def today(self) -> date:
        return self.now().date()

    def utc_offset(self) -> int:
        return int(self.now().utcoffset().total_seconds() // 60)

    def period(self, start: date, end: date) -> dict[str, Any]:
        return {"date_from": start.isoformat(), "date_to": end.isoformat(), "utc_offset": self.utc_offset()}

    # --- регионы и кто спрашивает ---

    async def regions_list(self) -> list[dict]:
        if not self._regions:
            self._regions = await self.api.regions()
        return self._regions

    async def regions(self) -> dict[str, str]:
        return {region["code"]: region["name"] for region in await self.regions_list()}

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

    # --- приветствие и настройки ---

    async def greeting(self, chat: Chat) -> str:
        viewer = await self.viewer(chat)
        return with_notice(viewer.notice, texts.greeting(chat.connected, viewer.email,
                                                         await self.region_name(viewer.region)))

    async def settings_screen(self, chat: Chat) -> Screen:
        viewer = await self.viewer(chat)
        name = await self.region_name(viewer.region)
        text = texts.settings(chat.connected, viewer.email, name, chat.alerts, chat.digest_hour)
        return Screen(with_notice(viewer.notice, text),
                      views.settings_keyboard(chat.connected, chat.alerts, chat.digest_hour, name))

    async def set_region(self, chat: Chat, code: str | None) -> bool:
        """Мой регион в кабинете. False – бот не подключен к кабинету."""
        if not await self.key_valid(chat):
            return False
        await self.api.set_region(chat.api_token, code)
        # важные новости считаются заново для нового региона
        await self.store.set_alerts(chat.chat_id, chat.alerts)
        return True

    # --- Главное ---

    async def home(self, chat: Chat) -> Screen:
        """Главное за сегодня; сегодня статей нет – за вчера."""
        day = self.today()
        data, notice = await self.with_token(chat, lambda token: self.api.overview(token, **self.period(day, day)))
        note = ""
        if not data["total"]:
            day = day - timedelta(days=1)
            data, _ = await self.with_token(chat, lambda token: self.api.overview(token, **self.period(day, day)))
            note = "Сегодня статей пока нет, вот главное за вчера."
        text, markup = views.home(data, day, await self.regions(), self.tz, note)
        return Screen(with_notice(notice, text), markup)

    async def trends(self, chat: Chat) -> Screen:
        day = self.today()
        data, _ = await self.with_token(chat, lambda token: self.api.overview(token, **self.period(day, day)))
        return Screen(*views.trends(data.get("trends") or [], bool(data.get("trends_comparable"))))

    async def days(self, chat: Chat) -> Screen:
        day = self.today()
        data, _ = await self.with_token(chat, lambda token: self.api.overview(token, **self.period(day, day)))
        return Screen(*views.days(data.get("days") or []))

    async def digest(self, chat: Chat, morning: bool = False, day: date | None = None) -> list[str]:
        """Сводка за сегодня, за выбранный день или утренняя – за вчера и сегодня. Сегодня статей нет – за вчера.
        Только после подключения к кабинету: API отдает сводку ИИ только после входа."""
        if not await self.key_valid(chat):
            return [texts.NEED_CABINET_AI]
        end = day or self.today()
        start = end - timedelta(days=1) if morning else end
        data, notice = await self.with_token(chat, lambda token: self.api.digest(token, **self.period(start, end)))
        note = ""
        if not data.get("articles") and not morning and day is None:
            start = end = end - timedelta(days=1)
            data, _ = await self.with_token(chat, lambda token: self.api.digest(token, **self.period(start, end)))
            note = "Сегодня статей пока нет, вот сводка за вчера."
        text = texts.digest(data, texts.period_label(start, end), self.settings.cabinet_url, note)
        return texts.split(with_notice(notice, text))

    # --- Новости ---

    async def feed(self, chat: Chat) -> Feed:
        return Feed.load(await self.store.get_feed(chat.chat_id))

    async def save_feed(self, chat: Chat, feed: Feed) -> None:
        await self.store.set_feed(chat.chat_id, feed.dump())

    async def feed_screen(self, chat: Chat, feed: Feed | None = None) -> Screen:
        feed = feed or await self.feed(chat)
        viewer = await self.viewer(chat)
        today = self.today()
        page, notice = await self.with_token(chat, lambda token: self.api.news(
            token, **feed.params(today, viewer.region, self.utc_offset())))
        if feed.page and not page["items"] and page["total"]:
            # страниц стало меньше (вышли новости или сменился отбор) – первая страница
            feed.page = 0
            await self.save_feed(chat, feed)
            page, _ = await self.with_token(chat, lambda token: self.api.news(
                token, **feed.params(today, viewer.region, self.utc_offset())))
        text, markup = views.feed_list(feed, page, await self.regions(), viewer.region, self.tz, today)
        return Screen(with_notice(notice or viewer.notice, text), markup)

    async def filter_menu(self, chat: Chat) -> Screen:
        feed = await self.feed(chat)
        viewer = await self.viewer(chat)
        return Screen(*views.filter_menu(feed, await self.regions(), viewer.region))

    async def topics(self, chat: Chat, feed: Feed) -> list[dict]:
        """Частые темы при текущем отборе, без отбора по самой теме."""
        viewer = await self.viewer(chat)
        params = feed.params(self.today(), viewer.region, self.utc_offset())
        for key in ("topic", "limit", "offset", "sort"):
            params.pop(key, None)
        topics, _ = await self.with_token(chat, lambda token: self.api.topics(token, **params, limit=TOPICS_LIMIT))
        return topics

    async def sources_list(self, chat: Chat) -> list[dict]:
        items, _ = await self.with_token(chat, lambda token: self.api.sources(token))
        return items

    async def filter_options(self, chat: Chat, name: str) -> Screen:
        feed = await self.feed(chat)
        viewer = await self.viewer(chat)
        topics = await self.topics(chat, feed) if name == "topic" else None
        sources = await self.sources_list(chat) if name == "source" else None
        return Screen(*views.filter_options(name, feed, await self.region_name(viewer.region), topics, sources))

    async def set_filter(self, chat: Chat, name: str, value: str) -> Feed:
        """Выбор в меню фильтров. Значение «-» – снять фильтр."""
        feed = await self.feed(chat)
        if name == "period":
            feed.period = value
        elif name == "min":
            feed.min = int(value)
        elif name == "gen":
            feed.general = value == "1"
        elif name == "region":
            feed.region = "" if value == "-" else value
        elif name == "topic":
            feed.topic, feed.topic_name = None, ""
            if value != "-":
                feed.topic = int(value)
                names = {topic["id"]: topic["name"] for topic in await self.topics(chat, feed)}
                feed.topic_name = names.get(feed.topic, "")
        elif name == "src":
            feed.source, feed.source_name = ("" if value == "-" else value), ""
            if value.isdigit():
                names = {str(source["id"]): source["name"] for source in await self.sources_list(chat)}
                feed.source_name = names.get(value, "")
        elif name == "abroad":
            feed.abroad = "" if value == "-" else value
        feed.page = 0
        await self.save_feed(chat, feed)
        return feed

    async def open_topic(self, chat: Chat, topic_id: int) -> Screen:
        """Тема из тенденций недели: новости по ней за неделю."""
        day = self.today()
        data, _ = await self.with_token(chat, lambda token: self.api.overview(token, **self.period(day, day)))
        names = {trend["id"]: trend["name"] for trend in data.get("trends") or []}
        feed = Feed(topic=topic_id, topic_name=names.get(topic_id, ""), sort="important")
        await self.save_feed(chat, feed)
        return await self.feed_screen(chat, feed)

    async def important_today(self, chat: Chat) -> Screen:
        feed = Feed(period="today", min=self.settings.alerts_min_score, sort="important")
        await self.save_feed(chat, feed)
        return await self.feed_screen(chat, feed)

    async def search(self, chat: Chat, words: str) -> Screen:
        feed = await self.feed(chat)
        feed.q, feed.page = words.strip()[:200], 0
        await self.save_feed(chat, feed)
        return await self.feed_screen(chat, feed)

    # --- Статья ---

    async def article_data(self, chat: Chat, news_id: int) -> dict:
        item, _ = await self.with_token(chat, lambda token: self.api.article(token, news_id))
        return item

    async def article(self, chat: Chat, news_id: int) -> Screen:
        item = await self.article_data(chat, news_id)
        today = self.today()
        return Screen(*views.article(item, await self.regions(), self.tz, today, self.settings.cabinet_url))

    async def article_body(self, chat: Chat, news_id: int) -> list[str]:
        return views.article_body(await self.article_data(chat, news_id))

    async def similar(self, chat: Chat, news_id: int) -> Screen:
        return Screen(*views.similar(await self.article_data(chat, news_id), self.tz, self.today()))

    async def mark(self, chat: Chat, news_id: int) -> Screen:
        """Отметить статью для вопроса ИИ, как «@» в кабинете: до трех, самые старые вытесняются."""
        item = await self.article_data(chat, news_id)
        marked = [entry for entry in self._marked.get(chat.chat_id, []) if entry[0] != news_id]
        marked = (marked + [(news_id, item["title"])])[-MAX_MARKED:]
        self._marked[chat.chat_id] = marked
        self.searching.discard(chat.chat_id)
        return Screen(*views.marked([title for _, title in marked]))

    def clear_marks(self, chat_id: int) -> None:
        self._marked.pop(chat_id, None)

    # --- Запросы жителей ---

    async def queries_screen(self, chat: Chat, scope: str = "m", period: str = "w", sphere: str = "-") -> Screen:
        viewer = await self.viewer(chat)
        today = self.today()
        start = today - timedelta(days=views.QUERY_PERIODS.get(period, views.QUERY_PERIODS["w"])[1])
        params: dict[str, Any] = {"date_from": start.isoformat(), "date_to": today.isoformat()}
        if scope == "m":
            params["region"] = viewer.region
        moods, notice = await self.with_token(chat, lambda token: self.api.moods(token, **params))
        page, _ = await self.with_token(chat, lambda token: self.api.queries(
            token, **params, view="mood", limit=QUERIES_LIMIT, sphere=None if sphere == "-" else sphere))
        text, markup = views.queries_view(moods, page, scope, period, sphere)
        return Screen(with_notice(notice or viewer.notice, text), markup)

    async def query(self, chat: Chat, query_id: int, scope: str) -> Screen:
        viewer = await self.viewer(chat)
        params = {"region": viewer.region} if scope == "m" else {}
        item, _ = await self.with_token(chat, lambda token: self.api.query(token, query_id, **params))
        return Screen(*views.query_detail(item, self.tz, self.today()))

    # --- Источники ---

    async def sources_screen(self, chat: Chat) -> Screen:
        items = await self.sources_list(chat)
        return Screen(*views.sources(items, chat.connected))

    async def toggle_source(self, chat: Chat, source_id: int) -> bool:
        """Скрыть источник у себя или снова показывать. False – бот не подключен к кабинету."""
        if not await self.key_valid(chat):
            return False
        hidden = {source["id"]: source.get("hidden") for source in await self.sources_list(chat)}
        await self.api.hide_source(chat.api_token, source_id, not hidden.get(source_id, False))
        return True

    # --- Ассистент ---

    async def answer(self, chat: Chat, question: str,
                     on_status: Callable[[str], Awaitable[None]] | None = None) -> list[str]:
        """Ответ ассистента, об отмеченных статьях – если они есть. Последние сообщения разговора помнятся,
        после долгой паузы – забываются."""
        # API отвечает на вопросы только после входа: без подключения к кабинету – подсказка
        if not await self.key_valid(chat):
            return [texts.NEED_CABINET_AI]
        history = self._history.get(chat.chat_id)
        if history is None or time.monotonic() - history.updated > self.settings.chat_forget_min * 60:
            history = self._history[chat.chat_id] = History()
        messages = (history.messages + [{"role": "user", "content": question}])[-self.settings.chat_history:]
        marked = [news_id for news_id, _ in self._marked.get(chat.chat_id, [])]
        result, notice = await self.with_token(chat, lambda token: self.api.chat(token, messages, on_status, marked))
        # отметки действуют на один вопрос, как в кабинете
        self.clear_marks(chat.chat_id)
        history.messages = (messages + [{"role": "assistant", "content": result.text}])[-self.settings.chat_history:]
        history.updated = time.monotonic()
        text = texts.answer(result.text, result.sources, self.settings.cabinet_url)
        return texts.split(with_notice(notice, text))

    def forget_history(self, chat_id: int) -> None:
        self._history.pop(chat_id, None)
        self.clear_marks(chat_id)

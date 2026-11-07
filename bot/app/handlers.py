"""Обработчики Telegram: меню внизу экрана, кнопки под сообщениями и вопросы ассистенту.

Списки (новости, фильтры, запросы жителей, источники, настройки) меняются в том же сообщении, чтобы не засорять
чат. Статья, сводка и ответ ИИ приходят новыми сообщениями: список, из которого их открыли, остается выше.
"""

import functools
import logging
from datetime import date

from aiogram import F, Router
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup

from app import texts, views
from app.api import ApiError, Unauthorized
from app.service import Screen, Service

logger = logging.getLogger(__name__)


def menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=texts.BTN_HOME), KeyboardButton(text=texts.BTN_NEWS)],
            [KeyboardButton(text=texts.BTN_SEARCH), KeyboardButton(text=texts.BTN_QUERIES)],
            [KeyboardButton(text=texts.BTN_SOURCES), KeyboardButton(text=texts.BTN_SETTINGS)],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Напишите вопрос или нажмите кнопку",
    )


async def send(message: Message, screen: Screen) -> None:
    await message.answer(screen.text, reply_markup=screen.markup)


async def send_parts(message: Message, parts: list[str]) -> None:
    for part in parts:
        await message.answer(part, reply_markup=menu())


async def show(callback: CallbackQuery, screen: Screen) -> None:
    """Заменить сообщение с кнопками; старое сообщение изменить нельзя – прислать новое."""
    try:
        await callback.message.edit_text(screen.text, reply_markup=screen.markup)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc):
            await callback.message.answer(screen.text, reply_markup=screen.markup)


async def _delete(message: Message) -> None:
    try:
        await message.delete()
    except TelegramBadRequest:
        pass


def safe(handler):
    """Кнопка под сообщением: ошибка API – всплывающее сообщение, а не тишина."""
    @functools.wraps(handler)
    async def wrapper(callback: CallbackQuery, *args, **kwargs):
        try:
            await handler(callback, *args, **kwargs)
        except ApiError as exc:
            await callback.answer(exc.message[:190], show_alert=True)
            return
        except (ValueError, KeyError, IndexError):
            logger.exception("Кнопка %s", callback.data)
            await callback.answer(texts.OUTDATED, show_alert=True)
            return
        try:
            await callback.answer()
        except TelegramBadRequest:
            pass
    return wrapper


def build_router(service: Service) -> Router:
    router = Router()
    store = service.store

    async def chat_of(chat_id: int):
        return await store.ensure(chat_id)

    async def guarded(message: Message, action) -> None:
        """Пункт меню: сбросить ожидание слов поиска и показать ошибку API текстом."""
        service.searching.discard(message.chat.id)
        try:
            await action(await chat_of(message.chat.id))
        except ApiError as exc:
            await message.answer(texts.esc(exc.message), reply_markup=menu())

    # --- начало и помощь ---

    @router.message(CommandStart())
    async def start(message: Message, command: CommandObject) -> None:
        chat = await chat_of(message.chat.id)
        key = (command.args or "").strip()
        if key:
            # ключ из кабинета: кнопка «Подключить» открывает t.me/<бот>?start=<ключ>
            try:
                me = await service.api.me(key)
            except Unauthorized:
                await message.answer(texts.BAD_KEY, reply_markup=menu())
                return
            except ApiError as exc:
                await message.answer(texts.esc(exc.message), reply_markup=menu())
                return
            await store.link(chat.chat_id, key, me["id"])
            service.forget_history(chat.chat_id)
            chat = await store.get(chat.chat_id)
        await message.answer(await service.greeting(chat), reply_markup=menu())

    @router.message(Command("help"))
    async def help_(message: Message) -> None:
        await message.answer(texts.HELP, reply_markup=menu())

    # --- меню внизу экрана ---

    @router.message(F.text == texts.BTN_HOME)
    @router.message(Command("home"))
    async def home(message: Message) -> None:
        async def action(chat):
            await send(message, await service.home(chat))
        await guarded(message, action)

    async def send_digest(message: Message, chat, day: date | None = None) -> None:
        wait = await message.answer(texts.WAIT_DIGEST)
        await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
        try:
            parts = await service.digest(chat, day=day)
        finally:
            await _delete(wait)
        await send_parts(message, parts)

    @router.message(F.text == texts.OLD_DIGEST)
    @router.message(Command("digest"))
    async def digest(message: Message) -> None:
        await guarded(message, lambda chat: send_digest(message, chat))

    @router.message(F.text == texts.OLD_IMPORTANT)
    @router.message(Command("important"))
    async def important(message: Message) -> None:
        async def action(chat):
            await send(message, await service.important_today(chat))
        await guarded(message, action)

    @router.message(F.text == texts.BTN_NEWS)
    @router.message(Command("news"))
    async def news(message: Message) -> None:
        async def action(chat):
            await send(message, await service.feed_screen(chat))
        await guarded(message, action)

    @router.message(F.text == texts.BTN_SEARCH)
    @router.message(Command("search"))
    async def search(message: Message, command: CommandObject | None = None) -> None:
        words = (command.args or "").strip() if command else ""

        async def action(chat):
            if words:
                await send(message, await service.search(chat, words))
            else:
                service.searching.add(chat.chat_id)
                await message.answer(texts.ASK_SEARCH, reply_markup=menu())
        await guarded(message, action)

    @router.message(F.text.in_({texts.BTN_QUERIES, texts.OLD_QUERIES}))
    @router.message(Command("queries"))
    async def queries(message: Message) -> None:
        async def action(chat):
            await send(message, await service.queries_screen(chat))
        await guarded(message, action)

    @router.message(F.text == texts.BTN_SOURCES)
    @router.message(Command("sources"))
    async def sources(message: Message) -> None:
        async def action(chat):
            await send(message, await service.sources_screen(chat))
        await guarded(message, action)

    @router.message(F.text == texts.BTN_SETTINGS)
    @router.message(Command("settings"))
    async def settings(message: Message) -> None:
        async def action(chat):
            await send(message, await service.settings_screen(chat))
        await guarded(message, action)

    # --- Главное ---

    @router.callback_query(F.data == "h:ai")
    @safe
    async def home_digest(callback: CallbackQuery) -> None:
        await send_digest(callback.message, await chat_of(callback.message.chat.id))

    @router.callback_query(F.data.startswith("h:d:"))
    @safe
    async def day_digest(callback: CallbackQuery) -> None:
        day = date.fromisoformat(callback.data.split(":", 2)[2])
        await send_digest(callback.message, await chat_of(callback.message.chat.id), day)

    @router.callback_query(F.data == "h:imp")
    @safe
    async def home_important(callback: CallbackQuery) -> None:
        await send(callback.message, await service.important_today(await chat_of(callback.message.chat.id)))

    @router.callback_query(F.data == "h:tr")
    @safe
    async def home_trends(callback: CallbackQuery) -> None:
        await send(callback.message, await service.trends(await chat_of(callback.message.chat.id)))

    @router.callback_query(F.data == "h:days")
    @safe
    async def home_days(callback: CallbackQuery) -> None:
        await send(callback.message, await service.days(await chat_of(callback.message.chat.id)))

    @router.callback_query(F.data.startswith("h:t:"))
    @safe
    async def home_topic(callback: CallbackQuery) -> None:
        topic = int(callback.data.split(":")[2])
        await send(callback.message, await service.open_topic(await chat_of(callback.message.chat.id), topic))

    # --- Статья ---

    @router.callback_query(F.data.startswith("a:"))
    @safe
    async def open_article(callback: CallbackQuery) -> None:
        news_id = int(callback.data.split(":")[1])
        await send(callback.message, await service.article(await chat_of(callback.message.chat.id), news_id))

    @router.callback_query(F.data.startswith("ab:"))
    @safe
    async def article_body(callback: CallbackQuery) -> None:
        news_id = int(callback.data.split(":")[1])
        for part in await service.article_body(await chat_of(callback.message.chat.id), news_id):
            await callback.message.answer(part)

    @router.callback_query(F.data.startswith("as:"))
    @safe
    async def article_similar(callback: CallbackQuery) -> None:
        news_id = int(callback.data.split(":")[1])
        await send(callback.message, await service.similar(await chat_of(callback.message.chat.id), news_id))

    @router.callback_query(F.data.startswith("aq:"))
    @safe
    async def article_ask(callback: CallbackQuery) -> None:
        news_id = int(callback.data.split(":")[1])
        await send(callback.message, await service.mark(await chat_of(callback.message.chat.id), news_id))

    @router.callback_query(F.data == "am:clear")
    @safe
    async def clear_marks(callback: CallbackQuery) -> None:
        service.clear_marks(callback.message.chat.id)
        await show(callback, Screen("Отметки сняты: следующий вопрос – по всем собранным статьям."))

    # --- Новости и фильтры ---

    @router.callback_query(F.data.startswith("f:"))
    @safe
    async def feed_action(callback: CallbackQuery) -> None:
        chat = await chat_of(callback.message.chat.id)
        parts = callback.data.split(":")
        action = parts[1]
        if action == "menu":
            await show(callback, await service.filter_menu(chat))
            return
        feed = await service.feed(chat)
        if action == "pg":
            feed.page = max(0, int(parts[2]))
        elif action == "sort":
            feed.sort, feed.page = ("important" if feed.sort == "new" else "new"), 0
        elif action == "reset":
            feed = feed.reset()
        elif action == "noq":
            feed.q, feed.page = "", 0
        await service.save_feed(chat, feed)
        await show(callback, await service.feed_screen(chat, feed))

    @router.callback_query(F.data.startswith("fo:"))
    @safe
    async def filter_options(callback: CallbackQuery) -> None:
        chat = await chat_of(callback.message.chat.id)
        await show(callback, await service.filter_options(chat, callback.data.split(":")[1]))

    @router.callback_query(F.data.startswith("fs:"))
    @safe
    async def filter_set(callback: CallbackQuery) -> None:
        chat = await chat_of(callback.message.chat.id)
        _, name, value = callback.data.split(":", 2)
        await service.set_filter(chat, name, value)
        await show(callback, await service.filter_menu(chat))

    # --- выбор региона: для фильтра ленты (f) и мой регион в кабинете (s) ---

    @router.callback_query(F.data.startswith("rd:"))
    @safe
    async def region_districts(callback: CallbackQuery) -> None:
        parts = callback.data.split(":")
        regions = await service.regions_list()
        if len(parts) == 2:
            await show(callback, Screen(*views.districts(regions, parts[1])))
        else:
            await show(callback, Screen(*views.district_regions(regions, parts[1], int(parts[2]))))

    @router.callback_query(F.data.startswith("rr:"))
    @safe
    async def region_chosen(callback: CallbackQuery) -> None:
        _, ctx, code = callback.data.split(":")
        chat = await chat_of(callback.message.chat.id)
        if ctx == "f":
            await service.set_filter(chat, "region", code)
            await show(callback, await service.filter_menu(chat))
            return
        if not await service.set_region(chat, None if code == "-" else code):
            await callback.message.answer(texts.NEED_CABINET)
            return
        name = await service.region_name(code) if code != "-" else "по умолчанию"
        await show(callback, await service.settings_screen(chat))
        await callback.message.answer(texts.REGION_SAVED.format(name=texts.esc(name)), reply_markup=menu())

    # --- Запросы жителей ---

    @router.callback_query(F.data.startswith("q:"))
    @safe
    async def queries_view(callback: CallbackQuery) -> None:
        _, scope, period, sphere = callback.data.split(":")
        chat = await chat_of(callback.message.chat.id)
        await show(callback, await service.queries_screen(chat, scope, period, sphere))

    @router.callback_query(F.data.startswith("qo:"))
    @safe
    async def query_open(callback: CallbackQuery) -> None:
        _, scope, query_id = callback.data.split(":")
        chat = await chat_of(callback.message.chat.id)
        await send(callback.message, await service.query(chat, int(query_id), scope))

    # --- Источники ---

    @router.callback_query(F.data.startswith("s:h:"))
    @safe
    async def source_toggle(callback: CallbackQuery) -> None:
        chat = await chat_of(callback.message.chat.id)
        if not await service.toggle_source(chat, int(callback.data.split(":")[2])):
            await callback.message.answer(texts.NEED_CABINET)
            return
        await show(callback, await service.sources_screen(chat))

    # --- Настройки ---

    @router.callback_query(F.data == "set:show")
    @safe
    async def settings_show(callback: CallbackQuery) -> None:
        await show(callback, await service.settings_screen(await chat_of(callback.message.chat.id)))

    @router.callback_query(F.data.startswith("alerts:"))
    @safe
    async def toggle_alerts(callback: CallbackQuery) -> None:
        chat = await chat_of(callback.message.chat.id)
        await store.set_alerts(chat.chat_id, callback.data == "alerts:on")
        await show(callback, await service.settings_screen(await store.get(chat.chat_id)))

    @router.callback_query(F.data.startswith("digest:"))
    @safe
    async def digest_hour(callback: CallbackQuery) -> None:
        chat = await chat_of(callback.message.chat.id)
        value = callback.data.split(":", 1)[1]
        await store.set_digest_hour(chat.chat_id, None if value == "off" else int(value))
        await show(callback, await service.settings_screen(await store.get(chat.chat_id)))

    @router.callback_query(F.data == "unlink")
    @safe
    async def unlink(callback: CallbackQuery) -> None:
        await store.unlink(callback.message.chat.id)
        service.forget_history(callback.message.chat.id)
        await show(callback, await service.settings_screen(await store.get(callback.message.chat.id)))
        await callback.message.answer(texts.UNLINKED, reply_markup=menu())

    # --- текст: слова поиска или вопрос ассистенту ---

    @router.message(F.text & ~F.text.startswith("/"))
    async def text(message: Message) -> None:
        chat = await chat_of(message.chat.id)
        if chat.chat_id in service.searching:
            service.searching.discard(chat.chat_id)
            try:
                await send(message, await service.search(chat, message.text))
            except ApiError as exc:
                await message.answer(texts.esc(exc.message), reply_markup=menu())
            return
        wait = await message.answer(texts.WAIT_ANSWER)
        await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)

        async def on_status(status: str) -> None:
            # «Ищу в интернете: ...»
            try:
                await wait.edit_text(texts.esc(status))
            except TelegramBadRequest:
                pass

        try:
            parts = await service.answer(chat, message.text.strip(), on_status)
        except ApiError as exc:
            parts = [texts.esc(exc.message)]
        await _delete(wait)
        await send_parts(message, parts)

    @router.message()
    async def other(message: Message) -> None:
        text_ = texts.HELP if (message.text or "").startswith("/") else texts.ONLY_TEXT
        await message.answer(text_, reply_markup=menu())

    return router

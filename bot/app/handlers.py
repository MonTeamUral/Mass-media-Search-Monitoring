"""Обработчики Telegram: /start с ключом из кабинета, кнопки меню, настройки и вопросы ассистенту."""

import logging

from aiogram import F, Router
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

from app import texts
from app.api import ApiError, Unauthorized
from app.service import Service
from app.store import Chat

logger = logging.getLogger(__name__)

DIGEST_HOURS = (8, 9, 10)
CHECK = "✓ "


def menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=texts.BTN_DIGEST), KeyboardButton(text=texts.BTN_IMPORTANT)],
            [KeyboardButton(text=texts.BTN_QUERIES), KeyboardButton(text=texts.BTN_SETTINGS)],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Напишите вопрос или нажмите кнопку",
    )


def settings_keyboard(chat: Chat) -> InlineKeyboardMarkup:
    alerts = InlineKeyboardButton(
        text=(CHECK + "Важные новости сразу" if chat.alerts else "Присылать важные новости сразу"),
        callback_data="alerts:off" if chat.alerts else "alerts:on",
    )
    hours = [
        InlineKeyboardButton(text=(CHECK if chat.digest_hour == hour else "") + f"{hour}:00", callback_data=f"digest:{hour}")
        for hour in DIGEST_HOURS
    ]
    hours.append(InlineKeyboardButton(text=(CHECK if chat.digest_hour is None else "") + "Без сводки",
                                      callback_data="digest:off"))
    rows = [[alerts], hours]
    if chat.connected:
        rows.append([InlineKeyboardButton(text="Отключить от кабинета", callback_data="unlink")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def reply(message: Message, parts: list[str]) -> None:
    for part in parts:
        await message.answer(part, reply_markup=menu())


def build_router(service: Service) -> Router:
    router = Router()
    store = service.store

    @router.message(CommandStart())
    async def start(message: Message, command: CommandObject) -> None:
        chat = await store.ensure(message.chat.id)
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

    @router.message(F.text == texts.BTN_DIGEST)
    @router.message(Command("digest"))
    async def digest(message: Message) -> None:
        chat = await store.ensure(message.chat.id)
        wait = await message.answer(texts.WAIT_DIGEST)
        await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
        try:
            parts = await service.digest(chat)
        except ApiError as exc:
            parts = [texts.esc(exc.message)]
        await _delete(wait)
        await reply(message, parts)

    @router.message(F.text == texts.BTN_IMPORTANT)
    @router.message(Command("important"))
    async def important(message: Message) -> None:
        chat = await store.ensure(message.chat.id)
        try:
            parts = await service.important(chat)
        except ApiError as exc:
            parts = [texts.esc(exc.message)]
        await reply(message, parts)

    @router.message(F.text == texts.BTN_QUERIES)
    @router.message(Command("queries"))
    async def queries(message: Message) -> None:
        chat = await store.ensure(message.chat.id)
        try:
            parts = await service.queries(chat)
        except ApiError as exc:
            parts = [texts.esc(exc.message)]
        await reply(message, parts)

    @router.message(F.text == texts.BTN_SETTINGS)
    @router.message(Command("settings"))
    async def settings(message: Message) -> None:
        chat = await store.ensure(message.chat.id)
        await message.answer(await service.settings_text(chat), reply_markup=settings_keyboard(chat))

    @router.callback_query(F.data.startswith("alerts:"))
    async def toggle_alerts(callback: CallbackQuery) -> None:
        await store.ensure(callback.message.chat.id)
        await store.set_alerts(callback.message.chat.id, callback.data == "alerts:on")
        await _refresh_settings(callback, "Сохранено")

    @router.callback_query(F.data.startswith("digest:"))
    async def digest_hour(callback: CallbackQuery) -> None:
        value = callback.data.split(":", 1)[1]
        await store.ensure(callback.message.chat.id)
        await store.set_digest_hour(callback.message.chat.id, None if value == "off" else int(value))
        await _refresh_settings(callback, "Сохранено")

    @router.callback_query(F.data == "unlink")
    async def unlink(callback: CallbackQuery) -> None:
        await store.unlink(callback.message.chat.id)
        service.forget_history(callback.message.chat.id)
        await _refresh_settings(callback, "Отключено")
        await callback.message.answer(texts.UNLINKED, reply_markup=menu())

    async def _refresh_settings(callback: CallbackQuery, note: str) -> None:
        chat = await store.get(callback.message.chat.id)
        try:
            await callback.message.edit_text(await service.settings_text(chat), reply_markup=settings_keyboard(chat))
        except TelegramBadRequest:
            # текст не изменился (нажали ту же кнопку) – Telegram отвечает ошибкой, это не страшно
            pass
        await callback.answer(note)

    @router.message(F.text & ~F.text.startswith("/"))
    async def question(message: Message) -> None:
        chat = await store.ensure(message.chat.id)
        wait = await message.answer(texts.WAIT_ANSWER)
        await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)

        async def on_status(text: str) -> None:
            # «Ищу в интернете: ...»
            try:
                await wait.edit_text(texts.esc(text))
            except TelegramBadRequest:
                pass

        try:
            parts = await service.answer(chat, message.text.strip(), on_status)
        except ApiError as exc:
            parts = [texts.esc(exc.message)]
        await _delete(wait)
        await reply(message, parts)

    @router.message()
    async def other(message: Message) -> None:
        text = texts.HELP if (message.text or "").startswith("/") else texts.ONLY_TEXT
        await message.answer(text, reply_markup=menu())

    return router


async def _delete(message: Message) -> None:
    try:
        await message.delete()
    except TelegramBadRequest:
        pass

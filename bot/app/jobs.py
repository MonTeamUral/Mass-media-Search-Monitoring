"""Рассылки: важные новости сразу и утренняя сводка. Отправку передает main.py (send), здесь Telegram не нужен."""

import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

from aiogram.types import InlineKeyboardMarkup

from app import texts, views
from app.api import ApiError
from app.service import Service
from app.store import Chat

logger = logging.getLogger(__name__)

# отправить текст в чат с кнопками под ним (None – меню); ChatGone – пользователь заблокировал бота
Send = Callable[[int, str, InlineKeyboardMarkup | None], Awaitable[None]]
ALERTS_CANDIDATES = 30


class ChatGone(Exception):
    pass


async def check_alerts(service: Service, send: Send) -> int:
    """Важные новости всем, кто их включил: днем, не больше alerts_per_check за раз. Возвращает, сколько отправлено."""
    settings = service.settings
    if not settings.alerts_from_hour <= service.now().hour < settings.alerts_to_hour:
        return 0
    sent = 0
    for chat in await service.store.alert_chats():
        try:
            sent += await alerts_for(service, chat, send)
        except ChatGone:
            await service.store.forget(chat.chat_id)
        except ApiError as exc:
            logger.warning("Важные новости для чата %s: %s", chat.chat_id, exc.message)
            if exc.status == 0:
                # система не отвечает: остальные чаты тоже не получат, попробуем в следующий раз
                break
    return sent


async def alerts_for(service: Service, chat: Chat, send: Send) -> int:
    settings = service.settings
    today = service.today()
    # вчерашние тоже: статью, вышедшую поздно вечером, ai-worker мог разметить уже после полуночи
    params = service.period(today - timedelta(days=1), today) | {
        "min_score": settings.alerts_min_score, "sort": "important", "limit": ALERTS_CANDIDATES}
    page, notice = await service.with_token(chat, lambda token: service.api.news(token, **params))
    items = page["items"]
    ids = [item["id"] for item in items]
    if notice:
        await send(chat.chat_id, notice, None)
    if chat.alerts_checked_at is None:
        # новый подписчик или новый регион: уже вышедшие новости не присылаем
        await service.store.mark_sent(chat.chat_id, ids)
        await service.store.mark_checked(chat.chat_id)
        return 0
    already = await service.store.sent_ids(chat.chat_id, ids) if ids else set()
    fresh = [item for item in items if item["id"] not in already]
    shown = fresh[:settings.alerts_per_check]
    regions = await service.regions()
    for item in shown:
        await send(chat.chat_id, texts.alert(item, regions, service.tz, today, settings.cabinet_url),
                   views.alert_keyboard(item))
        await service.store.mark_sent(chat.chat_id, [item["id"]])
    rest = fresh[settings.alerts_per_check:]
    if rest:
        await send(chat.chat_id, texts.more_alerts(len(rest)), None)
        await service.store.mark_sent(chat.chat_id, [item["id"] for item in rest])
    await service.store.mark_checked(chat.chat_id)
    return len(shown)


async def send_digests(service: Service, send: Send) -> int:
    """Утренняя сводка тем, у кого настал выбранный час и кто ее сегодня еще не получал."""
    now = service.now()
    done = 0
    for chat in await service.store.digest_due(now.hour, now.date()):
        try:
            if await service.key_valid(chat):
                for text in await service.digest(chat, morning=True):
                    await send(chat.chat_id, text, None)
            else:
                # сводка ИИ – только после подключения к кабинету; без него утром приходит «Главное»
                screen = await service.home(chat)
                await send(chat.chat_id, screen.text, screen.markup)
        except ChatGone:
            await service.store.forget(chat.chat_id)
            continue
        except ApiError as exc:
            logger.warning("Утренняя сводка для чата %s: %s", chat.chat_id, exc.message)
            continue
        await service.store.mark_digest(chat.chat_id, now.date())
        done += 1
    return done

"""Telegram-бот системы мониторинга (#31). Данные – через REST API, свое состояние – в таблицах telegram_*."""

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramForbiddenError
from aiogram.types import BotCommand

from app import jobs
from app.api import Api
from app.config import Settings
from app.handlers import build_router, menu
from app.service import Service
from app.store import Store

logger = logging.getLogger("bot")

COMMANDS = [
    BotCommand(command="home", description="Главное за сегодня"),
    BotCommand(command="news", description="Новости с фильтрами"),
    BotCommand(command="search", description="Поиск по словам"),
    BotCommand(command="digest", description="Сводка ИИ за сегодня"),
    BotCommand(command="important", description="Важное сегодня"),
    BotCommand(command="queries", description="Что ищут жители"),
    BotCommand(command="sources", description="Источники"),
    BotCommand(command="settings", description="Мой регион и рассылки"),
    BotCommand(command="help", description="Что умеет бот"),
]
DIGEST_CHECK_SEC = 60
CLEANUP_SEC = 24 * 3600


def make_sender(bot: Bot) -> jobs.Send:
    async def send(chat_id: int, text: str, markup=None) -> None:
        try:
            await bot.send_message(chat_id, text, reply_markup=markup or menu())
        except TelegramForbiddenError as exc:
            raise jobs.ChatGone() from exc
    return send


async def every(seconds: int, name: str, job) -> None:
    while True:
        try:
            await job()
        except Exception:
            logger.exception("%s: ошибка, попробую в следующий раз", name)
        await asyncio.sleep(seconds)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings()
    if not settings.telegram_bot_token.strip():
        # контейнер не перезапускается по кругу: ждет, пока токен впишут в .env и пересоздадут сервис
        logger.warning("TELEGRAM_BOT_TOKEN не задан: бот не запущен. Создайте бота в @BotFather и впишите токен в .env")
        await asyncio.Event().wait()

    session = AiohttpSession(proxy=settings.telegram_proxy) if settings.telegram_proxy else None
    bot = Bot(settings.telegram_bot_token.strip(), session=session,
              default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
    store = await Store.connect(settings.database_url)
    api = Api(settings.api_url, settings.api_timeout)
    service = Service(api, store, settings)

    me = await bot.get_me()
    logger.info("Бот @%s запущен, API %s, часовой пояс %s", me.username, settings.api_url, settings.bot_timezone)
    await bot.set_my_commands(COMMANDS)

    send = make_sender(bot)
    tasks = [
        asyncio.create_task(every(settings.alerts_interval_sec, "Важные новости",
                                  lambda: jobs.check_alerts(service, send))),
        asyncio.create_task(every(DIGEST_CHECK_SEC, "Утренняя сводка", lambda: jobs.send_digests(service, send))),
        asyncio.create_task(every(CLEANUP_SEC, "Очистка", lambda: store.cleanup_sent(settings.sent_keep_days))),
    ]
    dispatcher = Dispatcher()
    dispatcher.include_router(build_router(service))
    try:
        await dispatcher.start_polling(bot)
    finally:
        for task in tasks:
            task.cancel()
        await api.aclose()
        await store.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.db import DbSession
from app.deps import get_current_user
from app.errors import responses
from app.models import News, Source
from app.config import settings
from app.schemas import Health, NewsByStatus, Stats, TelegramBot

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health", response_model=Health, summary="Сервис жив")
async def health():
    return Health()


@router.get(
    "/telegram",
    response_model=TelegramBot,
    summary="Telegram-бот",
    description="Адрес бота для кнопки «Подключить Telegram» в кабинете. Бот подключается ключом доступа "
    "из /api/tokens: кабинет открывает t.me/<адрес>?start=<ключ>.",
)
async def telegram_bot():
    return TelegramBot(username=settings.telegram_bot_username.strip().lstrip("@") or None)


# Пользователь в функции не нужен, но эндпоинт закрыт токеном: зависимость в dependencies
# выполняется (без токена — 401), а её результат в функцию не передаётся.
@router.get(
    "/stats",
    response_model=Stats,
    summary="Состояние базы новостей",
    dependencies=[Depends(get_current_user)],
    responses=responses(401),
)
async def get_stats(db: DbSession):
    # SELECT status, count(*) FROM news GROUP BY status  ->  {"new": 10, "indexed": 250, ...}
    rows = (await db.execute(select(News.status, func.count()).group_by(News.status))).all()
    by_status = {status: count for status, count in rows}

    # SELECT max(collected_at), max(indexed_at) FROM news  ->  None, если новостей нет
    last_collected_at, last_indexed_at = (
        await db.execute(select(func.max(News.collected_at), func.max(News.indexed_at)))
    ).one()

    # SELECT count(*) FROM sources WHERE enabled
    sources_enabled = await db.scalar(
        select(func.count()).select_from(Source).where(Source.enabled.is_(True))
    )

    return Stats(
        news_total=sum(by_status.values()),
        news_by_status=NewsByStatus(**by_status),  # статусов нет в базе — останутся нули
        sources_enabled=sources_enabled or 0,
        last_collected_at=last_collected_at,
        last_indexed_at=last_indexed_at,
    )

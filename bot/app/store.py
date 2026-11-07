"""Своя таблица бота в общей базе (db/migrations/20261108000002_telegram_bot.sql): чаты и отправленные новости."""

import json
from dataclasses import dataclass
from datetime import date, datetime

import asyncpg


@dataclass
class Chat:
    chat_id: int
    api_token: str | None = None
    user_id: int | None = None
    alerts: bool = True
    digest_hour: int | None = 9
    last_digest_on: date | None = None
    alerts_checked_at: datetime | None = None

    @property
    def connected(self) -> bool:
        return self.api_token is not None


COLUMNS = "chat_id, api_token, user_id, alerts, digest_hour, last_digest_on, alerts_checked_at"


class Store:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    @classmethod
    async def connect(cls, dsn: str) -> "Store":
        return cls(await asyncpg.create_pool(dsn, min_size=1, max_size=4))

    async def close(self) -> None:
        await self._pool.close()

    async def get(self, chat_id: int) -> Chat | None:
        row = await self._pool.fetchrow(f"SELECT {COLUMNS} FROM telegram_chats WHERE chat_id = $1", chat_id)
        return Chat(**dict(row)) if row else None

    async def ensure(self, chat_id: int) -> Chat:
        """Чат из базы; нового подписчика – завести с настройками по умолчанию."""
        await self._pool.execute("INSERT INTO telegram_chats (chat_id) VALUES ($1) ON CONFLICT DO NOTHING", chat_id)
        return await self.get(chat_id)

    async def link(self, chat_id: int, token: str, user_id: int) -> None:
        """Подключить к кабинету. Регион мог смениться, поэтому важные новости начинают считаться заново."""
        await self._pool.execute(
            """
            INSERT INTO telegram_chats (chat_id, api_token, user_id) VALUES ($1, $2, $3)
            ON CONFLICT (chat_id) DO UPDATE
            SET api_token = $2, user_id = $3, alerts_checked_at = NULL, updated_at = now()
            """,
            chat_id, token, user_id,
        )

    async def unlink(self, chat_id: int) -> None:
        await self._pool.execute(
            "UPDATE telegram_chats SET api_token = NULL, user_id = NULL, alerts_checked_at = NULL, updated_at = now() "
            "WHERE chat_id = $1",
            chat_id,
        )

    async def set_alerts(self, chat_id: int, on: bool) -> None:
        # включенные заново важные новости не присылают все, что вышло, пока они были выключены
        await self._pool.execute(
            "UPDATE telegram_chats SET alerts = $2, alerts_checked_at = NULL, updated_at = now() WHERE chat_id = $1",
            chat_id, on,
        )

    async def set_digest_hour(self, chat_id: int, hour: int | None) -> None:
        await self._pool.execute(
            "UPDATE telegram_chats SET digest_hour = $2, updated_at = now() WHERE chat_id = $1", chat_id, hour
        )

    async def alert_chats(self) -> list[Chat]:
        rows = await self._pool.fetch(f"SELECT {COLUMNS} FROM telegram_chats WHERE alerts ORDER BY chat_id")
        return [Chat(**dict(row)) for row in rows]

    async def digest_due(self, hour: int, today: date) -> list[Chat]:
        """Чаты, которым пора утренняя сводка и которые сегодня ее еще не получали."""
        rows = await self._pool.fetch(
            f"""
            SELECT {COLUMNS} FROM telegram_chats
            WHERE digest_hour = $1 AND (last_digest_on IS NULL OR last_digest_on < $2)
            ORDER BY chat_id
            """,
            hour, today,
        )
        return [Chat(**dict(row)) for row in rows]

    async def mark_digest(self, chat_id: int, today: date) -> None:
        await self._pool.execute("UPDATE telegram_chats SET last_digest_on = $2 WHERE chat_id = $1", chat_id, today)

    async def mark_checked(self, chat_id: int) -> None:
        await self._pool.execute("UPDATE telegram_chats SET alerts_checked_at = now() WHERE chat_id = $1", chat_id)

    async def sent_ids(self, chat_id: int, news_ids: list[int]) -> set[int]:
        rows = await self._pool.fetch(
            "SELECT news_id FROM telegram_sent WHERE chat_id = $1 AND news_id = ANY($2::bigint[])", chat_id, news_ids
        )
        return {row["news_id"] for row in rows}

    async def mark_sent(self, chat_id: int, news_ids: list[int]) -> None:
        await self._pool.executemany(
            "INSERT INTO telegram_sent (chat_id, news_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            [(chat_id, news_id) for news_id in news_ids],
        )

    async def forget(self, chat_id: int) -> None:
        """Пользователь заблокировал бота: больше ничего ему не присылаем."""
        await self._pool.execute("DELETE FROM telegram_chats WHERE chat_id = $1", chat_id)

    async def get_feed(self, chat_id: int) -> dict:
        value = await self._pool.fetchval("SELECT feed FROM telegram_chats WHERE chat_id = $1", chat_id)
        return json.loads(value) if isinstance(value, str) else (value or {})

    async def set_feed(self, chat_id: int, feed: dict) -> None:
        await self._pool.execute("UPDATE telegram_chats SET feed = $2::jsonb WHERE chat_id = $1", chat_id,
                                 json.dumps(feed, ensure_ascii=False))

    async def cleanup_sent(self, days: int) -> None:
        await self._pool.execute("DELETE FROM telegram_sent WHERE sent_at < now() - make_interval(days => $1)", days)

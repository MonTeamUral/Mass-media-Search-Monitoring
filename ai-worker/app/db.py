from dataclasses import dataclass
from typing import TYPE_CHECKING

import asyncpg

if TYPE_CHECKING:
    from app.processor import Assessment

TRUST_LABELS = {"official": "официальный источник", "media": "СМИ", "other": "прочий источник"}


@dataclass
class NewsRow:
    id: int
    title: str
    content: str
    # статус до взятия в работу: на него новость возвращается, если обработку пришлось прервать
    previous_status: str
    source: str = ""
    # надежность источника из sources.trust: official, media или other
    source_trust: str = "media"

    @property
    def source_label(self) -> str:
        """Источник для модели: «Банк России (официальный источник)»."""
        return f"{self.source} ({TRUST_LABELS.get(self.source_trust, self.source_trust)})"


class Repository:
    """Все запросы воркера к базе. Воркер пишет в news только поля обработки."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    @classmethod
    async def connect(cls, dsn: str) -> "Repository":
        return cls(await asyncpg.create_pool(dsn, min_size=1, max_size=4))

    async def close(self) -> None:
        await self._pool.close()

    async def industries(self) -> dict[str, str]:
        rows = await self._pool.fetch("SELECT code, name FROM industries ORDER BY code")
        return {row["code"]: row["name"] for row in rows}

    async def claim(self, news_id: int, include_unsummarized: bool) -> NewsRow | None:
        """Берёт новость в работу: status = processing, attempts + 1.

        Возвращает None, если новость не найдена или уже обработана. Новость в indexed
        без выжимки или без приоритета берётся заново, только когда есть ключ GigaChat
        и модель на нее не отказывалась отвечать (тогда причина записана в last_error).
        """
        row = await self._pool.fetchrow(
            """
            UPDATE news n
            SET status = 'processing', attempts = n.attempts + 1
            FROM (SELECT id, status FROM news WHERE id = $1 FOR UPDATE) old, sources s
            WHERE n.id = old.id AND s.id = n.source_id
              AND (old.status IN ('new', 'processing', 'failed')
                   OR ($2 AND old.status = 'indexed' AND (n.summary IS NULL OR n.priority IS NULL)
                       AND n.last_error IS NULL))
            RETURNING n.id, n.title, n.content, old.status AS previous_status,
                      s.name AS source, s.trust AS source_trust
            """,
            news_id,
            include_unsummarized,
        )
        return NewsRow(**dict(row)) if row else None

    async def release(self, row: NewsRow) -> None:
        """Возвращает новость в прежний статус и не засчитывает попытку."""
        await self._pool.execute(
            """
            UPDATE news SET status = $2, attempts = greatest(attempts - 1, 0)
            WHERE id = $1 AND status = 'processing'
            """,
            row.id,
            row.previous_status,
        )

    async def mark_skipped(self, news_id: int, reason: str) -> None:
        await self._pool.execute(
            "UPDATE news SET status = 'skipped', last_error = $2 WHERE id = $1", news_id, reason
        )

    async def mark_failed(self, news_id: int, reason: str) -> None:
        await self._pool.execute(
            "UPDATE news SET status = 'failed', last_error = $2 WHERE id = $1", news_id, reason
        )

    async def save_indexed(
        self,
        news_id: int,
        summary: str | None,
        industry_codes: list[str],
        embedding: list[float],
        embedding_model: str,
        assessment: "Assessment | None",
        note: str | None = None,
    ) -> None:
        # вектор передаётся текстом вида [0.1,0.2,...]: так не нужен отдельный кодек pgvector
        await self._pool.execute(
            """
            UPDATE news
            SET summary = $2, industry_codes = $3, embedding = $4::text::vector,
                embedding_model = $5, indexed_at = now(), status = 'indexed', last_error = $11,
                priority = $6, priority_reasons = $7, priority_factors = $8,
                summary_check = $9, summary_issues = $10
            WHERE id = $1
            """,
            news_id,
            summary,
            industry_codes,
            "[" + ",".join(repr(float(value)) for value in embedding) + "]",
            embedding_model,
            assessment.priority if assessment else None,
            assessment.reasons if assessment else [],
            assessment.factors if assessment else [],
            assessment.summary_check if assessment else None,
            assessment.summary_issues if assessment else [],
            # почему у обработанной статьи нет выжимки, если модель отказалась отвечать
            note,
        )

    async def stale_ids(
        self,
        new_after_min: int,
        processing_after_min: int,
        include_unsummarized: bool,
        limit: int,
        failed_attempts: int,
    ) -> list[int]:
        """Новости, которые застряли: давно лежат в new или processing.

        Сюда же попадают обработанные без выжимки или без приоритета: так статьи, собранные до появления
        приоритета и сверки выжимок, проходят обработку заново.

        Отдельного времени взятия в работу в схеме нет, поэтому для processing
        считается от collected_at. Новости, которые воркер обрабатывает прямо сейчас,
        отсекаются в main.py.
        """
        rows = await self._pool.fetch(
            """
            SELECT id FROM news
            WHERE (status = 'new' AND collected_at < now() - make_interval(mins => $1))
               OR (status = 'processing' AND collected_at < now() - make_interval(mins => $2))
               OR ($3 AND status = 'indexed' AND (summary IS NULL OR priority IS NULL) AND last_error IS NULL)
               -- неудачные пробуются еще раз: таймаут шлюза проходит сам. Статьи, на которые модель
               -- не отвечает (политика, война), после failed_attempts попыток больше не тратят запросы
               OR (status = 'failed' AND attempts < $5)
            ORDER BY published_at DESC
            LIMIT $4
            """,
            new_after_min,
            processing_after_min,
            include_unsummarized,
            limit,
            failed_attempts,
        )
        return [row["id"] for row in rows]

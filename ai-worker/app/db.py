import json
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

import asyncpg

if TYPE_CHECKING:
    from app.processor import Assessment
    from app.search import QueryLabel, QueryRow, Sphere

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
    # регион источника (sources.region_code); None – всероссийский
    source_region: str | None = None
    published_at: datetime | None = None
    # издание источника (sources.publisher): по разным изданиям считается резонанс
    publisher: str = ""

    @property
    def source_label(self) -> str:
        """Источник для модели: «Банк России (официальный источник)»."""
        return f"{self.source} ({TRUST_LABELS.get(self.source_trust, self.source_trust)})"


def vector_text(embedding: list[float]) -> str:
    """Вектор текстом вида [0.1,0.2,...]: так не нужен отдельный кодек pgvector."""
    return "[" + ",".join(repr(float(value)) for value in embedding) + "]"


# Одно событие у разных изданий: близость векторов EmbeddingsGigaR от 0,88 (на данных VM 12 ноября пересказы
# одной новости 0,88–0,99, разные события 0,55–0,73), публикации в пределах двух суток. Соседи берутся из
# ближайших по индексу HNSW, потом отсекаются по близости и дате
SAME_EVENT_DISTANCE = 0.12
SAME_EVENT_DAYS = 2
SAME_EVENT_CANDIDATES = 100


async def nearest_by_index(conn: asyncpg.Connection) -> None:
    """Ближайшие векторы – по индексу HNSW. На 13 тысячах статей планировщик выбирал полный перебор: 186 мс
    на запрос вместо 23 мс с индексом, соседи те же."""
    await conn.execute(f"SET LOCAL hnsw.ef_search = {SAME_EVENT_CANDIDATES}")
    await conn.execute("SET LOCAL enable_seqscan = off")


class Repository:
    """Все запросы воркера к базе. Воркер пишет в news только поля обработки и темы статей."""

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

    async def regions(self) -> dict[str, str]:
        rows = await self._pool.fetch("SELECT code, name FROM regions ORDER BY code")
        return {row["code"]: row["name"] for row in rows}

    async def claim(self, news_id: int, include_unsummarized: bool, version: int = 0) -> NewsRow | None:
        """Берёт новость в работу: status = processing, attempts + 1.

        Возвращает None, если новость не найдена или уже обработана. Новость в indexed без выжимки, без
        приоритета или размеченная старой версией вопросов (annotation_version < version) берётся заново,
        только когда есть модель и она на статью не отказывалась отвечать (тогда причина записана в last_error).
        """
        row = await self._pool.fetchrow(
            """
            UPDATE news n
            SET status = 'processing', attempts = n.attempts + 1
            FROM (SELECT id, status FROM news WHERE id = $1 FOR UPDATE) old, sources s
            WHERE n.id = old.id AND s.id = n.source_id
              AND (old.status IN ('new', 'processing', 'failed')
                   OR ($2 AND old.status = 'indexed'
                       AND (n.summary IS NULL OR n.priority IS NULL OR n.annotation_version < $3)
                       AND n.last_error IS NULL))
            RETURNING n.id, n.title, n.content, old.status AS previous_status,
                      s.name AS source, s.trust AS source_trust, s.region_code AS source_region,
                      n.published_at, coalesce(s.publisher, '') AS publisher
            """,
            news_id,
            include_unsummarized,
            version,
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
        regions: list[str],
        note: str | None = None,
        coverage: int | None = None,
    ) -> None:
        """Результат обработки и темы статьи, одной транзакцией."""
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """
                UPDATE news
                SET summary = $2, industry_codes = $3, embedding = $4::text::halfvec,
                    embedding_model = $5, indexed_at = now(), status = 'indexed', last_error = $11,
                    priority = $6, priority_reasons = $7, priority_factors = $8,
                    summary_check = $9, summary_issues = $10, regions = $12, abroad = $13,
                    priority_score = $14, priority_score_local = $15, priority_answers = $16::jsonb,
                    annotation_version = coalesce($17, annotation_version), coverage = coalesce($18, coverage),
                    priority_raw = $19, priority_raw_local = $20, priority_estimated = $21
                WHERE id = $1
                """,
                news_id,
                summary,
                industry_codes,
                vector_text(embedding),
                embedding_model,
                assessment.priority if assessment else None,
                assessment.reasons if assessment else [],
                assessment.factors if assessment else [],
                assessment.summary_check if assessment else None,
                assessment.summary_issues if assessment else [],
                # почему у обработанной статьи нет выжимки, если модель отказалась отвечать
                note,
                regions,
                assessment.abroad if assessment else None,
                assessment.score if assessment else None,
                assessment.score_local if assessment else None,
                json.dumps(assessment.answers, ensure_ascii=False) if assessment else None,
                assessment.version if assessment else None,
                coverage,
                assessment.raw if assessment else None,
                assessment.raw_local if assessment else None,
                assessment.estimated if assessment else False,
            )
            if assessment is not None:
                await conn.execute("DELETE FROM news_topics WHERE news_id = $1", news_id)
                await conn.executemany(
                    "INSERT INTO news_topics (news_id, topic_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                    [(news_id, topic_id) for topic_id in assessment.topic_ids],
                )

    async def topic_by_name(self, name: str) -> int | None:
        return await self._pool.fetchval("SELECT id FROM topics WHERE name = $1", name)

    async def nearest_topic(self, embedding: list[float]) -> tuple[int, str, float] | None:
        """Ближайшая по смыслу тема: id, название и косинусная близость."""
        row = await self._pool.fetchrow(
            """
            SELECT id, name, 1 - (embedding <=> $1::text::halfvec) AS similarity
            FROM topics WHERE embedding IS NOT NULL
            ORDER BY embedding <=> $1::text::halfvec
            LIMIT 1
            """,
            vector_text(embedding),
        )
        return (row["id"], row["name"], float(row["similarity"])) if row else None

    async def add_topic(self, name: str, embedding: list[float]) -> int:
        return await self._pool.fetchval(
            """
            INSERT INTO topics (name, embedding) VALUES ($1, $2::text::halfvec)
            ON CONFLICT (name) DO UPDATE SET name = excluded.name
            RETURNING id
            """,
            name,
            vector_text(embedding),
        )

    async def stale_ids(
        self,
        new_after_min: int,
        processing_after_min: int,
        include_unsummarized: bool,
        limit: int,
        failed_attempts: int,
        version: int = 0,
        reannotate_days: int = 0,
    ) -> list[int]:
        """Новости, которые застряли: давно лежат в new или processing.

        Сюда же попадают обработанные без выжимки или без приоритета: так статьи, собранные до появления
        приоритета и сверки выжимок, проходят обработку заново. И статьи за последние reannotate_days дней,
        размеченные старой версией вопросов (annotation_version < version): старше не переразмечаются,
        чтобы не тратить токены на архив.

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
               OR ($3 AND status = 'indexed' AND annotation_version < $6 AND last_error IS NULL
                   AND published_at > now() - make_interval(days => $7))
            ORDER BY published_at DESC
            LIMIT $4
            """,
            new_after_min,
            processing_after_min,
            include_unsummarized,
            limit,
            failed_attempts,
            version,
            reannotate_days,
        )
        return [row["id"] for row in rows]

    # --- резонанс и шкала важности (app/rescale.py) ---

    async def event_neighbors(self, news_id: int, published_at: datetime, embedding: list[float] | None,
                              publisher: str) -> tuple[int, list[int]]:
        """Резонанс статьи и ее соседи по событию: (число разных изданий вместе с ее собственным, id соседей).

        embedding None – вектор статьи уже в базе, берется оттуда.
        """
        vector = "coalesce($1::text::halfvec, (SELECT embedding FROM news WHERE id = $3))"
        async with self._pool.acquire() as conn, conn.transaction():
            await nearest_by_index(conn)
            rows = await conn.fetch(
                f"""
                SELECT near.id, coalesce(s.publisher, '') AS publisher
                FROM (
                    SELECT id, source_id, published_at, embedding <=> {vector} AS distance
                    FROM news WHERE embedding IS NOT NULL
                    ORDER BY embedding <=> {vector}
                    LIMIT {SAME_EVENT_CANDIDATES}
                ) near
                JOIN sources s ON s.id = near.source_id
                WHERE near.distance < $2 AND near.id <> $3
                  AND near.published_at BETWEEN $4::timestamptz - make_interval(days => $5)
                                         AND $4::timestamptz + make_interval(days => $5)
                """,
                vector_text(embedding) if embedding is not None else None,
                SAME_EVENT_DISTANCE,
                news_id,
                published_at,
                SAME_EVENT_DAYS,
            )
        publishers = {row["publisher"] for row in rows if row["publisher"] != publisher}
        return 1 + len(publishers), [row["id"] for row in rows]

    async def raise_coverage(self, ids: list[int], coverage: int) -> None:
        """У соседей по событию резонанс не меньше, чем у новой статьи: событие то же."""
        if ids:
            await self._pool.execute(
                "UPDATE news SET coverage = greatest(coalesce(coverage, 1), $2) WHERE id = ANY($1::bigint[])",
                ids,
                coverage,
            )

    async def without_coverage(self, days: int, limit: int) -> list[asyncpg.Record]:
        """Статьи последних days дней с вектором, но без посчитанного резонанса: обработанные до его появления."""
        return await self._pool.fetch(
            """
            SELECT n.id, n.published_at, coalesce(s.publisher, '') AS publisher
            FROM news n JOIN sources s ON s.id = n.source_id
            WHERE n.coverage IS NULL AND n.embedding IS NOT NULL
              AND n.published_at > now() - make_interval(days => $1)
            ORDER BY n.published_at DESC
            LIMIT $2
            """,
            days,
            limit,
        )

    async def set_coverage(self, news_id: int, coverage: int) -> None:
        await self._pool.execute(
            "UPDATE news SET coverage = greatest(coalesce(coverage, 1), $2) WHERE id = $1", news_id, coverage
        )

    async def without_answers(self, days: int, limit: int) -> list[int]:
        """Обработанные статьи последних days дней с вектором, но без ответов модели: она отказалась отвечать
        (война и политика) или обращения к ней были на паузе."""
        rows = await self._pool.fetch(
            """
            SELECT id FROM news
            WHERE status = 'indexed' AND priority_answers IS NULL AND embedding IS NOT NULL
              AND published_at > now() - make_interval(days => $1)
            ORDER BY published_at DESC
            LIMIT $2
            """,
            days,
            limit,
        )
        return [row["id"] for row in rows]

    async def answered_neighbors(self, news_id: int, limit: int) -> list[tuple[dict, float]]:
        """Ответы модели у ближайших по смыслу статей, которые она разметила сама, и близость к ним."""
        async with self._pool.acquire() as conn, conn.transaction():
            await nearest_by_index(conn)
            rows = await conn.fetch(
                """
                SELECT priority_answers, 1 - (embedding <=> (SELECT embedding FROM news WHERE id = $1)) AS similarity
                FROM news
                WHERE embedding IS NOT NULL AND priority_answers IS NOT NULL AND NOT priority_estimated
                ORDER BY embedding <=> (SELECT embedding FROM news WHERE id = $1)
                LIMIT $2
                """,
                news_id,
                limit,
            )
        return [(json.loads(row["priority_answers"]), float(row["similarity"])) for row in rows]

    async def save_estimated(self, news_id: int, answers: dict) -> None:
        """Ответы, взятые у похожих статей; баллы по ним ставит пересчет шкалы."""
        await self._pool.execute(
            """
            UPDATE news SET priority_answers = $2::jsonb, priority_estimated = true,
                            abroad = coalesce(abroad, $3)
            WHERE id = $1 AND priority_answers IS NULL
            """,
            news_id,
            json.dumps(answers, ensure_ascii=False),
            answers.get("abroad"),
        )

    async def scale_rows(self, days: int) -> list[asyncpg.Record]:
        """Статьи последних days дней с ответами: по ним считается шкала, им же пересчитываются баллы."""
        return await self._pool.fetch(
            """
            SELECT n.id, n.priority_answers, coalesce(n.coverage, 1) AS coverage, n.regions,
                   n.priority_estimated, n.priority_score, n.priority_score_local, n.priority_factors,
                   s.trust AS source_trust
            FROM news n JOIN sources s ON s.id = n.source_id
            WHERE n.priority_answers IS NOT NULL AND n.status = 'indexed'
              AND n.published_at > now() - make_interval(days => $1)
            """,
            days,
        )

    async def save_scores(self, rows: list[tuple]) -> None:
        """(id, priority, score, score_local, factors, raw, raw_local) для пачки статей."""
        await self._pool.executemany(
            """
            UPDATE news SET priority = $2, priority_score = $3, priority_score_local = $4, priority_factors = $5,
                            priority_raw = $6, priority_raw_local = $7
            WHERE id = $1
            """,
            rows,
        )

    async def load_scale(self) -> tuple[list[float], list[float]] | None:
        row = await self._pool.fetchrow("SELECT general, local FROM priority_scale WHERE id = 1")
        return (list(row["general"]), list(row["local"])) if row else None

    async def save_scale(self, general: tuple[float, ...], local: tuple[float, ...], articles: int) -> None:
        await self._pool.execute(
            """
            INSERT INTO priority_scale (id, general, local, articles, computed_at) VALUES (1, $1, $2, $3, now())
            ON CONFLICT (id) DO UPDATE
            SET general = excluded.general, local = excluded.local, articles = excluded.articles,
                computed_at = excluded.computed_at
            """,
            list(general),
            list(local),
            articles,
        )

    # --- пересчет без модели (app/backfill.py) ---

    async def backfill_batch(self, after_id: int, limit: int) -> list[asyncpg.Record]:
        """Статьи по порядку id: текст для справочника мест, регион и надежность источника, прошлая разметка."""
        return await self._pool.fetch(
            """
            SELECT n.id, n.title, n.content, n.status, n.annotation_version, n.priority_factors,
                   n.priority_answers, n.regions, s.region_code AS source_region, s.trust AS source_trust,
                   n.coverage, n.priority_estimated
            FROM news n JOIN sources s ON s.id = n.source_id
            WHERE n.id > $1
            ORDER BY n.id
            LIMIT $2
            """,
            after_id,
            limit,
        )

    async def save_backfill(self, rows: list[tuple]) -> None:
        """(id, regions, priority, factors, score, score_local, answers) для пачки статей."""
        await self._pool.executemany(
            """
            UPDATE news
            SET regions = $2, priority = coalesce($3, priority), priority_factors = coalesce($4, priority_factors),
                priority_score = $5, priority_score_local = $6, priority_answers = coalesce($7::jsonb, priority_answers)
            WHERE id = $1
            """,
            rows,
        )

    # --- поисковые запросы жителей (app/search.py) ---

    async def search_spheres(self) -> list["Sphere"]:
        from app.search import Sphere

        rows = await self._pool.fetch("SELECT id, name, hint FROM search_spheres ORDER BY position, id")
        return [Sphere(row["id"], row["name"], row["hint"]) for row in rows]

    async def search_queries_to_annotate(self, version: int, max_attempts: int, limit: int) -> list["QueryRow"]:
        """Неразмеченные или размеченные старой версией запросы, сначала свежие.

        Запросы со словами-фильтрами не берутся: кабинет скрывает их при чтении. Слово или фраза фильтра
        совпадает с целыми словами запроса, текст и фильтры хранятся в одном виде (строчные, ё как е).
        """
        from app.search import QueryRow

        rows = await self._pool.fetch(
            r"""
            SELECT q.id, q.text, q.context FROM search_queries q
            WHERE q.annotation_version < $1 AND q.attempts < $2
              AND NOT EXISTS (
                  SELECT 1 FROM search_stoplist s
                  WHERE ' ' || q.text || ' ' LIKE
                        '% ' || replace(replace(replace(s.phrase, '\', '\\'), '%', '\%'), '_', '\_') || ' %'
              )
            ORDER BY q.last_seen_at DESC
            LIMIT $3
            """,
            version,
            max_attempts,
            limit,
        )
        return [QueryRow(row["id"], row["text"], json.loads(row["context"]) if row["context"] else []) for row in rows]

    async def save_search_label(self, query_id: int, label: "QueryLabel", embedding: list[float] | None,
                                version: int) -> None:
        await self._pool.execute(
            """
            UPDATE search_queries
            SET kind = $2, sphere_id = $3, concern = $4, summary = $5, embedding = $6::text::halfvec,
                annotation_version = $7, annotated_at = now(), last_error = NULL
            WHERE id = $1
            """,
            query_id,
            label.kind,
            label.sphere_id,
            label.concern,
            label.summary,
            vector_text(embedding) if embedding else None,
            version,
        )

    async def search_failed(self, query_ids: list[int], error: str) -> None:
        await self._pool.execute(
            "UPDATE search_queries SET attempts = attempts + 1, last_error = $2 WHERE id = ANY($1::bigint[])",
            query_ids,
            error,
        )

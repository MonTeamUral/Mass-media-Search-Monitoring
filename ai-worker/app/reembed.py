"""Векторы для всего, у чего их нет: статей, тем, поисковых запросов и задач пользователей.

Нужен после смены модели эмбеддингов (миграция 20261111000001 очищает все векторы). Модель для выжимок не
вызывается: статья получает вектор по тому же тексту, что при обработке (заголовок, выжимка, начало статьи).
Запуск: docker compose exec ai-worker python -m app.reembed
"""

import asyncio
import logging

import asyncpg

from app.config import Settings
from app.db import NewsRow, vector_text
from app.embedder import EmbeddingsClient
from app.processor import embedding_text

logger = logging.getLogger("reembed")

BATCH = 16
# Что и как пересчитывается: запрос строк без вектора (id, текст) и запись вектора
JOBS = {
    "статьи": (
        """SELECT id, title, content, coalesce(summary, '') AS summary FROM news
           WHERE embedding IS NULL AND status = 'indexed' ORDER BY id DESC""",
        "UPDATE news SET embedding = $2::text::halfvec, embedding_model = $3 WHERE id = $1",
    ),
    "темы": (
        "SELECT id, name AS text FROM topics WHERE embedding IS NULL ORDER BY id",
        "UPDATE topics SET embedding = $2::text::halfvec WHERE id = $1 AND $3 <> ''",
    ),
    "поисковые запросы": (
        """SELECT id, CASE WHEN coalesce(summary, '') <> '' THEN text || '. ' || summary ELSE text END AS text
           FROM search_queries WHERE embedding IS NULL AND annotated_at IS NOT NULL ORDER BY id""",
        "UPDATE search_queries SET embedding = $2::text::halfvec WHERE id = $1 AND $3 <> ''",
    ),
    "задачи пользователей": (
        "SELECT user_id AS id, task_text AS text FROM user_config WHERE task_text <> '' AND task_embedding IS NULL",
        "UPDATE user_config SET task_embedding = $2::text::halfvec WHERE user_id = $1 AND $3 <> ''",
    ),
}


def text_of(name: str, row) -> str:
    if name == "статьи":
        return embedding_text(NewsRow(row["id"], row["title"], row["content"], "indexed"), row["summary"])
    return row["text"]


async def run(settings: Settings) -> dict[str, int]:
    embedder = EmbeddingsClient(settings.embeddings_endpoint, settings.embeddings_model, settings.embeddings_dim,
                                settings.embeddings_key)
    conn = await asyncpg.connect(settings.database_url)
    done: dict[str, int] = {}
    try:
        for name, (select, update) in JOBS.items():
            rows = await conn.fetch(select)
            done[name] = 0
            for start in range(0, len(rows), BATCH):
                batch = rows[start:start + BATCH]
                vectors = await embedder.embed([text_of(name, row) for row in batch])
                await conn.executemany(update, [(row["id"], vector_text(vector), embedder.model)
                                                for row, vector in zip(batch, vectors)])
                done[name] += len(batch)
                if done[name] % 1600 < BATCH:
                    logger.info("%s: %s из %s", name, done[name], len(rows))
            logger.info("%s: готово, %s", name, done[name])
    finally:
        await conn.close()
        await embedder.aclose()
    return done


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(run(Settings()))

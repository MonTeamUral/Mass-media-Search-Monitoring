"""Пересчет без модели: регионы по справочнику мест и баллы приоритета 1–10 из сохраненных ответов.

Запуск: docker compose exec ai-worker python -m app.backfill

- Статьи, размеченные моделью по нынешним вопросам (есть priority_answers и версия разметки текущая):
  баллы пересчитываются из ответов. Нужно после смены весов в app/priority.py. Регионы не трогаются: их
  уже подтвердила модель.
- Статьи старой разметки «да/нет» (версия 1), которые модель не переразметит (старше reannotate_days):
  регионы по справочнику мест, баллы из примерных ответов по старым признакам (priority.answers_from_v1).
- Статьи без разметки моделью: только регионы по справочнику мест.
"""

import asyncio
import json
import logging

from app.config import Settings
from app.db import Repository
from app.llm import ANNOTATION_VERSION
from app.priority import OFFICIAL, Answers, answers_from_v1, score
from app.regions import article_regions, candidates

logger = logging.getLogger("backfill")

BATCH = 500


def recompute(row) -> tuple:
    """Новые регионы и баллы статьи: (id, regions, priority, factors, score, score_local, answers)."""
    official = row["source_trust"] == OFFICIAL
    answers_json = row["priority_answers"]
    if answers_json and row["annotation_version"] >= ANNOTATION_VERSION:
        answers = Answers.from_dict(json.loads(answers_json))
        result = score(answers, official)
        # регионы этой статьи подтвердила модель, они остаются как есть: передается None
        return (row["id"], None, result.band, result.factors, result.general, result.local, None)

    regions = article_regions(candidates(row["title"], row["content"]), None, row["source_region"])
    if row["annotation_version"] >= 1 and row["priority_factors"]:
        answers = answers_from_v1(list(row["priority_factors"]))
        result = score(answers, official)
        return (row["id"], regions, None, None, result.general, result.local,
                json.dumps({**answers.as_dict(), "from_v1": True}, ensure_ascii=False))
    return (row["id"], regions, None, None, None, None, None)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    repo = await Repository.connect(Settings().database_url)
    after_id, total = 0, 0
    try:
        while rows := await repo.backfill_batch(after_id, BATCH):
            updates = [recompute(row) for row in rows]
            # регионы, подтвержденные моделью, не перезаписываются
            await repo.save_backfill([update for update in updates if update[1] is not None])
            await repo.save_backfill_scores(
                [(news_id, band, factors, general, local)
                 for news_id, regions, band, factors, general, local, _ in updates if regions is None]
            )
            after_id = rows[-1]["id"]
            total += len(rows)
            logger.info("Пересчитано статей: %s", total)
    finally:
        await repo.close()


if __name__ == "__main__":
    asyncio.run(main())

"""Пересчет без модели: регионы по справочнику мест и баллы важности 1–10 из сохраненных ответов.

Баллы считаются по резонансу (news.coverage) и шкале, которую последней посчитал app/rescale.py. Статьи последней
недели rescale.py и так пересчитывает раз в 15 минут; backfill нужен для статей старше недели.

Запуск: docker compose exec ai-worker python -m app.backfill

- Статьи с ответами модели (версия разметки 2 и новее): баллы пересчитываются из ответов, это нужно после
  смены весов в app/priority.py. Регионы, которые подтвердила модель, сверяются с нынешним справочником мест.
- Статьи старой разметки «да/нет» (версия 1), которые модель не переразметит (старше reannotate_days):
  регионы по справочнику мест, баллы из примерных ответов по старым признакам (priority.answers_from_v1).
- Статьи без разметки моделью: только регионы по справочнику мест.
"""

import asyncio
import json
import logging

from app.config import Settings
from app.db import Repository
from app.priority import OFFICIAL, Answers, Scale, answers_from_v1, score
from app.regions import article_regions, candidates

logger = logging.getLogger("backfill")

BATCH = 500


def recompute(row, scale: Scale = Scale()) -> tuple:
    """Новые регионы и баллы статьи: (id, regions, priority, factors, score, score_local, answers)."""
    official = row["source_trust"] == OFFICIAL
    coverage = row.get("coverage") or 1
    found = candidates(row["title"], row["content"])
    answers_data = json.loads(row["priority_answers"]) if row["priority_answers"] else None

    if answers_data and not answers_data.get("from_v1"):
        # ответы модели: баллы по нынешним весам; регионы, которые подтвердила модель, сверяются с нынешним
        # справочником мест (например, шапка агентства больше не дает Москву)
        answers = Answers.from_dict(answers_data)
        result = score(answers, official, coverage, scale, bool(row.get("priority_estimated")))
        if found:
            regions = [code for code in row["regions"] if code in found]
        else:
            regions = article_regions([], [], row["source_region"], answers.abroad, answers.reach)
        return (row["id"], regions, result.band, result.factors, result.general, result.local, None)

    regions = article_regions(found, None, row["source_region"])
    if row["annotation_version"] == 1 and row["priority_factors"]:
        # старая разметка «да/нет»: priority и priority_factors остаются как были, баллы – примерные
        answers = answers_from_v1(list(row["priority_factors"]))
        result = score(answers, official, coverage, scale)
        return (row["id"], regions, None, None, result.general, result.local,
                json.dumps({**answers.as_dict(), "from_v1": True}, ensure_ascii=False))
    return (row["id"], regions, None, None, None, None, None)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    repo = await Repository.connect(Settings().database_url)
    after_id, total = 0, 0
    try:
        saved = await repo.load_scale()
        scale = Scale(tuple(saved[0]), tuple(saved[1])) if saved else Scale()
        while rows := await repo.backfill_batch(after_id, BATCH):
            await repo.save_backfill([recompute(row, scale) for row in rows])
            after_id = rows[-1]["id"]
            total += len(rows)
            logger.info("Пересчитано статей: %s", total)
    finally:
        await repo.close()


if __name__ == "__main__":
    asyncio.run(main())

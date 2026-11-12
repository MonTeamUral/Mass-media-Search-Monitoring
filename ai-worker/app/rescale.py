"""Резонанс, оценка статей без ответов модели и шкала важности: раз в rescale_interval_sec.

1. Резонанс статей недели, обработанных до его появления (news.coverage IS NULL): у новых статей его считает
   processor, а соседям по событию поднимает.
2. Статьи, на которые модель не ответила (война и политика) или обращения к ней были на паузе: ответы у похожих
   статей (priority.estimate), с пометкой priority_estimated. Без этого у тысячи статей в неделю не было
   приоритета, и как раз по темам задачи «удары по НПЗ».
3. Шкала: пороги сырого балла по статьям недели (priority.Scale), и баллы всех статей недели по ней. Резонанс
   растет, пока о событии пишут, поэтому баллы пересчитываются, а не ставятся раз навсегда.

Запуск вручную: docker compose exec ai-worker python -m app.rescale
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass

from app.config import Settings
from app.db import Repository
from app.priority import OFFICIAL, Answers, Scale, estimate, score

logger = logging.getLogger(__name__)

# сколько статей без резонанса и без ответов разбирать за проход: остальные – в следующий
COVERAGE_BATCH = 2000
ESTIMATE_BATCH = 500
# у скольких похожих статей брать ответы и с какой близости они считаются похожими
ESTIMATE_NEIGHBORS = 7
ESTIMATE_MIN_SIMILARITY = 0.6


@dataclass
class RescaleStats:
    coverage: int = 0
    estimated: int = 0
    articles: int = 0
    changed: int = 0
    seconds: float = 0.0


class Rescaler:
    def __init__(self, repo: Repository, settings: Settings) -> None:
        self._repo = repo
        self._settings = settings
        self.scale = Scale()

    async def load(self) -> Scale:
        """Шкала, посчитанная прошлым проходом: до первого пересчета после запуска."""
        saved = await self._repo.load_scale()
        if saved:
            self.scale = Scale(tuple(saved[0]), tuple(saved[1]))
        return self.scale

    async def run_once(self) -> RescaleStats:
        started = time.monotonic()
        stats = RescaleStats()
        days = self._settings.scale_days
        for row in await self._repo.without_coverage(days, COVERAGE_BATCH):
            coverage, _ = await self._repo.event_neighbors(row["id"], row["published_at"], None, row["publisher"])
            await self._repo.set_coverage(row["id"], coverage)
            stats.coverage += 1

        for news_id in await self._repo.without_answers(days, ESTIMATE_BATCH):
            neighbors = [
                (Answers.from_dict(answers), similarity)
                for answers, similarity in await self._repo.answered_neighbors(news_id, ESTIMATE_NEIGHBORS)
                if similarity >= ESTIMATE_MIN_SIMILARITY
            ]
            answers = estimate(neighbors)
            if answers is not None:
                await self._repo.save_estimated(news_id, answers.as_dict())
                stats.estimated += 1

        rows = await self._repo.scale_rows(days)
        prepared = []
        for row in rows:
            answers = Answers.from_dict(json.loads(row["priority_answers"]))
            official = row["source_trust"] == OFFICIAL
            prepared.append((row, answers, official))
        # шкала – по статьям, которые модель разметила сама; для региона – только статьи с регионами
        general, local = [], []
        for row, answers, official in prepared:
            if row["priority_estimated"]:
                continue
            result = score(answers, official, row["coverage"])
            general.append(result.raw)
            if row["regions"]:
                local.append(result.raw_local)
        self.scale = Scale.calibrate(general, local)
        await self._repo.save_scale(self.scale.general, self.scale.local, len(general))

        changed = []
        for row, answers, official in prepared:
            result = score(answers, official, row["coverage"], self.scale, row["priority_estimated"])
            if (result.general, result.local, list(result.factors)) != (
                row["priority_score"], row["priority_score_local"], list(row["priority_factors"] or [])
            ):
                changed.append((row["id"], result.band, result.general, result.local, result.factors,
                                result.raw, result.raw_local))
        if changed:
            await self._repo.save_scores(changed)
        stats.articles, stats.changed = len(rows), len(changed)
        stats.seconds = time.monotonic() - started
        return stats


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings()
    repo = await Repository.connect(settings.database_url)
    try:
        rescaler = Rescaler(repo, settings)
        while True:
            stats = await rescaler.run_once()
            logger.info("Шкала важности: %s", stats)
            # первый запуск после выкладки: резонанс и оценки разбираются пачками, пока не кончатся
            if stats.coverage < COVERAGE_BATCH and stats.estimated < ESTIMATE_BATCH:
                break
    finally:
        await repo.close()


if __name__ == "__main__":
    asyncio.run(main())

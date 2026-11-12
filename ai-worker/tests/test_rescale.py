"""Пересчет резонанса, оценка статей без ответов модели и шкала важности на фейковой базе."""

import json

from app.config import Settings
from app.priority import Answers, Scale, score
from app.rescale import Rescaler

FEDERAL = Answers(authority="federal", reach="country", impact="direct").as_dict()
YARD = Answers(reach="object", trivia=True).as_dict()


class FakeRepo:
    def __init__(self, rows):
        self.rows = rows
        self.coverage_set, self.estimated, self.scores, self.scale = {}, {}, [], None

    async def without_coverage(self, days, limit):
        return [{"id": 1, "published_at": None, "publisher": "e1.ru"}]

    async def event_neighbors(self, news_id, published_at, embedding, publisher):
        return 5, [2, 3]

    async def set_coverage(self, news_id, coverage):
        self.coverage_set[news_id] = coverage

    async def without_answers(self, days, limit):
        return [9]

    async def answered_neighbors(self, news_id, limit):
        # две похожие статьи о решении правительства и одна далекая: она не учитывается
        return [(FEDERAL, 0.8), (FEDERAL, 0.7), (YARD, 0.5)]

    async def save_estimated(self, news_id, answers):
        self.estimated[news_id] = answers

    async def scale_rows(self, days):
        return self.rows

    async def save_scores(self, rows):
        self.scores = rows

    async def save_scale(self, general, local, articles):
        self.scale = (general, local, articles)

    async def load_scale(self):
        return None


def row(news_id, answers, coverage=1, estimated=False, scores=(None, None), factors=None):
    return {"id": news_id, "priority_answers": json.dumps(answers), "coverage": coverage, "regions": [],
            "priority_estimated": estimated, "priority_score": scores[0], "priority_score_local": scores[1],
            "priority_factors": factors, "source_trust": "media"}


async def test_rescale_fills_coverage_estimates_and_rescores_changed():
    current = score(Answers.from_dict(FEDERAL), False)
    repo = FakeRepo([
        # баллы уже такие, как по шкале по умолчанию: не перезаписываются
        row(1, FEDERAL, scores=(current.general, current.local), factors=current.factors),
        row(2, YARD, coverage=4),
        row(9, FEDERAL, estimated=True),
    ])
    rescaler = Rescaler(repo, Settings(database_url="postgresql://x", amqp_url="amqp://x"))

    stats = await rescaler.run_once()

    assert repo.coverage_set == {1: 5}
    assert repo.estimated == {9: FEDERAL}
    # статей мало: шкала по умолчанию, в ней посчитаны только размеченные моделью
    assert rescaler.scale == Scale() and repo.scale[2] == 2
    assert [changed[0] for changed in repo.scores] == [2, 9]
    assert "estimated" in repo.scores[1][4] and "coverage" in repo.scores[0][4]
    assert (stats.coverage, stats.estimated, stats.articles, stats.changed) == (1, 1, 3, 2)

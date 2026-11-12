"""Важность новости по шкале 1–10: для страны и для регионов статьи.

Модель отвечает на вопросы о новости выбором из ступеней (llm.py), а итог считается здесь. Сама модель ставит
оценку плохо: на настоящих статьях она почти всем давала «средний» (#30, п.10).

Как считается:
1. Сырой балл – сумма очков за ответы модели (решение властей, охват, последствия для людей, официальные цифры),
   надежность источника и резонанс: сколько разных изданий написали о том же событии (coverage). Мелочь,
   событие за рубежом и событие без последствий для людей уменьшают балл множителем.
2. Шкала 1–10 – по распределению сырых баллов за последнюю неделю (Scale): 10 – верхний 1% статей недели,
   9 – следующие 2% и так далее (SHARES). Так все ступени заняты, а 10 – действительно редкость.

Прежняя формула складывала очки и резала их потолками, поэтому баллы липли к нескольким значениям: для региона
за неделю 2 стояло у 2900 статей, 4 – у 1600, 6 – у 860, 10 – у 350, а 7 и 9 почти не встречались. Резонанс
не учитывался вовсе: у статьи, о которой написали 10 изданий, средний балл был почти как у статьи одного.

Два балла:
- для страны (priority_score) – решения федеральных властей и события масштаба страны; региональные и городские
  события дают мало;
- для региона (priority_score_local) – для тех, чей регион есть в news.regions: решения властей региона
  и события в городе весят почти как федеральные.

Ответы модели хранятся в news.priority_answers, резонанс – в news.coverage: шкала и баллы пересчитываются без
модели (app/rescale.py, app/backfill.py).

Система не только для экономики: вместо вопроса о связи с экономикой (версия разметки 3) модель отвечает,
есть ли у события последствия для жизни людей и работы государства (impact).
"""

import math
from collections import defaultdict
from dataclasses import dataclass

# ступени ответов модели (значения в JSON-схеме ответа)
AUTHORITY = ("none", "municipal", "regional", "federal")
REACH = ("person", "object", "city", "region", "country")
IMPACT = ("none", "indirect", "direct")
ABROAD = ("no", "affects_russia", "only")

OFFICIAL = "official"  # источник – госорган или регулятор (sources.trust)
COVERAGE = "coverage"  # о событии написали несколько изданий
ESTIMATED = "estimated"  # модель не ответила, ответы взяты у похожих статей

BASE = 1.0
GENERAL_POINTS = {
    "authority": {"none": 0, "municipal": 0, "regional": 1, "federal": 3},
    "reach": {"person": 0, "object": 0, "city": 0.5, "region": 1, "country": 3},
}
LOCAL_POINTS = {
    "authority": {"none": 0, "municipal": 2, "regional": 3, "federal": 3},
    "reach": {"person": 0, "object": 1, "city": 3, "region": 4, "country": 4},
}
IMPACT_POINTS = {"none": 0, "indirect": 1, "direct": 2}
FIGURES_POINTS = 1
OFFICIAL_POINTS = 1
# резонанс: очко за каждое удвоение числа изданий (2 издания – 1, 4 – 2, 8 – 3), не больше COVERAGE_MAX_POINTS
COVERAGE_MAX_POINTS = 4.0
# с этого числа изданий резонанс показывается в кабинете среди причин важности
COVERAGE_FACTOR_MIN = 3

# Множители вместо прежних потолков: мелочь, заграница, событие без последствий для людей. Мелочью считается
# только событие без последствий: модель ставила «мелочь» 58% городских новостей, в том числе о ценах и ЖКХ
TRIVIA_FACTOR = 0.4
ABROAD_FACTOR = {"no": 1.0, "affects_russia": 0.75, "only": 0.25}
IMPACT_FACTOR = {"none": 0.7, "indirect": 0.9, "direct": 1.0}

# Доля статей недели с баллом не ниже ступени: 10 – верхний 1%, 9 – 3%, 8 – 7% и так далее
SHARES = {10: 0.01, 9: 0.03, 8: 0.07, 7: 0.15, 6: 0.25, 5: 0.38, 4: 0.52, 3: 0.68, 2: 0.84}
# Меньше статей с ответами – шкала по умолчанию: пороги сырого балла для ступеней 2–10, посчитаны 12 ноября
# по 10,5 тысячи статей недели на VM. Одиночное решение правительства с последствиями для людей (сырой балл 9) –
# 8, о нем написали 2 издания – 9, от 3 изданий – 10
SCALE_MIN_ARTICLES = 500
DEFAULT_GENERAL = (0.42, 1.0, 1.75, 2.8, 4.5, 5.6, 7.0, 9.0, 10.0)
DEFAULT_LOCAL = (1.12, 1.4, 3.5, 5.31, 6.3, 9.0, 11.0, 11.21, 12.81)

# полосы для старого поля news.priority и для цвета в кабинете
HIGH_FROM = 7
MEDIUM_FROM = 4


@dataclass
class Answers:
    """Ответы модели о новости."""
    authority: str = "none"
    reach: str = "person"
    impact: str = "none"
    figures: bool = False
    abroad: str = "no"
    trivia: bool = False

    def as_dict(self) -> dict:
        return {"authority": self.authority, "reach": self.reach, "impact": self.impact,
                "figures": self.figures, "abroad": self.abroad, "trivia": self.trivia}

    @classmethod
    def from_dict(cls, data: dict) -> "Answers":
        # до версии разметки 4 ответ о последствиях хранился под ключом economy
        if "economy" in data and "impact" not in data:
            data = {**data, "impact": data["economy"]}
        return cls(**{key: data[key] for key in cls().as_dict() if key in data})


def coverage_points(coverage: int) -> float:
    return min(COVERAGE_MAX_POINTS, math.log2(max(coverage, 1)))


def raw_points(answers: Answers, official: bool, coverage: int = 1, local: bool = False) -> float:
    """Сырой балл: очки за ответы, источник и резонанс с множителями."""
    table = LOCAL_POINTS if local else GENERAL_POINTS
    # у событий за рубежом решения властей и показатели – иностранные: очков они не дают
    domestic = answers.abroad == "no"
    points = (BASE + (table["authority"][answers.authority] if domestic else 0) + table["reach"][answers.reach]
              + IMPACT_POINTS[answers.impact] + (FIGURES_POINTS if answers.figures and domestic else 0)
              + (OFFICIAL_POINTS if official else 0) + coverage_points(coverage))
    points *= ABROAD_FACTOR[answers.abroad] * IMPACT_FACTOR[answers.impact]
    if is_trivia(answers):
        points *= TRIVIA_FACTOR
    return round(points, 3)


def is_trivia(answers: Answers) -> bool:
    return answers.trivia and answers.impact == "none"


def thresholds(raws: list[float], default: tuple[float, ...]) -> tuple[float, ...]:
    """Пороги сырого балла для ступеней 2–10 по распределению; мало статей – пороги по умолчанию."""
    if len(raws) < SCALE_MIN_ARTICLES:
        return default
    values = sorted(raws)
    last = len(values) - 1
    return tuple(values[min(last, int((1 - SHARES[step]) * len(values)))] for step in range(2, 11))


@dataclass(frozen=True)
class Scale:
    """Пороги сырого балла для ступеней 2–10: для страны и для региона."""
    general: tuple[float, ...] = DEFAULT_GENERAL
    local: tuple[float, ...] = DEFAULT_LOCAL

    @classmethod
    def calibrate(cls, general: list[float], local: list[float]) -> "Scale":
        return cls(thresholds(general, DEFAULT_GENERAL), thresholds(local, DEFAULT_LOCAL))

    @staticmethod
    def step(raw: float, limits: tuple[float, ...]) -> int:
        # строго больше порога: статьи с одинаковым сырым баллом на границе идут в нижнюю ступень
        return 1 + sum(raw > limit for limit in limits)


@dataclass
class Score:
    general: int
    local: int
    # коды того, из чего сложились баллы: показываются в кабинете как «почему такая важность»
    factors: list[str]
    raw: float = 0.0
    raw_local: float = 0.0

    @property
    def band(self) -> str:
        """high, medium или low по общему баллу: для news.priority и старых клиентов."""
        return band(self.general)


def band(score: int) -> str:
    return "high" if score >= HIGH_FROM else "medium" if score >= MEDIUM_FROM else "low"


def factors(answers: Answers, official: bool, coverage: int = 1, estimated: bool = False) -> list[str]:
    result = []
    if answers.authority != "none":
        result.append(f"authority_{answers.authority}")
    if answers.reach in ("city", "region", "country"):
        result.append(f"reach_{answers.reach}")
    if answers.impact != "none":
        result.append(f"impact_{answers.impact}")
    if answers.figures:
        result.append("figures")
    if official:
        result.append(OFFICIAL)
    if coverage >= COVERAGE_FACTOR_MIN:
        result.append(COVERAGE)
    if answers.abroad != "no":
        result.append(f"abroad_{answers.abroad}")
    if is_trivia(answers):
        result.append("trivia")
    if estimated:
        result.append(ESTIMATED)
    return result


def score(answers: Answers, official: bool, coverage: int = 1, scale: Scale = Scale(),
          estimated: bool = False) -> Score:
    """Балл для страны, балл для региона статьи и признаки, из которых они сложились."""
    raw = raw_points(answers, official, coverage)
    raw_local = raw_points(answers, official, coverage, local=True)
    return Score(
        general=Scale.step(raw, scale.general),
        local=Scale.step(raw_local, scale.local),
        factors=factors(answers, official, coverage, estimated),
        raw=raw,
        raw_local=raw_local,
    )


def estimate(neighbors: list[tuple[Answers, float]]) -> Answers | None:
    """Ответы для статьи, на которую модель не ответила (война и политика): у похожих статей.

    neighbors – ответы похожих статей и близость к ним. По каждому вопросу берется ответ с наибольшей суммой
    близости.
    """
    if not neighbors:
        return None
    result = {}
    for key in Answers().as_dict():
        votes: dict = defaultdict(float)
        for answers, similarity in neighbors:
            votes[getattr(answers, key)] += similarity
        result[key] = max(votes.items(), key=lambda item: (item[1], str(item[0])))[0]
    return Answers(**result)


# признаки старой разметки «да/нет» (версия 1): government, macro, region, scale, private, official
def answers_from_v1(old_factors: list[str]) -> Answers:
    """Примерные ответы для статей старой разметки, которые модель уже не переразметит (старше 3 дней)."""
    flags = set(old_factors)
    return Answers(
        authority="federal" if "government" in flags else "none",
        reach="country" if "scale" in flags else "city" if "region" in flags else "object",
        impact="direct" if flags & {"government", "macro", "scale"} else "indirect",
        figures="macro" in flags,
        abroad="no",
        trivia="private" in flags,
    )

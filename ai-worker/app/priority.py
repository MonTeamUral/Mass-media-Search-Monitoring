"""Приоритет новости по шкале 1–10: общий и для региона статьи.

Модель отвечает на вопросы о новости выбором из ступеней (llm.py), а итог считается здесь по правилам, которые
легко поменять. Сама модель ставит оценку плохо: на настоящих статьях она почти всем давала «средний», а при
вопросах «да/нет» признак «мелочь» стоял у половины статей и топил важное (#30, п.10).

Два балла:
- общий (priority_score) – важность для всех: решения федеральных властей и события масштаба страны;
  региональные и городские события дают мало;
- для региона (priority_score_local) – важность для тех, чей регион есть в news.regions: решения властей
  региона и события в городе весят почти как федеральные.

Ответы модели хранятся в news.priority_answers: после смены весов баллы пересчитываются без модели
(python -m app.backfill).

Система не только для экономики: вместо вопроса о связи с экономикой (версия разметки 3) модель отвечает,
есть ли у события последствия для жизни людей и работы государства (impact): цены и доходы, работа, бизнес,
бюджет, безопасность, здоровье, образование, транспорт, ЖКХ, экология, права граждан.
"""

from dataclasses import dataclass

# ступени ответов модели (значения в JSON-схеме ответа)
AUTHORITY = ("none", "municipal", "regional", "federal")
REACH = ("person", "object", "city", "region", "country")
IMPACT = ("none", "indirect", "direct")
ABROAD = ("no", "affects_russia", "only")

OFFICIAL = "official"  # источник – госорган или регулятор (sources.trust)

BASE = 1
GENERAL_POINTS = {
    "authority": {"none": 0, "municipal": 0, "regional": 1, "federal": 3},
    "reach": {"person": 0, "object": 0, "city": 0, "region": 1, "country": 3},
}
LOCAL_POINTS = {
    "authority": {"none": 0, "municipal": 2, "regional": 3, "federal": 3},
    "reach": {"person": 0, "object": 1, "city": 3, "region": 4, "country": 4},
}
IMPACT_POINTS = {"none": 0, "indirect": 1, "direct": 2}
FIGURES_POINTS = 1
OFFICIAL_POINTS = 1

# Потолки: новость о загранице, которая Россию не касается, и которая на нее влияет; мелочь; новость
# с возможными последствиями для людей и без последствий. На 81 статье qwen заявления без последствий
# (комиссия по санкциям) получали 8, а зарубежные рынки, которые модель считала влияющими на Россию, – 7
ABROAD_MAX = 3
ABROAD_AFFECTS_MAX = 6
TRIVIA_MAX = 2
INDIRECT_IMPACT_MAX = 6
NO_IMPACT_MAX = 4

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


@dataclass
class Score:
    general: int
    local: int
    # коды того, из чего сложились баллы: показываются в кабинете как «почему такой приоритет»
    factors: list[str]

    @property
    def band(self) -> str:
        """high, medium или low по общему баллу: для news.priority и старых клиентов."""
        return band(self.general)


def band(score: int) -> str:
    return "high" if score >= HIGH_FROM else "medium" if score >= MEDIUM_FROM else "low"


def _points(answers: Answers, table: dict, official: bool) -> int:
    # у событий за рубежом решения властей и показатели – иностранные: баллов они не дают
    domestic = answers.abroad == "no"
    score = (BASE + (table["authority"][answers.authority] if domestic else 0) + table["reach"][answers.reach]
             + IMPACT_POINTS[answers.impact] + (FIGURES_POINTS if answers.figures and domestic else 0)
             + (OFFICIAL_POINTS if official else 0))
    caps = (
        (ABROAD_MAX, answers.abroad == "only"),
        (ABROAD_AFFECTS_MAX, answers.abroad == "affects_russia"),
        (TRIVIA_MAX, answers.trivia),
        (INDIRECT_IMPACT_MAX, answers.impact == "indirect"),
        (NO_IMPACT_MAX, answers.impact == "none"),
    )
    for cap, applies in caps:
        if applies:
            score = min(score, cap)
    return max(1, min(10, score))


def factors(answers: Answers, official: bool) -> list[str]:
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
    if answers.abroad != "no":
        result.append(f"abroad_{answers.abroad}")
    if answers.trivia:
        result.append("trivia")
    return result


def score(answers: Answers, official: bool) -> Score:
    """Общий балл, балл для региона статьи и признаки, из которых они сложились."""
    return Score(
        general=_points(answers, GENERAL_POINTS, official),
        local=_points(answers, LOCAL_POINTS, official),
        factors=factors(answers, official),
    )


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

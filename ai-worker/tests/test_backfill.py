"""Пересчет регионов и баллов без модели."""

import json

from app.backfill import recompute


def row(**fields):
    base = {"id": 1, "title": "Заголовок", "content": "Текст статьи.", "source_trust": "media", "source_region": None,
            "annotation_version": 3, "priority_factors": [], "priority_answers": None, "regions": []}
    return {**base, **fields}


def test_model_answers_are_rescored_and_dateline_city_is_dropped():
    answers = {"authority": "federal", "reach": "country", "impact": "direct", "figures": False, "abroad": "no",
               "trivia": False}
    result = recompute(row(content="МОСКВА, 6 ноя - ПРАЙМ. Минфин сообщил о выпуске ОФЗ.", regions=["77"],
                           priority_answers=json.dumps(answers)))

    news_id, regions, band, factors, general, local, saved_answers = result
    # одиночное решение правительства: 8 по шкале по умолчанию
    assert regions == [] and (general, local) == (8, 7) and band == "high"
    assert "authority_federal" in factors and saved_answers is None


def test_old_flags_get_approximate_scores_and_places():
    result = recompute(row(title="Цены на бензин в Екатеринбурге", annotation_version=1,
                           priority_factors=["region", "scale"]))

    news_id, regions, band, factors, general, local, saved_answers = result
    assert regions == ["66"] and band is None and factors is None
    assert general >= 4 and json.loads(saved_answers)["from_v1"] is True


def test_without_model_only_places():
    result = recompute(row(title="Сквер в Перми", annotation_version=0))
    assert result == (1, ["59"], None, None, None, None, None)

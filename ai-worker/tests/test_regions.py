"""Справочник мест: какие регионы-кандидаты находятся в статье."""

import pytest

from app.regions import PLACES, article_regions, candidates


@pytest.mark.parametrize("text, expected", [
    ("Во дворе тюменского ЖК устанавливают беседки с подогревом", ["72"]),
    ("Дороги в Дагестане отремонтируют", ["05"]),
    ("Авария в Челябинске скажется на поставках в Екатеринбург", ["74", "66"]),
    ("В Санкт-Петербурге и Перми", ["78", "59"]),
    ("Новости Уфы и сводка с Москвой", ["02", "77"]),
    ("Губернатор Свердловской области утвердил бюджет", ["66"]),
    ("Жители ХМАО и Ямала", ["86", "89"]),
    # «на Урале» без уточнения – несколько регионов, модель выберет нужные
    ("На Урале выпал снег", ["45", "59", "66", "74"]),
    ("Уральский федеральный округ", ["45", "66", "72", "74", "86", "89"]),
])
def test_places_are_found(text, expected):
    assert candidates(text, "") == expected


@pytest.mark.parametrize("text", [
    "Путин Владимир провел совещание с Ивановой и Серовым",
    "Экскурсия на Мамаев курган",
    "Он курил на балконе",
    "Иван Грозный и находка археологов",
    "Казахстанский Уральск и уральские горы",
])
def test_names_and_common_words_are_not_places(text):
    assert candidates(text, "") == []


def test_place_far_in_article_is_not_found():
    assert candidates("Заголовок", "а" * 5000 + " Екатеринбург") == []


def test_all_89_regions_have_places():
    assert len(PLACES) == 89


def test_article_regions():
    assert article_regions(["66", "74"], ["74"], None) == ["74"]
    # модель не отвечала: кандидаты как есть
    assert article_regions(["66", "74"], None, None) == ["66", "74"]
    # мест нет: регион источника, кроме новостей обо всей стране и зарубежья
    assert article_regions([], [], "72", "no", "city") == ["72"]
    assert article_regions([], [], "72", "no", "country") == []
    assert article_regions(["66"], ["66"], "66", "only") == []

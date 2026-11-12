from datetime import date

from app import views
from app.feed import Feed
from tests.fakes import REGION_LIST, REGIONS, TZ, news

TODAY = date(2026, 11, 7)


def data_of(markup) -> list[str]:
    return [button.callback_data or button.url for row in markup.inline_keyboard for button in row]


def test_all_button_data_fits_telegram_limit():
    feed = Feed(q="бензин", min=7, region="mine", topic=3, topic_name="цены", source="2", source_name="E1.RU",
                abroad="exclude", page=1)
    screens = [
        views.feed_list(feed, {"items": [news(n, "x") for n in range(100000, 100010)], "total": 99}, REGIONS, "66",
                        TZ, TODAY),
        views.filter_menu(feed, REGIONS, "66"),
        views.districts(REGION_LIST, "s"),
        views.district_regions(REGION_LIST, "f", 0),
        views.days([{"date": "2026-11-06", "total": 10, "high": 2}]),
    ]
    screens += [views.filter_options(name, feed, "Свердловская область",
                                     [{"id": 123456, "name": "очень длинное название темы " * 3, "count": 5}],
                                     [{"id": 99999, "name": "Источник с длинным названием " * 3}])
                for name in views.FILTER_TITLES]
    for _, markup in screens:
        for data in data_of(markup):
            assert len(data.encode()) <= 64, data


def test_feed_list_text_and_navigation():
    feed = Feed(page=0)
    text, markup = views.feed_list(feed, {"items": [news(1, "Тарифы <ЖКХ>")], "total": 1}, REGIONS, "66", TZ, TODAY)
    assert "<b>Новости</b> · найдено 1" in text and "страница" not in text
    assert "Отбор: за неделю. Сначала новые." in text
    assert "<b>1.</b> Тарифы &lt;ЖКХ&gt;\nE1.RU, 14:30 · Свердловская область · <b>приоритет 8</b>" in text
    assert data_of(markup) == ["a:1", "f:menu", "f:sort"]

    empty, markup = views.feed_list(Feed(q="бензин", min=7), {"items": [], "total": 0}, REGIONS, "66", TZ, TODAY)
    assert "<b>Поиск</b>" in empty and "Слова: «бензин»" in empty and "Ничего не нашлось" in empty
    assert data_of(markup) == ["f:menu", "f:sort", "f:noq", "f:reset"]


def test_filter_options_mark_current_choice():
    _, markup = views.filter_options("period", Feed(period="month"), "Свердловская область")
    labels = [button.text for row in markup.inline_keyboard for button in row]
    assert "✓ За месяц" in labels and "Сегодня" in labels and labels[-1] == "« К фильтрам"


def test_region_picker_by_district():
    text, markup = views.districts(REGION_LIST, "s")
    assert data_of(markup)[0] == "rr:s:-"
    # округа по алфавиту: Уральский – первый, Центральный – второй
    assert "rd:s:0" in data_of(markup) and "rd:s:1" in data_of(markup)
    text, markup = views.district_regions(REGION_LIST, "f", 0)
    assert "Уральский федеральный округ" in text
    assert data_of(markup) == ["rr:f:66", "rr:f:74", "rd:f"]


def test_http_cabinet_link_goes_to_text_not_button():
    text, markup = views.article(news(5, "Статья"), REGIONS, TZ, TODAY, "http://localhost:8088")
    assert 'href="http://localhost:8088/#/event/5"' in text
    assert "http://localhost:8088/#/event/5" not in data_of(markup)


def test_article_body_is_limited():
    body = "\n\n".join("Абзац " + "слово " * 400 for _ in range(10))
    parts = views.article_body({"title": "Длинная", "content": body, "url": "https://n.test/1"})
    assert len(parts) == views.BODY_PARTS
    assert 'Продолжение – <a href="https://n.test/1">на сайте источника</a>' in parts[-1]


def test_queries_view_buttons():
    moods = {"region": {"code": "66", "name": "Свердловская область"}, "available": True,
             "spheres": [{"id": 1, "name": "Цены", "queries": 2, "worried": 1, "prev_queries": 0},
                         {"id": None, "name": "Другое", "queries": 1, "worried": 0, "prev_queries": 1}]}
    page = {"items": [{"id": 4, "text": "бензин", "traffic": 200, "sphere": {"id": 1, "name": "Цены"}}]}
    text, markup = views.queries_view(moods, page, "m", "w", "-")
    assert "• Цены: 2 запроса, тревожных 1 (прошлый период: 0)" in text
    data = data_of(markup)
    assert data[:3] == ["qo:m:4", "q:m:w:-", "q:r:w:-"]
    assert "q:m:w:1" in data and "q:m:w:0" in data and "q:m:t:-" in data


def test_sources_buttons_only_when_connected():
    items = [{"id": 1, "name": "РБК", "state": "ok", "news_24h": 3, "hidden": True}]
    text, markup = views.sources(items, connected=False)
    assert data_of(markup) == [] and "после подключения" in text
    text, markup = views.sources(items, connected=True)
    assert data_of(markup) == ["s:h:1"] and markup.inline_keyboard[0][0].text == "✗ РБК"


def test_trends_show_growth_only_when_weeks_comparable():
    items = [{"id": 1, "name": "ключевая ставка", "now": 40, "before": 20, "change": 33},
             {"id": 2, "name": "ипотека", "now": 12, "before": 0, "change": None}]
    text, markup = views.trends(items, comparable=True)
    assert "Тенденции недели" in text and "+33%" in text and "новая тема" in text
    assert data_of(markup) == ["h:t:1", "h:t:2"]
    # прошлую неделю не сравнить: самые обсуждаемые темы, без роста и без «неделей ранее»
    text, _ = views.trends(items, comparable=False)
    assert "Темы недели" in text and "%" not in text and "неделей ранее 20" not in text

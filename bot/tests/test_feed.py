from datetime import date

from app.feed import Feed

TODAY = date(2026, 11, 7)
REGIONS = {"66": "Свердловская область", "74": "Челябинская область"}


def test_default_feed_is_week_newest_first():
    params = Feed().params(TODAY, "66", 300)
    assert params == {"utc_offset": 300, "limit": 10, "offset": 0, "sort": "new",
                      "date_from": "2026-11-01", "date_to": "2026-11-07"}
    assert Feed().filters == 0


def test_all_filters_to_params_and_words():
    feed = Feed(period="all", min=7, general=True, region="mine", topic=3, topic_name="цены на топливо",
                source="federal", abroad="exclude", sort="important", q="бензин", page=2)
    params = feed.params(TODAY, "74", 300)
    assert "date_from" not in params
    assert (params["min_score"], params["score"], params["region"], params["topic"], params["source_scope"],
            params["abroad"], params["q"], params["offset"]) == (7, "general", "74", 3, "federal", "exclude", "бензин", 20)
    assert feed.describe(REGIONS, "74") == [
        "за все время", "приоритет от 7 для страны", "Челябинская область (мой регион)", "тема «цены на топливо»",
        "всероссийские", "без новостей о загранице"]
    assert feed.filters == 7


def test_single_source_and_region_code():
    feed = Feed(region="66", source="12", source_name="E1.RU")
    params = feed.params(TODAY, "74", 300)
    assert (params["region"], params["source"]) == ("66", "12")
    assert feed.describe(REGIONS, "74")[1:] == ["Свердловская область", "источник E1.RU"]


def test_load_dump_and_reset():
    feed = Feed.load({"period": "нет такого", "min": 4, "q": "газ", "sort": "important", "лишнее": 1})
    assert (feed.period, feed.min, feed.q) == ("week", 4, "газ")
    assert Feed.load(feed.dump()) == feed
    reset = feed.reset()
    assert (reset.min, reset.q, reset.sort) == (0, "газ", "important")
    assert Feed().pages(0) == 1 and Feed().pages(21) == 3

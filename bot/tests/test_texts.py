from datetime import date

from app import texts
from tests.fakes import REGIONS, TZ, news

TODAY = date(2026, 11, 7)


def test_links_and_text_are_escaped():
    assert texts.link("Цены <выросли> & всё", "https://n.test/?a=1&b=\"2\"") == (
        '<a href="https://n.test/?a=1&amp;b=&quot;2&quot;">Цены &lt;выросли&gt; &amp; всё</a>')
    # не http-адрес ссылкой не становится
    assert texts.link("Заголовок", "javascript:alert(1)") == "Заголовок"


def test_period_labels():
    assert texts.period_label(TODAY, TODAY) == "7 ноября"
    assert texts.period_label(date(2026, 11, 6), TODAY) == "6–7 ноября"
    assert texts.period_label(date(2026, 10, 31), date(2026, 11, 1)) == "31 октября – 1 ноября"


def test_news_block_shows_score_source_time_and_regions():
    block = texts.news_block(news(1, "Губернатор утвердил льготы", regions=["66", "74", "72"]), REGIONS, TZ, TODAY,
                             "https://cab.test/")
    assert block.startswith('<b>8</b> · <a href="https://news.test/1">Губернатор утвердил льготы</a>')
    # 09:30 UTC – 14:30 в Екатеринбурге
    assert "E1.RU, 14:30, Свердловская область, Челябинская область и еще 1" in block
    assert '<a href="https://cab.test/#/event/1">в кабинете</a>' in block


def test_alert_has_summary_reason_and_source():
    text = texts.alert(news(2, "Тарифы ЖКХ вырастут"), REGIONS, TZ, date(2026, 11, 8))
    assert text.splitlines()[0] == "<b>Важная новость</b> · приоритет 8 из 10"
    assert "Выжимка: Тарифы ЖКХ вырастут" in text
    assert "<i>Почему важно: Решение властей региона</i>" in text
    # вчерашняя новость – с датой
    assert '<a href="https://news.test/2">E1.RU</a> · 7 ноября, 14:30' in text


DIGEST = {
    "available": True,
    "region": {"code": "66", "name": "Свердловская область"},
    "main": [{"text": "Цены на бензин растут", "refs": [1, 2]}],
    "region_points": [{"text": "Область получила субсидию", "refs": [2]}],
    "trends": [],
    "watch": [{"text": "Решение ЦБ в пятницу", "refs": []}],
    "articles": [
        {"n": 1, "id": 10, "title": "Бензин подорожал", "source": "РБК", "url": "https://rbc.test/1"},
        {"n": 2, "id": 11, "title": "Субсидия области", "source": "E1.RU", "url": "https://e1.test/2"},
    ],
}


def test_digest_sections_refs_and_articles():
    text = texts.digest(DIGEST, "7 ноября")
    assert text.startswith("<b>Сводка за 7 ноября</b>")
    assert "<b>Главное</b>\n• Цены на бензин растут [1, 2]" in text
    assert "<b>Для региона: Свердловская область</b>\n• Область получила субсидию [2]" in text
    assert "Тенденции" not in text
    assert "• Решение ЦБ в пятницу\n" in text + "\n"
    assert '1. <a href="https://rbc.test/1">Бензин подорожал</a> – РБК' in text


def test_digest_without_model_or_articles():
    assert "ИИ сейчас не составил выводы" in texts.digest(DIGEST | {"available": False, "main": []}, "7 ноября")
    # причина известна: исчерпан дневной лимит ИИ на шлюзе
    limited = texts.digest(DIGEST | {"available": False, "main": [], "note": "Дневной лимит обращений к ИИ исчерпан."},
                           "7 ноября")
    assert "Дневной лимит обращений к ИИ исчерпан." in limited and "не составил" not in limited
    assert "важных статей нет" in texts.digest({"available": False, "articles": []}, "7 ноября")


def test_queries_list():
    page = {"items": [{"text": "ипотека", "summary": "Ставки растут", "sphere": {"id": 4, "name": "Жилье и ЖКХ"},
                       "traffic": 1200, "concern": 1}]}
    text = texts.queries(page, "Свердловская область", "1–7 ноября")
    assert "<b>«ипотека»</b>\nСтавки растут\nЖилье и ЖКХ · ≈ 1 200 поисков · беспокойство" in text
    assert "нет запросов о заботах" in texts.queries({"items": []}, "Свердловская область", "1–7 ноября")


def test_markdown_answer_with_sources():
    text = texts.answer("### Итог\n**Цены** растут <быстро>\n- первое\n* второе", [
        {"n": 1, "kind": "article", "id": 5, "title": "Статья", "source": "E1.RU"},
        {"n": 2, "kind": "web", "url": "https://web.test", "title": "Страница", "source": "web.test"},
    ], "https://cab.test")
    assert text.startswith("<b>Итог</b>\n<b>Цены</b> растут &lt;быстро&gt;\n• первое\n• второе")
    assert '1. <a href="https://cab.test/#/event/5">Статья</a> – E1.RU' in text
    assert '2. <a href="https://web.test">Страница</a> – web.test' in text
    # без адреса кабинета у статьи нет ссылки
    assert "1. Статья – E1.RU" in texts.answer("Ответ", [{"n": 1, "kind": "article", "id": 5, "title": "Статья",
                                                           "source": "E1.RU"}])


def test_split_keeps_paragraphs_and_limit():
    paragraphs = [f"Абзац {n} " + "слово " * 30 for n in range(40)]
    parts = texts.split("\n\n".join(paragraphs), limit=1000)
    assert all(len(part) <= 1000 for part in parts)
    assert "\n\n".join(parts) == "\n\n".join(paragraphs)
    long_line = "x" * 2500
    assert [len(part) for part in texts.split(long_line, limit=1000)] == [1000, 1000, 500]
    assert texts.split("коротко") == ["коротко"]


def test_greeting_and_settings():
    assert "подключите меня в кабинете" in texts.greeting(False, None, "Свердловская область")
    assert texts.greeting(True, "a@b.ru", "Челябинская область").startswith(
        "Бот подключен к кабинету a@b.ru. Ваш регион: Челябинская область.")
    text = texts.settings(True, "a@b.ru", "Челябинская область", False, None)
    assert "Важные новости сразу: не присылаю" in text and "Утренняя сводка: не присылаю" in text

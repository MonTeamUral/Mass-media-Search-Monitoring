"""Экраны бота: текст в HTML Telegram и кнопки под ним. Только оформление, данные приносит service.py.

Данные кнопок короткие (Telegram пускает до 64 байт): a:<id> – открыть статью, f:… – лента, fo:/fs: – фильтры,
rd:/rr: – выбор региона, h:… – главное, q:/qo: – запросы жителей, s:… – источники.
"""

from datetime import date, tzinfo

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app import texts
from app.feed import ABROAD, IMPORTANCE, PERIODS, SCOPES, SORTS, Feed
from app.texts import esc, link

CHECK = "✓ "
BODY_PARTS = 3
TOPICS_SHOWN = 12
SOURCES_SHOWN = 16
QUERY_SPHERES = 6
QUERY_PERIODS = {"t": ("Сегодня", 0), "w": ("Неделя", 6), "m": ("Месяц", 29)}


Button = tuple[str, str]  # текст и данные кнопки; данные с http – ссылка


def keyboard(rows: list[list[Button]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, url=data) if data.startswith("http")
         else InlineKeyboardButton(text=label, callback_data=data) for label, data in row]
        for row in rows if row
    ])


def numbers(ids: list[int], start: int = 1, prefix: str = "a") -> list[list[Button]]:
    """Кнопки с номерами пунктов списка, по 5 в ряд: открыть статью или запрос."""
    buttons = [(str(start + n), f"{prefix}:{item}") for n, item in enumerate(ids)]
    return [buttons[i:i + 5] for i in range(0, len(buttons), 5)]


def mark(selected: bool, label: str) -> str:
    return (CHECK if selected else "") + label


def item_line(n: int, item: dict, regions: dict[str, str], tz: tzinfo, today: date) -> str:
    """Пункт списка: номер и заголовок, ниже источник, время, регионы и приоритет словами (важное – жирным)."""
    meta = [f"{esc(item.get('source'))}, {texts.when(item['published_at'], tz, today)}"]
    if item.get("regions"):
        meta.append(esc(texts.region_names(item["regions"], regions)))
    score = texts.score_of(item)
    if score:
        meta.append(f"<b>приоритет {score}</b>" if score >= 7 else f"приоритет {score}")
    return f"<b>{n}.</b> {esc(item['title'])}\n" + " · ".join(meta)


# --- Главное ---

def home(data: dict, day: date, regions: dict[str, str], tz: tzinfo, note: str = "") -> tuple[str, InlineKeyboardMarkup]:
    region = (data.get("region") or {}).get("name") or "мой регион"
    parts = [f"<b>Главное за {texts.day_label(day)}</b>"]
    if note:
        parts.append(esc(note))
    parts.append(f"Статей: {data['total']}, важных для вас: {data['high']}.")
    listed: list[dict] = []
    for title, items in ((f"В регионе: {region}", data.get("region_events") or []),
                         ("По стране", data.get("country_events") or [])):
        items = [item for item in items if item["id"] not in {seen["id"] for seen in listed}]
        if not items:
            continue
        lines = [f"<b>{esc(title)}</b>"]
        for item in items:
            listed.append(item)
            lines.append(item_line(len(listed), item, regions, tz, day))
        parts.append("\n\n".join(lines))
    if not listed:
        parts.append("Важных статей пока нет.")
    rows = numbers([item["id"] for item in listed])
    rows += [[("Сводка ИИ", "h:ai"), ("Важное сегодня", "h:imp")],
             [("Тенденции недели", "h:tr"), ("Прошлые дни", "h:days")]]
    return "\n\n".join(parts), keyboard(rows)


def trends(items: list[dict], comparable: bool = False) -> tuple[str, InlineKeyboardMarkup]:
    """Тенденции недели. comparable – прошлую неделю можно сравнить; иначе (источников раньше было меньше)
    это самые обсуждаемые темы недели, без роста."""
    if not items:
        return "<b>Тенденции недели</b>\n\nЗа неделю ни одна тема не стала заметно чаще, чем неделей ранее.", keyboard([])
    if comparable:
        lines = ["<b>Тенденции недели</b>", "Темы, о которых за неделю стали писать заметно чаще, чем неделей ранее. "
                 "Нажмите тему, чтобы открыть ее новости."]
        growth = lambda item: "новая тема" if item.get("change") is None else f"+{item['change']}%"
        lines += [f"• <b>{esc(item['name'])}</b>: {item['now']} статей, {growth(item)}" for item in items]
    else:
        lines = ["<b>Темы недели</b>", "О чем больше всего писали за 7 дней. Рост против прошлой недели появится, "
                 "когда наберутся две полные недели сбора. Нажмите тему, чтобы открыть ее новости."]
        lines += [f"• <b>{esc(item['name'])}</b>: {item['now']} статей" for item in items]
    rows = [[(item["name"][:40], f"h:t:{item['id']}")] for item in items]
    return "\n".join(lines), keyboard(rows)


def days(items: list[dict]) -> tuple[str, InlineKeyboardMarkup]:
    if not items:
        return "<b>Сводки за прошлые дни</b>\n\nПрошлых дней со статьями пока нет.", keyboard([])
    rows = [[(f"{texts.day_label(date.fromisoformat(item['date']))}: {item['total']} статей, важных {item['high']}",
              f"h:d:{item['date']}")] for item in items]
    return "<b>Сводки за прошлые дни</b>\nВыберите день: пришлю выводы ИИ за него.", keyboard(rows)


# --- Новости ---

def feed_list(feed: Feed, page: dict, regions: dict[str, str], my_region: str, tz: tzinfo,
              today: date) -> tuple[str, InlineKeyboardMarkup]:
    total = page["total"]
    pages = feed.pages(total)
    head = [f"<b>{'Поиск' if feed.q else 'Новости'}</b> · найдено {total}"
            + (f" · страница {feed.page + 1} из {pages}" if pages > 1 else "")]
    if feed.q:
        head.append(f"Слова: «{esc(feed.q)}»")
    head.append("Отбор: " + esc(", ".join(feed.describe(regions, my_region))) + ". " + SORTS[feed.sort] + ".")
    parts = ["\n".join(head)]
    items = page["items"]
    start = feed.page * 10 + 1
    parts += [item_line(start + n, item, regions, tz, today) for n, item in enumerate(items)]
    if not items:
        parts.append("Ничего не нашлось. Измените фильтры или нажмите «Сбросить».")
    else:
        parts.append("Приоритет – важность новости для вашего региона, из 10. Нажмите номер, чтобы открыть статью.")
    rows = numbers([item["id"] for item in items], start)
    nav = []
    if feed.page > 0:
        nav.append(("◀ Назад", f"f:pg:{feed.page - 1}"))
    if feed.page + 1 < pages:
        nav.append(("Вперед ▶", f"f:pg:{feed.page + 1}"))
    rows.append(nav)
    rows.append([(f"Фильтры ({feed.filters})" if feed.filters else "Фильтры", "f:menu"),
                 (SORTS["important" if feed.sort == "new" else "new"], "f:sort")])
    extra = []
    if feed.q:
        extra.append(("Убрать поиск", "f:noq"))
    if feed.filters:
        extra.append(("Сбросить", "f:reset"))
    rows.append(extra)
    return "\n\n".join(parts), keyboard(rows)


FILTER_TITLES = {"period": "Период", "min": "Важность", "region": "Регион", "topic": "Тема", "source": "Источник",
                 "abroad": "Зарубежье"}


def filter_menu(feed: Feed, regions: dict[str, str], my_region: str) -> tuple[str, InlineKeyboardMarkup]:
    region = "любой"
    if feed.region:
        code = my_region if feed.region == "mine" else feed.region
        region = regions.get(code, code) + (" (мой)" if feed.region == "mine" else "")
    source = "все"
    if feed.source:
        source = SCOPES[feed.source].lower() if feed.source in SCOPES else feed.source_name or feed.source
    lines = [
        "<b>Фильтры новостей</b>",
        f"Период: {PERIODS[feed.period][0].lower()}",
        f"Важность: {IMPORTANCE[feed.min].lower()}, " + ("для всей страны" if feed.general else "для моего региона"),
        f"Регион: {esc(region)}",
        f"Тема: {esc(feed.topic_name) if feed.topic is not None else 'любая'}",
        f"Источник: {esc(source)}",
        f"Зарубежье: {ABROAD[feed.abroad].lower()}",
    ]
    rows = [[("Период", "fo:period"), ("Важность", "fo:min")],
            [("Регион", "fo:region"), ("Тема", "fo:topic")],
            [("Источник", "fo:source"), ("Зарубежье", "fo:abroad")],
            [("Сбросить все", "f:reset"), ("Показать новости", "f:show")]]
    return "\n".join(lines), keyboard(rows)


BACK_TO_FILTERS = ("« К фильтрам", "f:menu")


def filter_options(name: str, feed: Feed, my_region_name: str = "", topics: list[dict] | None = None,
                   sources: list[dict] | None = None) -> tuple[str, InlineKeyboardMarkup]:
    rows: list[list[Button]] = []
    text = f"<b>{FILTER_TITLES[name]}</b>"
    if name == "period":
        rows = [[(mark(feed.period == key, label), f"fs:period:{key}")] for key, (label, _) in PERIODS.items()]
    elif name == "min":
        rows = [[(mark(feed.min == key, label), f"fs:min:{key}")] for key, label in IMPORTANCE.items()]
        rows += [[(mark(not feed.general, "Для моего региона"), "fs:gen:0"),
                  (mark(feed.general, "Для всей страны"), "fs:gen:1")]]
        text += "\nВажность считать для моего региона (новости о нем важнее) или для всей страны."
    elif name == "region":
        rows = [[(mark(not feed.region, "Любой регион"), "fs:region:-")],
                [(mark(feed.region == "mine", f"Мой регион: {my_region_name}"), "fs:region:mine")],
                [("Выбрать другой регион…", "rd:f")]]
    elif name == "topic":
        text += "\nТемы выделяет система по текстам статей, сначала самые частые за выбранный период."
        rows = [[(mark(feed.topic is None, "Любая тема"), "fs:topic:-")]]
        rows += [[(mark(feed.topic == topic["id"], f"{topic['name']} ({topic['count']})"[:60]), f"fs:topic:{topic['id']}")]
                 for topic in (topics or [])[:TOPICS_SHOWN]]
    elif name == "source":
        rows = [[(mark(not feed.source, "Все источники"), "fs:src:-")],
                [(mark(feed.source == key, label), f"fs:src:{key}") for key, label in SCOPES.items()]]
        shown = (sources or [])[:SOURCES_SHOWN]
        buttons = [(mark(feed.source == str(source["id"]), source["name"][:30]), f"fs:src:{source['id']}")
                   for source in shown]
        rows += [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    elif name == "abroad":
        rows = [[(mark(feed.abroad == key, label), f"fs:abroad:{key or '-'}")] for key, label in ABROAD.items()]
    rows.append([BACK_TO_FILTERS])
    return text, keyboard(rows)


# --- выбор региона: федеральный округ, потом регион. ctx: f – фильтр ленты, s – мой регион в настройках ---

def districts(regions: list[dict], ctx: str) -> tuple[str, InlineKeyboardMarkup]:
    names = sorted({region["federal_district"] for region in regions})
    rows = [[(f"{name} федеральный округ", f"rd:{ctx}:{n}")] for n, name in enumerate(names)]
    if ctx == "s":
        rows.insert(0, [("По умолчанию", "rr:s:-")])
        rows.append([("« К настройкам", "set:show")])
    else:
        rows.append([BACK_TO_FILTERS])
    return "<b>Выберите федеральный округ</b>", keyboard(rows)


def district_regions(regions: list[dict], ctx: str, index: int) -> tuple[str, InlineKeyboardMarkup]:
    names = sorted({region["federal_district"] for region in regions})
    district = names[index] if 0 <= index < len(names) else names[0]
    chosen = sorted((region for region in regions if region["federal_district"] == district), key=lambda r: r["name"])
    buttons = [(region["name"][:32], f"rr:{ctx}:{region['code']}") for region in chosen]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([("« Округа", f"rd:{ctx}")])
    return f"<b>{esc(district)} федеральный округ</b>\nВыберите регион.", keyboard(rows)


# --- Статья ---

def article(item: dict, regions: dict[str, str], tz: tzinfo, today: date,
            cabinet_url: str = "") -> tuple[str, InlineKeyboardMarkup]:
    lines = [f"<b>{esc(item['title'])}</b>",
             f"{esc(item.get('source'))} · {texts.when(item['published_at'], tz, today)}"]
    mine, general = item.get("my_priority_score"), item.get("priority_score")
    if mine or general:
        # «для вас» – по задаче, региону и сфере пользователя; важность – значимость события, одна для всех
        scores = []
        if mine:
            scores.append(f"Для вас: {mine} из 10")
        if general:
            scores.append(f"Важность: {general} из 10")
        lines.append(" · ".join(scores))
    reasons = item.get("priority_reasons") or []
    if reasons:
        lines.append("<i>Почему: " + esc("; ".join(reasons)) + "</i>")
    about = []
    if item.get("regions"):
        about.append("Регионы: " + esc(", ".join(regions.get(code, code) for code in item["regions"])))
    if item.get("topics"):
        about.append("Темы: " + esc(", ".join(topic["name"] for topic in item["topics"])))
    if about:
        lines.append(" · ".join(about))
    summary = (item.get("summary") or item.get("excerpt") or "").strip()
    parts = ["\n".join(lines)]
    if summary:
        parts.append(esc(summary))
    if item.get("summary_issues"):
        parts.append("<i>Проверка нашла расхождения выжимки со статьей: сверьтесь с полным текстом.</i>")
    rows = [[("Полный текст", f"ab:{item['id']}"), ("Похожие", f"as:{item['id']}")],
            [("Спросить ИИ об этой статье", f"aq:{item['id']}")]]
    links = []
    if str(item.get("url", "")).startswith("http"):
        links.append(("Первоисточник", item["url"]))
    cabinet = texts.cabinet_link(cabinet_url, item["id"])
    if cabinet and cabinet.startswith("https://"):
        # Telegram не открывает кнопкой адреса без https (например, http://localhost) – тогда ссылка в тексте
        links.append(("В кабинете", cabinet))
    elif cabinet:
        parts.append(link("Открыть в кабинете", cabinet))
    rows.append(links)
    return "\n\n".join(parts), keyboard(rows)


def article_body(item: dict) -> list[str]:
    """Полный текст статьи сообщениями, не больше BODY_PARTS."""
    text = f"<b>{esc(item['title'])}</b>\n\n" + esc((item.get("content") or "").strip() or "Текста статьи нет.")
    parts = texts.split(text)
    if len(parts) > BODY_PARTS:
        parts = parts[:BODY_PARTS]
        parts[-1] += "\n\n" + "Продолжение – " + link("на сайте источника", item.get("url"))
    return parts


def similar(item: dict, tz: tzinfo, today: date) -> tuple[str, InlineKeyboardMarkup]:
    found = item.get("similar") or []
    if not found:
        return f"Похожих статей на «{esc(item['title'])}» не нашлось.", keyboard([])
    lines = [f"<b>Похожие на «{esc(item['title'])}»</b>"]
    lines += [f"<b>{n}.</b> {esc(other['title'])}\n{esc(other['source'])}, {texts.when(other['published_at'], tz, today)}"
              for n, other in enumerate(found, start=1)]
    return "\n\n".join(lines), keyboard(numbers([other["id"] for other in found]))


def alert_keyboard(item: dict) -> InlineKeyboardMarkup:
    row = [("Подробнее", f"a:{item['id']}")]
    if str(item.get("url", "")).startswith("http"):
        row.append(("Первоисточник", item["url"]))
    return keyboard([row])


def marked(titles: list[str]) -> tuple[str, InlineKeyboardMarkup]:
    lines = ["<b>Отмечено для вопроса ИИ</b>"] + [f"• {esc(title)}" for title in titles]
    lines.append("Напишите вопрос – ИИ ответит по этим статьям. Можно отметить до 3 статей.")
    return "\n".join(lines), keyboard([[("Снять отметки", "am:clear")]])


# --- Запросы жителей ---

def queries_view(moods: dict, page: dict, scope: str, period: str, sphere: str) -> tuple[str, InlineKeyboardMarkup]:
    """scope: m – мой регион, r – вся Россия; period: t, w, m; sphere: id или «-» – все."""
    place = (moods.get("region") or {}).get("name") or "вся Россия"
    parts = [f"<b>Что ищут жители: {esc(place)}</b>\n{QUERY_PERIODS[period][0]}: частые запросы о заботах жителей. "
             "Развлечения и переходы на сайты убраны."]
    if not moods.get("available", True):
        parts.append("По этому региону поисковик не дает отдельных данных – выберите «Вся Россия».")
    active = [item for item in moods.get("spheres", []) if item["queries"]]
    if active:
        parts.append("\n".join(
            f"• {esc(item['name'])}: {item['queries']} {texts_queries(item['queries'])}"
            + (f", тревожных {item['worried']}" if item["worried"] else "")
            + f" (прошлый период: {item['prev_queries']})"
            for item in active))
    items = page.get("items") or []
    for n, item in enumerate(items, start=1):
        meta = [esc((item.get("sphere") or {}).get("name") or "Другое"), texts.searches(item.get("traffic") or 0)]
        concern = texts.CONCERN.get(item.get("concern"))
        if concern:
            meta.append(concern)
        line = f"<b>{n}. «{esc(item['text'])}»</b>"
        if item.get("summary"):
            line += "\n" + esc(item["summary"])
        parts.append(line + "\n" + " · ".join(meta))
    if not items:
        parts.append("Запросов о заботах жителей за этот период нет.")
    region_flag = "m" if scope == "m" else "r"
    rows = numbers([item["id"] for item in items], prefix=f"qo:{region_flag}")
    rows.append([(mark(scope == "m", "Мой регион"), f"q:m:{period}:{sphere}"),
                 (mark(scope == "r", "Вся Россия"), f"q:r:{period}:{sphere}")])
    rows.append([(mark(period == key, label), f"q:{scope}:{key}:{sphere}") for key, (label, _) in QUERY_PERIODS.items()])
    sphere_buttons = [(mark(sphere == str(item["id"] if item["id"] is not None else 0), item["name"][:28]),
                       f"q:{scope}:{period}:{item['id'] if item['id'] is not None else 0}")
                      for item in active[:QUERY_SPHERES]]
    if sphere_buttons:
        sphere_buttons.insert(0, (mark(sphere == "-", "Все сферы"), f"q:{scope}:{period}:-"))
        rows += [sphere_buttons[i:i + 2] for i in range(0, len(sphere_buttons), 2)]
    return "\n\n".join(parts), keyboard(rows)


def texts_queries(count: int) -> str:
    n = abs(count) % 100
    last = n % 10
    if 10 < n < 20:
        return "запросов"
    return "запрос" if last == 1 else "запроса" if 2 <= last <= 4 else "запросов"


def query_detail(item: dict, tz: tzinfo, today: date) -> tuple[str, InlineKeyboardMarkup]:
    meta = [esc((item.get("sphere") or {}).get("name") or "Другое"), texts.searches(item.get("traffic") or 0)]
    concern = texts.CONCERN.get(item.get("concern"))
    if concern:
        meta.append(concern)
    first, last = date.fromisoformat(item["first_day"]), date.fromisoformat(item["last_day"])
    meta.append(texts.period_label(first, last))
    parts = [f"<b>«{esc(item['text'])}»</b>\n" + " · ".join(meta)]
    if item.get("summary"):
        parts.append(esc(item["summary"]))
    if item.get("news"):
        parts.append("<b>Почему ищут: новости, которые нашел поисковик</b>\n" + "\n".join(
            f"• {link(news['title'], news['url'])}" + (f" – {esc(news['source'])}" if news.get("source") else "")
            for news in item["news"]))
    related = item.get("related") or []
    if related:
        parts.append("<b>Похожие статьи из собранных</b>\n" + "\n".join(
            f"<b>{n}.</b> {esc(news['title'])} – {esc(news['source'])}" for n, news in enumerate(related, start=1)))
    else:
        parts.append("Похожих статей среди собранных нет.")
    return "\n\n".join(parts), keyboard(numbers([news["id"] for news in related]))


# --- Источники ---

STATE_LABELS = {"ok": "работает", "late": "задерживается", "waiting": "еще не опрашивался", "disabled": "отключен"}


def sources(items: list[dict], connected: bool) -> tuple[str, InlineKeyboardMarkup]:
    parts = ["<b>Источники</b>"]
    for title, group in (("Всероссийские", [s for s in items if not s.get("region")]),
                         ("Региональные", [s for s in items if s.get("region")])):
        if not group:
            continue
        lines = [f"<b>{title}</b>"]
        for source in group:
            line = f"• {esc(source['name'])}"
            if source.get("region"):
                line += f" ({esc(source['region']['name'])})"
            line += f" – {STATE_LABELS.get(source['state'], source['state'])}, за сутки {source['news_24h']}"
            if source.get("hidden"):
                line += ", <i>скрыт у вас</i>"
            lines.append(line)
        parts.append("\n".join(lines))
    rows: list[list[Button]] = []
    if connected:
        parts.append("Нажмите источник, чтобы скрыть его у себя или снова показывать: его статьи не попадут "
                     "в новости, главное и рассылки.")
        buttons = [(("✗ " if source.get("hidden") else CHECK) + source["name"][:28], f"s:h:{source['id']}")
                   for source in items]
        rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    else:
        parts.append("Скрывать ненужные источники можно после подключения к кабинету.")
    return "\n\n".join(parts), keyboard(rows)


# --- Настройки ---

def settings_keyboard(connected: bool, alerts: bool, digest_hour: int | None, region_name: str) -> InlineKeyboardMarkup:
    rows: list[list[Button]] = []
    if connected:
        rows.append([(f"Мой регион: {region_name}"[:60], "rd:s")])
    rows.append([(mark(alerts, "Важные новости сразу") if alerts else "Присылать важные новости сразу",
                  "alerts:off" if alerts else "alerts:on")])
    hours = [(mark(digest_hour == hour, f"{hour}:00"), f"digest:{hour}") for hour in (8, 9, 10)]
    hours.append((mark(digest_hour is None, "Без сводки"), "digest:off"))
    rows.append(hours)
    if connected:
        rows.append([("Отключить от кабинета", "unlink")])
    return keyboard(rows)

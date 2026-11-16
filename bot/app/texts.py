"""Тексты сообщений бота в разметке HTML Telegram. Только оформление, без запросов: проверяется тестами.

Теги не переходят через перевод строки, поэтому длинное сообщение можно резать по строкам (split).
"""

import html
import re
from datetime import date, datetime, tzinfo

# Telegram принимает до 4096 знаков, запас – на теги
LIMIT = 4000
SUMMARY_CHARS = 600
REGIONS_SHOWN = 2

BTN_HOME = "Главное"
BTN_NEWS = "Новости"
BTN_SEARCH = "Поиск"
BTN_QUERIES = "Запросы жителей"
BTN_SOURCES = "Источники"
BTN_SETTINGS = "Настройки"
MENU = (BTN_HOME, BTN_NEWS, BTN_SEARCH, BTN_QUERIES, BTN_SOURCES, BTN_SETTINGS)
# кнопки первой версии бота: у тех, кто давно не открывал бота, они еще на экране
OLD_DIGEST, OLD_IMPORTANT, OLD_QUERIES = "Сводка", "Важное сегодня", "Что ищут жители"

MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
          "ноября", "декабря"]

CONCERN = {1: "беспокойство", 2: "сильная тревога"}

HELP = (
    "Что я умею – кнопки внизу экрана:\n"
    f"• <b>{BTN_HOME}</b> – главное за день в вашем регионе и по стране, сводка ИИ, тенденции недели;\n"
    f"• <b>{BTN_NEWS}</b> – все новости с фильтрами: период, важность, регион, тема, источник;\n"
    f"• <b>{BTN_SEARCH}</b> – найти новости по словам;\n"
    f"• <b>{BTN_QUERIES}</b> – о чем жители спрашивают поисковик;\n"
    f"• <b>{BTN_SOURCES}</b> – откуда собираются новости;\n"
    f"• <b>{BTN_SETTINGS}</b> – мой регион, утренняя сводка и важные новости сразу.\n\n"
    "Статью открывает кнопка с ее номером под списком. Можно просто написать вопрос, например: «Что известно "
    "о ценах на бензин?» – отвечу по собранным статьям."
)
ASK_SEARCH = "Напишите слова для поиска, например: <i>цены на бензин</i>. Найду статьи, где есть все слова."
NEED_CABINET_AI = (
    "Вопросы ИИ и сводка ИИ – после подключения к кабинету: Кабинет → Telegram-бот → «Подключить». "
    "Новости, главное, поиск и запросы жителей работают и без подключения."
)
NEED_CABINET = "Это доступно после подключения к кабинету: Кабинет → Telegram-бот → «Подключить»."
OUTDATED = "Не получилось: возможно, список устарел. Откройте его заново кнопкой внизу экрана."
REGION_SAVED = "Регион сохранен в кабинете: {name}. Новости и важное теперь считаются для него."

REVOKED = (
    "Ключ бота отозван в кабинете, поэтому я работаю с регионом по умолчанию. Чтобы вернуть свой регион, "
    "подключите бота заново: Кабинет → Telegram-бот → «Подключить»."
)
BAD_KEY = (
    "Ключ не подошел: возможно, его отозвали в кабинете. Подключите бота заново: Кабинет → Telegram-бот → "
    "«Подключить»."
)
WAIT_DIGEST = "Готовлю сводку: ИИ читает самые важные статьи. Это займет до минуты."
WAIT_ANSWER = "Ищу ответ в собранных статьях..."
ONLY_TEXT = "Я понимаю только текст. Нажмите кнопку внизу или напишите вопрос."
NOT_CONNECTED = "Бот не подключен к кабинету."
UNLINKED = (
    "Бот отключен от кабинета и работает с регионом по умолчанию. Чтобы ключ больше не действовал, "
    "отзовите его в кабинете: Кабинет → Подключение ассистента."
)


def esc(text) -> str:
    return html.escape(str(text or ""), quote=False)


def link(title: str, url: str | None) -> str:
    if not url or not str(url).startswith("http"):
        return esc(title)
    return f'<a href="{html.escape(url, quote=True)}">{esc(title)}</a>'


def day_label(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]}"


def period_label(start: date, end: date) -> str:
    if start == end:
        return day_label(start)
    if (start.year, start.month) == (end.year, end.month):
        return f"{start.day}–{end.day} {MONTHS[end.month - 1]}"
    return f"{day_label(start)} – {day_label(end)}"


def cabinet_link(cabinet_url: str, news_id: int) -> str | None:
    return f"{cabinet_url.rstrip('/')}/#/event/{news_id}" if cabinet_url else None


def when(value: str, tz: tzinfo, today: date) -> str:
    moment = datetime.fromisoformat(value).astimezone(tz)
    time = moment.strftime("%H:%M")
    return time if moment.date() == today else f"{day_label(moment.date())}, {time}"


def region_names(codes: list[str], regions: dict[str, str]) -> str:
    names = [regions.get(code, code) for code in codes[:REGIONS_SHOWN]]
    more = len(codes) - REGIONS_SHOWN
    return ", ".join(names) + (f" и еще {more}" if more > 0 else "")


def score_of(item: dict) -> int | None:
    return item.get("my_priority_score") or item.get("priority_score")


def news_block(item: dict, regions: dict[str, str], tz: tzinfo, today: date, cabinet_url: str = "") -> str:
    score = score_of(item)
    head = (f"<b>{score}</b> · " if score else "") + link(item["title"], item.get("url"))
    meta = [esc(item.get("source")), when(item["published_at"], tz, today)]
    if item.get("regions"):
        meta.append(esc(region_names(item["regions"], regions)))
    lines = [head, ", ".join(meta)]
    cabinet = cabinet_link(cabinet_url, item["id"])
    if cabinet:
        lines[-1] += f" · {link('в кабинете', cabinet)}"
    return "\n".join(lines)


def news_list(title: str, items: list[dict], regions: dict[str, str], tz: tzinfo, today: date,
              cabinet_url: str = "", note: str = "") -> str:
    parts = [f"<b>{esc(title)}</b>"]
    if note:
        parts.append(esc(note))
    parts += [news_block(item, regions, tz, today, cabinet_url) for item in items]
    if items:
        parts.append("Число в начале – приоритет новости для вашего региона, из 10.")
    return "\n\n".join(parts)


def alert(item: dict, regions: dict[str, str], tz: tzinfo, today: date, cabinet_url: str = "") -> str:
    score = score_of(item)
    lines = ["<b>Важная новость</b>" + (f" · приоритет {score} из 10" if score else ""), f"<b>{esc(item['title'])}</b>"]
    summary = (item.get("summary") or item.get("excerpt") or "").strip()
    if summary:
        lines.append(esc(summary[:SUMMARY_CHARS] + ("…" if len(summary) > SUMMARY_CHARS else "")))
    reasons = item.get("priority_reasons") or []
    if reasons:
        lines.append(f"<i>Почему важно: {esc(reasons[0])}</i>")
    meta = [link(item.get("source") or "Источник", item.get("url")), when(item["published_at"], tz, today)]
    if item.get("regions"):
        meta.append(esc(region_names(item["regions"], regions)))
    cabinet = cabinet_link(cabinet_url, item["id"])
    if cabinet:
        meta.append(link("в кабинете", cabinet))
    lines.append(" · ".join(meta))
    return "\n".join(lines)


def more_alerts(count: int) -> str:
    return f"И еще важных новостей: {count}. Все – по кнопке «{BTN_HOME}» → «Важное сегодня»."


DIGEST_SECTIONS = [("main", "Главное"), ("task_points", "Для вашей задачи"), ("region_points", None),
                   ("trends", "Тенденции"),
                   ("watch", "На что обратить внимание")]


def digest(data: dict, period: str, cabinet_url: str = "", note: str = "") -> str:
    parts = [f"<b>Сводка за {esc(period)}</b>"]
    if note:
        parts.append(esc(note))
    articles = data.get("articles") or []
    if not articles:
        parts.append("За этот период важных статей нет.")
        return "\n\n".join(parts)
    if not data.get("available"):
        # причина, если она известна (например, исчерпан дневной лимит ИИ), иначе общая фраза
        parts.append(f"{data['note']} Ниже – самые важные статьи периода." if data.get("note")
                     else "ИИ сейчас не составил выводы. Ниже – самые важные статьи периода.")
    region = (data.get("region") or {}).get("name")
    for key, title in DIGEST_SECTIONS:
        points = data.get(key) or []
        if not points:
            continue
        title = title or (f"Для региона: {region}" if region else "Для региона")
        lines = [f"<b>{esc(title)}</b>"]
        for point in points:
            refs = ", ".join(str(n) for n in point.get("refs") or [])
            lines.append(f"• {esc(point['text'])}" + (f" [{refs}]" if refs else ""))
        parts.append("\n".join(lines))
    lines = ["<b>Статьи</b>"]
    for article in articles:
        title = link(article["title"], article.get("url"))
        cabinet = cabinet_link(cabinet_url, article["id"])
        lines.append(f"{article['n']}. {title} – {esc(article.get('source'))}"
                     + (f" · {link('в кабинете', cabinet)}" if cabinet else ""))
    parts.append("\n".join(lines))
    return "\n\n".join(parts)


def searches(count: int) -> str:
    n = abs(count) % 100
    last = n % 10
    word = "поисков" if 10 < n < 20 else "поиск" if last == 1 else "поиска" if 2 <= last <= 4 else "поисков"
    return f"≈ {count:,} {word}".replace(",", " ")


def queries(page: dict, region_name: str, period: str) -> str:
    parts = [f"<b>Что ищут жители: {esc(region_name)}</b>\nЧастые запросы о заботах жителей за {esc(period)}."]
    items = page.get("items") or []
    if not items:
        parts.append("Среди частых запросов за этот период нет запросов о заботах жителей.")
        return "\n\n".join(parts)
    for item in items:
        lines = [f"<b>«{esc(item['text'])}»</b>"]
        if item.get("summary"):
            lines.append(esc(item["summary"]))
        meta = [esc((item.get("sphere") or {}).get("name") or "Другое"), searches(item.get("traffic") or 0)]
        concern = CONCERN.get(item.get("concern"))
        if concern:
            meta.append(concern)
        lines.append(" · ".join(meta))
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def settings(connected: bool, email: str | None, region_name: str, alerts: bool, digest_hour: int | None) -> str:
    lines = ["<b>Настройки</b>"]
    if connected:
        lines.append(f"Подключен к кабинету: {esc(email or 'да')}")
    else:
        lines.append("Не подключен к кабинету: работаю с регионом по умолчанию. Подключить – в кабинете: "
                     "Кабинет → Telegram-бот → «Подключить».")
    lines.append(f"Регион: {esc(region_name)}")
    lines.append("Важные новости сразу: " + ("присылаю днем, как только они выходят" if alerts else "не присылаю"))
    lines.append("Утренняя сводка: " + (f"в {digest_hour}:00" if digest_hour is not None else "не присылаю"))
    return "\n".join(lines)


def greeting(connected: bool, email: str | None, region_name: str) -> str:
    if connected:
        head = f"Бот подключен к кабинету {esc(email)}. Ваш регион: {esc(region_name)}."
    else:
        head = (
            "Я присылаю главное из новостей и отвечаю на вопросы по собранным статьям.\n"
            f"Сейчас регион по умолчанию: {esc(region_name)}. Чтобы я учитывал ваш регион, подключите меня "
            "в кабинете: Кабинет → Telegram-бот → «Подключить»."
        )
    return head + "\n\n" + HELP


def markdown(text: str) -> str:
    """Ответ модели в Markdown → HTML Telegram: жирный, заголовки и списки, остальное как текст."""
    lines = []
    for line in esc(text.strip()).split("\n"):
        heading = re.match(r"\s*#{1,6}\s+(.*)", line)
        if heading:
            line = f"<b>{heading.group(1).strip()}</b>"
        line = re.sub(r"^(\s*)[-*]\s+", r"\1• ", line)
        line = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", line)
        lines.append(line)
    return "\n".join(lines)


def answer(text: str, sources: list[dict], cabinet_url: str = "") -> str:
    parts = [markdown(text) or "Ассистент не нашел ответа. Попробуйте спросить иначе."]
    if sources:
        lines = ["<b>Источники</b>"]
        for source in sources:
            url = source.get("url") if source.get("kind") == "web" else cabinet_link(cabinet_url, source.get("id"))
            lines.append(f"{source.get('n')}. {link(source.get('title') or '', url)} – {esc(source.get('source'))}")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def split(text: str, limit: int = LIMIT) -> list[str]:
    """Сообщение по частям не длиннее limit: по абзацам, длинный абзац – по строкам."""
    pieces: list[str] = []
    current = ""
    for paragraph in text.split("\n\n"):
        for chunk in [paragraph] if len(paragraph) <= limit else _lines(paragraph, limit):
            candidate = f"{current}\n\n{chunk}" if current else chunk
            if len(candidate) <= limit:
                current = candidate
            else:
                pieces.append(current)
                current = chunk
    if current:
        pieces.append(current)
    return pieces or [""]


def _lines(paragraph: str, limit: int) -> list[str]:
    chunks, current = [], ""
    for line in paragraph.split("\n"):
        while len(line) > limit:
            # строка длиннее сообщения бывает только у текста модели: режем как есть
            chunks.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) <= limit:
            current = candidate
        else:
            chunks.append(current)
            current = line
    if current:
        chunks.append(current)
    return chunks

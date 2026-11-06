"""Сохраненная копия статьи, текст которой пришел в RSS-ленте (РБК): элемент ленты <item>, а не страница сайта.

Браузер показал бы такой XML одной строкой (#30, п.9), поэтому для «Сохраненного оригинала» из него
собирается простая страница: заголовок, дата, картинка, абзацы текста и ссылка на первоисточник.
"""

import html
import re

ITEM = re.compile(rb"^\s*<item[\s>]")
CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.DOTALL)
ENCLOSURE = re.compile(r"<enclosure\b[^>]*>")

PAGE = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
body {{ font: 16px/1.6 system-ui, sans-serif; max-width: 760px; margin: 32px auto; padding: 0 16px; color: #0b1530; }}
img {{ display: block; max-width: 100%; height: auto; border-radius: 8px; }}
.note {{ color: #5a6a8c; font-size: 14px; }}
</style>
</head>
<body>
<p class="note">Сохраненная копия из RSS-ленты: страницу статьи collector не скачивал, текст пришел в ленте.</p>
<h1>{title}</h1>
<p class="note">{published} · <a href="{url}" target="_blank" rel="noopener noreferrer">первоисточник</a></p>
{image}{body}
</body>
</html>
"""


def is_feed_item(raw: bytes) -> bool:
    return bool(ITEM.match(raw))


def field(item: str, tag: str) -> str:
    """Текст поля элемента ленты; tag – регулярное выражение для имени тега (бывает с префиксом rbc_news:)."""
    match = re.search(rf"<({tag})(?:\s[^>]*)?>(.*?)</\1>", item, re.DOTALL)
    return html.unescape(CDATA.sub(r"\1", match.group(2))).strip() if match else ""


def paragraphs(text: str) -> list[str]:
    """Абзацы текста: в некоторых лентах в поле HTML, тогда от него остаются только переводы строк."""
    text = re.sub(r"(?i)<br\s*/?>|</p>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return [line.strip() for line in text.splitlines() if line.strip()]


def image_url(item: str) -> str | None:
    """Картинка из enclosure с типом image/*."""
    for tag in ENCLOSURE.findall(item):
        url = re.search(r'url="([^"]+)"', tag)
        kind = re.search(r'type="([^"]+)"', tag)
        if url and kind and kind.group(1).startswith("image/"):
            return html.unescape(url.group(1))
    return None


def render(raw: bytes, url: str) -> bytes:
    item = raw.decode("utf-8", "replace")
    title = field(item, "title")
    text = field(item, r"[\w-]+:full-text") or field(item, "description")
    image = image_url(item)
    return PAGE.format(
        title=html.escape(title),
        published=html.escape(field(item, "pubDate")),
        url=html.escape(url),
        image=f'<p><img src="{html.escape(image)}" alt="" referrerpolicy="no-referrer"></p>\n' if image else "",
        body="\n".join(f"<p>{html.escape(paragraph)}</p>" for paragraph in paragraphs(text)),
    ).encode()

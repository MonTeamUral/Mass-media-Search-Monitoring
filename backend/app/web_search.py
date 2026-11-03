"""ТЕСТОВАЯ ВЕРСИЯ: поиск в интернете для чата ассистента.

Поиск идет через SearXNG (сервис searxng в docker-compose.live-demo.yml): он опрашивает несколько поисковиков
и отдает результаты в JSON. С первых страниц выдачи берется основной текст, чтобы модель могла объяснить то,
чего нет в собранных статьях. Если страница не открылась, остается короткий фрагмент из выдачи поисковика.
"""

import asyncio
import logging
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx
import trafilatura

from app.config import settings

logger = logging.getLogger(__name__)

# сколько результатов получает модель и сколько символов текста с каждой страницы
RESULTS = 4
PAGE_CHARS = 2500
SEARCH_TIMEOUT = 15
PAGE_TIMEOUT = 8
# страницы больше этого не разбираются: скорее всего, это файлы, а не статьи
PAGE_MAX_BYTES = 3_000_000
USER_AGENT = "Mozilla/5.0 (compatible; MSMMAssistant/0.1; educational project)"


@dataclass
class WebResult:
    title: str
    url: str
    text: str

    @property
    def site(self) -> str:
        return (urlparse(self.url).hostname or "").removeprefix("www.")


async def search(query: str) -> list[WebResult]:
    """Результаты поиска с текстом страниц. Пустой список, если поиск выключен или не ответил."""
    if not settings.search_url:
        return []
    try:
        async with httpx.AsyncClient(timeout=SEARCH_TIMEOUT) as client:
            response = await client.get(
                settings.search_url.rstrip("/") + "/search",
                params={"q": query, "format": "json", "language": "ru-RU"},
                # без адреса клиента SearXNG пишет в журнал ошибку на каждый запрос
                headers={"X-Real-IP": "127.0.0.1"},
            )
            response.raise_for_status()
            items = response.json().get("results", [])
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("Поиск в интернете не ответил: %s", error)
        return []

    found = [
        WebResult(title=(item.get("title") or "").strip(), url=item["url"], text=(item.get("content") or "").strip())
        for item in items
        if str(item.get("url", "")).startswith(("http://", "https://"))
    ][:RESULTS]
    async with httpx.AsyncClient(timeout=PAGE_TIMEOUT, follow_redirects=True,
                                 headers={"User-Agent": USER_AGENT}) as client:
        texts = await asyncio.gather(*(page_text(client, result.url) for result in found))
    for result, text in zip(found, texts):
        if len(text) > len(result.text):
            result.text = text
        result.text = result.text[:PAGE_CHARS]
    return [result for result in found if result.text]


async def page_text(client: httpx.AsyncClient, url: str) -> str:
    """Основной текст страницы без меню, рекламы и комментариев или пустая строка."""
    try:
        response = await client.get(url)
        response.raise_for_status()
    except httpx.HTTPError:
        return ""
    if "html" not in response.headers.get("content-type", "") or len(response.content) > PAGE_MAX_BYTES:
        return ""
    # байты, а не response.text: кодировку страницы trafilatura определяет сам, в том числе windows-1251.
    # Разбор занимает до десятых долей секунды, поэтому в отдельном потоке
    text = await asyncio.to_thread(trafilatura.extract, response.content,
                                   include_comments=False, include_tables=False)
    return text or ""

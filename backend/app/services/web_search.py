"""Поиск в интернете для чата ассистента.

Поиск идет через SearXNG (сервис searxng в docker-compose.live-demo.yml): он опрашивает несколько поисковиков
и отдает результаты в JSON. С первых страниц выдачи берется основной текст и дата публикации, чтобы модель
могла объяснить то, чего нет в собранных статьях. Если страница не открылась, остается короткий фрагмент
из выдачи поисковика.

В ответ попадают только сайты из списков: официальные (госорганы, регуляторы, биржи), СМИ (крупные издания
и информагентства) и справочные (Википедия, Консультант, Гарант). Официальные идут первыми. Все остальное,
в том числе соцсети, форумы и незнакомые сайты, отбрасывается. Безопасный поиск в SearXNG включен строго.
"""

import asyncio
import re
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

import htmldate
import httpx
import trafilatura

from app.config import settings

logger = logging.getLogger(__name__)

# сколько результатов получает модель, из скольких первых результатов выдачи они выбираются
# и сколько символов текста берется с каждой страницы
RESULTS = 4
CANDIDATES = 10
PAGE_CHARS = 2500
SEARCH_TIMEOUT = 15
PAGE_TIMEOUT = 8
# страницы больше этого не разбираются: скорее всего, это файлы, а не статьи
PAGE_MAX_BYTES = 3_000_000
# страница старше этого помечается для модели как, возможно, устаревшая
OLD_AFTER = timedelta(days=365)
# дата, найденная в тексте страницы, а не в разметке, раньше этой считается ошибкой
GUESS_MIN_DATE = "2010-01-01"
USER_AGENT = "Mozilla/5.0 (compatible; MSMMAssistant/0.1; educational project)"

OFFICIAL, MEDIA, REFERENCE = "official", "media", "reference"
TRUST_LABELS = {OFFICIAL: "официальный сайт", MEDIA: "СМИ", REFERENCE: "справочный сайт"}

# В ответ попадают только сайты из списков ниже: официальные, СМИ и справочные. Раньше незнакомые сайты
# проходили как «прочие», и по запросу про НДФЛ в источники попал порносайт ujizz.xxx (поисковики подмешивают
# такой мусор в выдачу). Новый сайт добавляется в список вручную, после проверки.
# Домены сравниваются вместе с поддоменами: rbc.ru подходит и для quote.rbc.ru
OFFICIAL_DOMAINS = {
    "gov.ru",  # федеральные органы власти: minfin.gov.ru, economy.gov.ru, rosstat.gov.ru, nalog.gov.ru и другие
    "cbr.ru", "government.ru", "kremlin.ru", "fedstat.ru", "gks.ru",
    "midural.ru",  # правительство Свердловской области и его министерства
    "khogov.ru",  # губернатор и правительство Херсонской области
    "moex.com", "spbexchange.ru",
}
MEDIA_DOMAINS = {
    "rbc.ru", "kommersant.ru", "vedomosti.ru", "interfax.ru", "tass.ru", "ria.ru", "1prime.ru", "iz.ru", "rg.ru",
    "forbes.ru", "frankmedia.ru", "banki.ru", "finmarket.ru", "expert.ru", "bfm.ru", "lenta.ru", "gazeta.ru",
    "e1.ru", "74.ru", "72.ru", "59.ru", "ufa1.ru", "ngs.ru", "ura.news", "ura.ru", "znak.com", "dk.ru",
    "fontanka.ru", "cnews.ru", "pnp.ru", "vesti.ru", "interfax-russia.ru", "uralpress.ru",
    # региональные СМИ из источников сбора: свой источник в каждом регионе (миграция 20261109000001)
    "ngs22.ru", "ngs24.ru", "ngs42.ru", "ngs55.ru", "ngs70.ru", "14.ru", "116.ru", "izh1.ru", "93.ru", "26.ru", "29.ru",
    "v1.ru", "35.ru", "ircity.ru", "43.ru", "45.ru", "48.ru", "51.ru", "nn.ru", "53.ru", "56.ru", "60.ru", "161.ru",
    "ya62.ru", "63.ru", "164.ru", "68.ru", "71.ru", "chita.ru", "76.ru", "msk1.ru", "86.ru", "89.ru",
    "sovetskaya-adygeya.ru", "ulanmedia.ru", "riadagestan.ru", "kbpravda.ru", "riakalm.ru", "denresp.ru",
    "ptzgovorit.ru", "komiinform.ru", "pg12.ru", "izvmor.ru", "alaniatv.ru", "tuvapravda.ru", "abakan-news.ru",
    "grozny-inform.ru", "pg21.ru", "primamedia.ru", "todaykhv.ru", "portamur.ru", "a24.press", "belpressa.ru",
    "bryansktoday.ru", "zebra-tv.ru", "riavrn.ru", "ivteleradio.ru", "newkaliningrad.ru", "nikatv.ru", "kamtoday.ru",
    "k1news.ru", "46tv.ru", "47news.ru", "magadanmedia.ru", "mosregtoday.ru", "orelgrad.ru", "penzavzglyad.ru",
    "sakhalinmedia.ru", "smolgazeta.ru", "tverlife.ru", "mosaica.ru", "eaomedia.ru", "sevastopol.su",
    # новостные разделы больших порталов: перепечатывают материалы СМИ
    "finance.rambler.ru", "news.rambler.ru", "finance.mail.ru", "news.mail.ru",
}
# справочники: определения терминов и тексты законов
REFERENCE_DOMAINS = {"wikipedia.org", "consultant.ru", "garant.ru"}
# Запасной фильтр на случай, если списки расширят: взрослые сайты и казино не проходят никогда
ADULT_ZONES = (".xxx", ".porn", ".sex", ".adult", ".sexy")
ADULT_WORDS = re.compile(r"porn|xxx|jizz|hentai|escort|casino|порно|секс|эрот|казино|интим", re.IGNORECASE)
BLOCKED_DOMAINS = {
    "vk.com", "vk.ru", "ok.ru", "t.me", "telegram.me", "dzen.ru", "zen.yandex.ru", "youtube.com", "youtu.be",
    "rutube.ru", "pikabu.ru", "otvet.mail.ru", "reddit.com", "facebook.com", "instagram.com", "x.com",
    "twitter.com", "tiktok.com", "smart-lab.ru", "vc.ru", "habr.com", "livejournal.com", "teletype.in",
    "dtf.ru", "thequestion.ru", "quora.com",
}
# разделы с записями пользователей на сайтах, которые в целом не блокируются
BLOCKED_PATHS = {"tbank.ru": "/invest/social", "tinkoff.ru": "/invest/social", "banki.ru": "/forum",
                 "yandex.ru": "/q/"}


@dataclass
class WebResult:
    title: str
    url: str
    text: str
    trust: str
    published: date | None = None

    @property
    def site(self) -> str:
        return (urlparse(self.url).hostname or "").removeprefix("www.")

    @property
    def old(self) -> bool:
        return self.published is not None and date.today() - self.published > OLD_AFTER


def matches(host: str, domains) -> str | None:
    """Домен из списка, которому принадлежит адрес (с поддоменами), или None."""
    return next((domain for domain in domains if host == domain or host.endswith("." + domain)), None)


def trust_of(url: str, title: str = "") -> str | None:
    """Надежность сайта или None, если сайт отбрасывается: его нет в списках или он для взрослых."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host.endswith(ADULT_ZONES) or ADULT_WORDS.search(f"{host} {parsed.path} {title}"):
        return None
    if matches(host, BLOCKED_DOMAINS):
        return None
    blocked_path = BLOCKED_PATHS.get(matches(host, BLOCKED_PATHS) or "")
    if blocked_path and parsed.path.startswith(blocked_path):
        return None
    if matches(host, OFFICIAL_DOMAINS):
        return OFFICIAL
    if matches(host, MEDIA_DOMAINS):
        return MEDIA
    return REFERENCE if matches(host, REFERENCE_DOMAINS) else None


def parse_date(value) -> date | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)[:10]).date()
    except ValueError:
        return None


async def search(query: str) -> list[WebResult]:
    """Результаты поиска с текстом страниц. Пустой список, если поиск выключен или не ответил."""
    if not settings.web_search_url:
        return []
    try:
        async with httpx.AsyncClient(timeout=SEARCH_TIMEOUT) as client:
            response = await client.get(
                settings.web_search_url.rstrip("/") + "/search",
                params={"q": query, "format": "json", "language": "ru-RU"},
                # без адреса клиента SearXNG пишет в журнал ошибку на каждый запрос
                headers={"X-Real-IP": "127.0.0.1"},
            )
            response.raise_for_status()
            items = response.json().get("results", [])
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("Поиск в интернете не ответил: %s", error)
        return []

    candidates = []
    for item in items:
        url = str(item.get("url", ""))
        title = (item.get("title") or "").strip()
        trust = trust_of(url, title) if url.startswith(("http://", "https://")) else None
        if trust is None:
            continue
        candidates.append(WebResult(title=title, url=url,
                                    text=(item.get("content") or "").strip(), trust=trust,
                                    published=parse_date(item.get("publishedDate"))))
        if len(candidates) == CANDIDATES:
            break
    # официальные сайты и СМИ вперед, внутри одной надежности порядок поисковика
    order = {OFFICIAL: 0, MEDIA: 1, REFERENCE: 2}
    found = sorted(candidates, key=lambda result: order[result.trust])[:RESULTS]

    async with httpx.AsyncClient(timeout=PAGE_TIMEOUT, follow_redirects=True,
                                 headers={"User-Agent": USER_AGENT}) as client:
        pages = await asyncio.gather(*(page_text(client, result.url) for result in found))
    for result, (text, published) in zip(found, pages):
        if len(text) > len(result.text):
            result.text = text
        result.text = result.text[:PAGE_CHARS]
        result.published = published or result.published
    return [result for result in found if result.text]


async def page_text(client: httpx.AsyncClient, url: str) -> tuple[str, date | None]:
    """Основной текст страницы без меню, рекламы и комментариев и дата публикации, если они нашлись."""
    try:
        response = await client.get(url)
        response.raise_for_status()
    except httpx.HTTPError:
        return "", None
    if "html" not in response.headers.get("content-type", "") or len(response.content) > PAGE_MAX_BYTES:
        return "", None
    # разбор занимает до десятых долей секунды, поэтому в отдельном потоке
    return await asyncio.to_thread(extract, response.content)


def extract(content: bytes) -> tuple[str, date | None]:
    """Текст и дата публикации страницы.

    Байты, а не текст: кодировку страницы trafilatura определяет сам, в том числе windows-1251.
    Дата сначала берется из разметки (метатеги, schema.org). Если там ее нет, htmldate ищет дату в тексте
    страницы, но так легко ошибиться: на страницах Минфина и словарей он находил 1998 и 1996 год (год
    основания, копирайт). Поэтому такая дата берется, только если она не раньше GUESS_MIN_DATE и не 1 января:
    так выглядит год из строки «© 2026».
    """
    document = trafilatura.bare_extraction(content, with_metadata=True, include_comments=False,
                                           include_tables=False,
                                           date_extraction_params={"extensive_search": False, "original_date": True})
    if document is None:
        return "", None
    published = parse_date(document.date)
    if published is None:
        guessed = parse_date(htmldate.find_date(content, extensive_search=True, original_date=True,
                                                min_date=GUESS_MIN_DATE))
        if guessed and (guessed.month, guessed.day) != (1, 1):
            published = guessed
    return document.text or "", published

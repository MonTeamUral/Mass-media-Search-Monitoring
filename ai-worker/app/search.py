"""Разметка поисковых запросов жителей (#33): отсев мусора и настроения по сферам жизни.

Collector собирает взлетевшие запросы (search_queries). Здесь каждые несколько минут берутся неразмеченные:
1. без модели: адрес сайта – переход на сайт. Запросы со словами-фильтрами (search_stoplist) не берутся вовсе:
   кабинет скрывает их при чтении, а если слово убрать из фильтров, запрос разметит модель;
2. модель пачками по несколько запросов: вид запроса, сфера жизни (search_spheres), тревожность и пояснение;
3. вектор запроса с пояснением – по нему кабинет находит похожие статьи.
"""

import json
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from app.errors import AuthError, BadResponseError, BudgetExceeded, ModelPaused, PermanentError, TransientError

logger = logging.getLogger(__name__)

# версия вопросов разметки запросов: при смене вопросов запросы размечаются заново
SEARCH_VERSION = 6
KINDS = ("mood", "event", "entertainment", "navigation", "other")
# Из чего выбирает модель: переход на сайт она называла и обычные слова («вокзал», «дорожный знак»),
# а переходы на сайты надежно ловят правила без модели – адрес сайта и слова-фильтры
MODEL_KINDS = ("mood", "event", "entertainment", "other")
CONCERN = {"calm": 0, "worry": 1, "alarm": 2}
NO_SPHERE = "нет"
MAX_NEWS = 3
MAX_SUMMARY_CHARS = 200

# адрес сайта в запросе: «vk.com», «www ...», «https ...»
SITE = re.compile(r"(?:^|\s)(?:www|https?)(?:\s|\.|$)|\.(?:ru|com|net|org|рф|su|io|me)(?:\s|/|$)")

SYSTEM_PROMPT = """Ты аналитик регионального органа власти. Тебе дают поисковые запросы жителей России, которые резко
выросли в поисковике, и новости, которыми поисковик объясняет всплеск. Для каждого запроса с номером n ответь:
kind – что стоит за запросом:
mood – заботы и нужды самих жителей: цены, деньги, работа и зарплаты, жилье и ЖКХ, кредиты и вклады, пенсии
и пособия, налоги и штрафы, здоровье, транспорт, безопасность жителей, условия для бизнеса. Люди ищут,
как это касается их самих;
event – интерес к громкой новости, которая прямо не касается денег и быта жителей: политика, заявления,
события за рубежом и в других странах (даже о ценах и торговле), происшествия в других местах;
entertainment – спорт, матчи, бои и поединки (бокс, ММА), кино, сериалы, игры, знаменитости, их жизнь и смерть,
праздники, приметы, гороскопы;
other – все остальное: природа и животные, наука, история, бытовые вопросы без связи с новостями.
Смотри прежде всего на новости: запрос из одного слова («газ», «деньги») относится к тому, о чем новости.
Если новости о другой стране или с сайтов другой страны (в скобках сайт: .ua – Украина, .by – Беларусь,
.kz – Казахстан) – это event, даже если в них штрафы, цены, налоги, призыв или угроза людям: это не заботы
жителей России.
sphere – для mood сфера жизни строго из списка ниже, по названию; для остальных видов – «нет».
concern – для mood: calm – спокойный интерес; worry – беспокойство (рост цен, долги, увольнения, штрафы,
задержки выплат); alarm – сильная тревога у многих людей (отключения, невыплаты, дефицит, угроза жизни).
Для остальных видов – calm.
summary – сначала напиши, о чем новости и что именно ищут люди, одной короткой фразой, без оценки
тревожности. Не выдумывай того, чего нет в новостях. Вид запроса выбирай уже по этой фразе.
Примеры:
«ипотека», новость «Ипотека рухнула почти вдвое в октябре» – mood, Жилье и ЖКХ, worry.
«деньги», новость «Пенсионерам посоветовали не класть на вклад деньги родственников» – mood, Кредиты и сбережения, calm.
«опасное вождение», новость «В Госдуме предложили отказаться от штрафов за опасное вождение» – mood, Налоги и штрафы, calm.
«германия», новость о поставках оружия Украине – event.
«газ», новость «В Турции посчитали российский газ слишком дорогим» – event.
«блокпост», новости «ТЦК изменили тактику на блокпостах: кому будут вручать повестки» (fakty.ua) – event:
это события на Украине.
«медвежьи», новость «Почему медведи не впали в спячку» – other.
«енисей динамо» – entertainment. «лидия шукшина», новость о смерти актрисы – entertainment.
«бой», новость «Емельяненко согласился на показательный бой с Хабибом» – entertainment: это спорт, а не угроза.
«7 ноября праздник» – entertainment.

Сферы (название: о чем):
{spheres}"""


@dataclass
class Sphere:
    id: int
    name: str
    hint: str = ""


@dataclass
class QueryRow:
    id: int
    text: str
    # новости, которыми источник объясняет всплеск: [{"title": ..., "url": ..., "source": ...}]
    context: list[dict] = field(default_factory=list)


@dataclass
class QueryLabel:
    kind: str
    sphere_id: int | None = None
    concern: int | None = None
    summary: str | None = None


def is_site(text: str) -> bool:
    return bool(SITE.search(text))


def response_schema(sphere_names: list[str]) -> dict:
    item = {
        "type": "object",
        "properties": {
            "n": {"type": "integer"},
            # пояснение – раньше вида: модель сначала пишет, о чем новости, и только потом решает, что это.
            # Маленькие модели так ошибаются заметно реже (бой боксеров – не угроза жителям)
            "summary": {"type": "string"},
            "kind": {"type": "string", "enum": list(MODEL_KINDS)},
            "sphere": {"type": "string", "enum": [*sphere_names, NO_SPHERE]},
            "concern": {"type": "string", "enum": list(CONCERN)},
        },
        "required": ["n", "summary", "kind", "sphere", "concern"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"items": {"type": "array", "items": item}},
        "required": ["items"],
        "additionalProperties": False,
    }


def system_prompt(spheres: list[Sphere]) -> str:
    return SYSTEM_PROMPT.format(spheres="\n".join(f"{sphere.name}: {sphere.hint}" for sphere in spheres))


def news_host(item: dict) -> str:
    """Сайт новости: news.example.ru для https://news.example.ru/... ; пусто, если адреса нет."""
    return urlparse(str(item.get("url") or "")).hostname or ""


def foreign_news(row: QueryRow, tlds: tuple[str, ...]) -> bool:
    """Все новости-пояснения – с сайтов другой страны (домены tlds, например .ua): запрос об этой стране,
    а не о заботах жителей России."""
    hosts = [news_host(item) for item in row.context[:MAX_NEWS]]
    hosts = [host for host in hosts if host]
    return bool(hosts and tlds) and all(host.rsplit(".", 1)[-1] in tlds for host in hosts)


def request_text(rows: list[QueryRow]) -> str:
    lines = []
    for n, row in enumerate(rows, start=1):
        lines.append(f"{n}. «{row.text}»")
        news = []
        for item in row.context[:MAX_NEWS]:
            title = str(item.get("title") or "").strip()
            if title:
                # сайт новости подсказывает модели страну: украинский .ua, белорусский .by и т.п.
                host = news_host(item)
                news.append(f"{title} ({host})" if host else title)
        lines.append("   Новости: " + "; ".join(news) + "." if news else "   Новостей нет.")
    return "\n".join(lines)


def parse_labels(raw: str | None, rows: list[QueryRow], spheres: list[Sphere]) -> dict[int, QueryLabel]:
    """Ответ модели по номерам запросов → разметка по id запроса. Запросы без ответа в словарь не попадают."""
    if not raw:
        raise BadResponseError("модель вернула пустой ответ")
    try:
        items = json.loads(raw)["items"]
        if not isinstance(items, list):
            raise TypeError("items не список")
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise BadResponseError(f"ответ модели не по схеме: {exc!r}") from exc

    by_name = {sphere.name.lower(): sphere.id for sphere in spheres}
    labels: dict[int, QueryLabel] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            n = int(item["n"])
            kind = str(item["kind"])
        except (KeyError, TypeError, ValueError):
            continue
        if not 1 <= n <= len(rows) or kind not in KINDS:
            continue
        if kind == "navigation":
            # переход на сайт решают правила, модель его не выбирает (MODEL_KINDS)
            kind = "other"
        summary = str(item.get("summary") or "").strip()[:MAX_SUMMARY_CHARS] or None
        label = QueryLabel(kind=kind, summary=summary)
        if kind == "mood":
            label.sphere_id = by_name.get(str(item.get("sphere") or "").strip().lower())
            label.concern = CONCERN.get(str(item.get("concern")), 0)
        labels[rows[n - 1].id] = label
    return labels


def embedding_text(row: QueryRow, label: QueryLabel) -> str:
    return f"{row.text}. {label.summary}" if label.summary else row.text


class SearchAnnotator:
    """Один проход разметки: run_once берет пачку неразмеченных запросов и сохраняет результат."""

    def __init__(self, repo, embedder, annotator, settings) -> None:
        self._repo = repo
        self._embedder = embedder
        self._annotator = annotator
        self._settings = settings

    async def run_once(self) -> dict[str, int]:
        settings = self._settings
        rows = await self._repo.search_queries_to_annotate(
            SEARCH_VERSION, settings.search_max_attempts, settings.search_batch
        )
        stats = {"site": 0, "labeled": 0, "failed": 0, "tokens": 0}
        if not rows:
            return stats

        rest = []
        for row in rows:
            if is_site(row.text):
                await self._repo.save_search_label(row.id, QueryLabel(kind="navigation", summary="адрес сайта"),
                                                   None, SEARCH_VERSION)
                stats["site"] += 1
            else:
                rest.append(row)
        # без модели запросы ждут, пока она появится
        if not rest or self._annotator is None:
            return stats

        spheres = await self._repo.search_spheres()
        system = system_prompt(spheres)
        schema = response_schema([sphere.name for sphere in spheres])
        size = max(1, settings.search_batch_size)
        for start in range(0, len(rest), size):
            batch = rest[start:start + size]
            try:
                raw, tokens = await self._annotator.complete_json(system, request_text(batch), "search_queries", schema)
                stats["tokens"] += tokens
                labels = parse_labels(raw, batch, spheres)
                self._not_abroad(batch, labels)
                await self._save(batch, labels)
            except AuthError:
                raise
            except (ModelPaused, BudgetExceeded) as exc:
                # обращения к модели на паузе или бюджет шлюза исчерпан: остальные запросы подождут следующего
                # прохода, попытки не тратятся
                logger.info("Поисковые запросы ждут: %s", exc)
                break
            except (TransientError, PermanentError, BadResponseError) as exc:
                logger.warning("Поисковые запросы %s: %s", [row.id for row in batch], exc)
                await self._repo.search_failed([row.id for row in batch], str(exc)[:500])
                stats["failed"] += len(batch)
                continue
            stats["labeled"] += len(labels)
            missing = [row.id for row in batch if row.id not in labels]
            if missing:
                await self._repo.search_failed(missing, "модель не ответила про этот запрос")
                stats["failed"] += len(missing)
        return stats

    def _not_abroad(self, batch: list[QueryRow], labels: dict[int, QueryLabel]) -> None:
        """Страховка поверх модели: запрос, все новости которого с сайтов другой страны, – не забота жителей
        России, а интерес к событию за рубежом (модель иногда не замечает страну)."""
        tlds = tuple(tld.strip().lower().lstrip(".") for tld in self._settings.search_foreign_tlds.split(",") if tld.strip())
        for row in batch:
            label = labels.get(row.id)
            if label and label.kind == "mood" and foreign_news(row, tlds):
                logger.info("Поисковый запрос %s «%s»: новости с сайтов другой страны – не забота жителей", row.id, row.text)
                label.kind, label.sphere_id, label.concern = "event", None, None

    async def _save(self, batch: list[QueryRow], labels: dict[int, QueryLabel]) -> None:
        # вектор нужен для похожих статей, у переходов на сайты он не нужен
        need = [row for row in batch if row.id in labels and labels[row.id].kind != "navigation"]
        vectors = await self._embedder.embed([embedding_text(row, labels[row.id]) for row in need]) if need else []
        by_id = {row.id: vector for row, vector in zip(need, vectors)}
        for row in batch:
            if row.id in labels:
                await self._repo.save_search_label(row.id, labels[row.id], by_id.get(row.id), SEARCH_VERSION)

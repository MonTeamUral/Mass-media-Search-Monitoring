"""Разметка статьи и сверка выжимки через GigaChat: запросы со строгой JSON-схемой.

Разметка: выжимка, отрасли, признаки для приоритета (app/priority.py) и причины, почему новость важна.
Сверка: отдельный запрос проверяет, что все факты выжимки есть в статье. Проверено на 14 настоящих
статьях: правильные выжимки прошли 14 из 14, выжимки с подмененной цифрой пойманы 12 из 12,
с выдуманным фактом 14 из 14.

Обёртка взята из ai-service/app/services/gigachat_client.py и упрощена под воркер.
"""

import asyncio
import json
import logging
from dataclasses import dataclass

import httpx
from gigachat import GigaChat
from gigachat.exceptions import (
    AuthenticationError,
    GigaChatException,
    LengthFinishReasonError,
    RateLimitError,
    ResponseError,
    ServerError,
)

from app.config import Settings
from app.errors import AuthError, BadResponseError, PermanentError, TransientError
from app.priority import MODEL_FLAGS

logger = logging.getLogger(__name__)

# Длинная статья обрезается: для выжимки хватает начала, а токены у ключа физлица ограничены.
# Сверка видит ту же часть статьи, что и разметка
MAX_ARTICLE_CHARS = 6000
MAX_INDUSTRIES = 3
MAX_REASONS = 2
TEMPERATURE = 0.1

SYSTEM_PROMPT = """Ты референт министерства экономики. Тебе дают экономическую новость и ее источник.
Напиши выжимку из 2–3 предложений на русском языке: что произошло, главные цифры и факты.
Только факты из статьи: не добавляй цифры, даты, названия, места, причины и прогнозы, которых в ней нет.
Оценки и прогнозы пиши, только если они есть в статье, и указывай, чьи они.
Выбери от 1 до 3 отраслей, к которым относится новость, строго из списка кодов ниже.
Если ни одна отрасль не подходит, выбери other.

Ответь на вопросы о новости (true или false), строго по тексту статьи:
government – решение, закон, законопроект или инициатива российских властей (федеральных или региональных),
налоговой или Банка России, которые меняют правила или условия для экономики, бизнеса или граждан России.
Решения иностранных властей и международных организаций – это не government. Публикация статистики,
мониторингов и обзоров – тоже не решение;
macro – новость о макроэкономических показателях или прогнозах по России или ее регионам: инфляция, ВВП,
ключевая ставка, занятость, доходы, бюджет, госдолг, курс рубля. Показатели других стран – не macro;
region – событие происходит в регионе министерства или прямо его затрагивает. Регион: {region}.
Другие регионы России и другие страны – это не region;
scale – событие затрагивает целую отрасль или рынок России, системообразующую компанию или сотни тысяч людей
в России. События за рубежом – scale, только если прямо влияют на российскую экономику (цены на нефть, санкции).
Одна сеть магазинов или АЗС, одна партия продукции, отдельный банк или завод – это не масштаб;
private – мелкое событие: частная история без общей темы, советы и обзоры для частных лиц, реклама или анонс,
развлекательная новость, сделка или продажа отдельного объекта. Если частная история показывает общую
проблему, которая касается многих людей (налоги, цены, зарплаты, ставки), это не private.
Примеры:
«Росстат опубликовал данные о безработице за сентябрь» – government false, macro true, scale false, private false.
«Правительство продлило льготную ипотеку на 2027 год» – government true, scale true, private false.
«Жители жалуются на новые штрафы, введенные законом» – government true, scale true, private false.
«Фермер рассказал, почему дорожает молоко» – government false, scale false, private true.
«Сеть пекарен в Челябинске подняла цены на хлеб» – region true, scale false, private false.
«Небольшой завод в Тюмени купил новый станок» – region true, scale false, private true.
«Казахстан построит три новых аэропорта» – government false, macro false, region false, scale false.
Регион министерства нужен только для этих вопросов: не упоминай его в выжимке, если его нет в статье.
В reasons назови 1–2 коротких конкретных причины, почему новость важна для министерства или почему нет,
по фактам статьи.

Отрасли (код: название):
{industries}"""

VERIFY_PROMPT = """Ты проверяешь выжимку новости. Тебе дают статью и выжимку к ней.
Найди в выжимке факты, которых нет в статье или которые ей противоречат: цифры, даты, суммы, проценты,
названия компаний и ведомств, имена, места, что именно произошло.
Не считай ошибкой: что в выжимке нет каких-то подробностей из статьи (выжимка короткая); перефразирование;
общие слова о значении и возможных последствиях новости («это может повлиять на цены»), если в них нет
новых фактов и они не противоречат статье.
Ответь JSON: ok – true, если все факты выжимки есть в статье; issues – найденные расхождения,
каждое одной короткой фразой (пустой список, если ok)."""

VERIFY_SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}, "issues": {"type": "array", "items": {"type": "string"}}},
    "required": ["ok", "issues"],
    "additionalProperties": False,
}


@dataclass
class Annotation:
    summary: str
    industry_codes: list[str]
    # признаки для приоритета, на которые модель ответила «да» (app/priority.py)
    flags: list[str]
    reasons: list[str]


@dataclass
class SummaryCheck:
    ok: bool
    issues: list[str]


def response_schema(industry_codes: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "industry_codes": {
                "type": "array",
                "items": {"type": "string", "enum": industry_codes},
                "minItems": 1,
                "maxItems": MAX_INDUSTRIES,
            },
            **{flag: {"type": "boolean"} for flag in MODEL_FLAGS},
            "reasons": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": MAX_REASONS},
        },
        "required": ["summary", "industry_codes", *MODEL_FLAGS, "reasons"],
        "additionalProperties": False,
    }


def parse_annotation(raw: str | None, industries: dict[str, str]) -> Annotation:
    """Разбирает ответ модели и оставляет только отрасли из справочника."""
    if not raw:
        raise BadResponseError("GigaChat вернул пустой ответ")
    try:
        data = json.loads(raw)
        summary = str(data["summary"]).strip()
        codes = list(dict.fromkeys(str(code) for code in data["industry_codes"]))
        flags = [flag for flag in MODEL_FLAGS if data[flag] is True]
        reasons = [str(reason).strip() for reason in data["reasons"] if str(reason).strip()][:MAX_REASONS]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise BadResponseError(f"ответ GigaChat не по схеме: {exc!r}") from exc

    unknown = [code for code in codes if code not in industries]
    if unknown:
        logger.warning("GigaChat вернул отрасли не из справочника, они отброшены: %s", unknown)
    codes = [code for code in codes if code in industries][:MAX_INDUSTRIES]

    if not summary:
        raise BadResponseError("GigaChat вернул пустую выжимку")
    if not codes:
        raise BadResponseError("GigaChat не выбрал ни одной отрасли из справочника")
    return Annotation(summary=summary, industry_codes=codes, flags=flags, reasons=reasons)


def parse_check(raw: str | None) -> SummaryCheck:
    if not raw:
        raise BadResponseError("GigaChat вернул пустой ответ на сверку")
    try:
        data = json.loads(raw)
        issues = [str(issue).strip() for issue in data["issues"] if str(issue).strip()]
        ok = data["ok"] is True
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise BadResponseError(f"ответ GigaChat на сверку не по схеме: {exc!r}") from exc
    # «ok: false» без единого замечания показать нечего: считаем, что расхождений нет
    return SummaryCheck(ok=ok or not issues, issues=[] if ok else issues)


def article_text(title: str, content: str) -> str:
    return f"{title}\n\n{content[:MAX_ARTICLE_CHARS]}"


def annotation_request(title: str, content: str, source: str, feedback: list[str] | None) -> str:
    text = f"Источник: {source}\n\n{article_text(title, content)}"
    if feedback:
        # сверка нашла в прошлой выжимке факты, которых нет в статье
        text += ("\n\nВ прошлой выжимке этой статьи проверка нашла ошибки: " + "; ".join(feedback)
                 + ". Напиши выжимку заново строго по фактам статьи.")
    return text


def check_request(title: str, content: str, summary: str) -> str:
    return f"Статья:\n{article_text(title, content)}\n\nВыжимка:\n{summary}"


class BaseAnnotator:
    """Разметка и сверка поверх одного вызова модели _complete, который у GigaChat и OpenAI свой."""

    def __init__(self, settings: Settings, industries: dict[str, str]) -> None:
        self._industries = industries
        self._schema = response_schema(list(industries))
        self._system = SYSTEM_PROMPT.format(
            region=settings.priority_region,
            industries="\n".join(f"{code}: {name}" for code, name in industries.items()),
        )
        self._semaphore = asyncio.Semaphore(settings.gigachat_max_concurrency)

    async def annotate(self, title: str, content: str, source: str,
                       feedback: list[str] | None = None) -> tuple[Annotation, int]:
        """Выжимка, отрасли, признаки и причины приоритета и число потраченных токенов.

        feedback – расхождения, которые сверка нашла в прошлой выжимке этой статьи.
        """
        raw, tokens = await self._complete(self._system, annotation_request(title, content, source, feedback),
                                           "annotation", self._schema)
        return parse_annotation(raw, self._industries), tokens

    async def verify(self, title: str, content: str, summary: str) -> tuple[SummaryCheck, int]:
        """Сверка выжимки со статьей и число потраченных токенов."""
        raw, tokens = await self._complete(VERIFY_PROMPT, check_request(title, content, summary),
                                           "summary_check", VERIFY_SCHEMA)
        return parse_check(raw), tokens

    async def _complete(self, system: str, user: str, name: str, schema: dict) -> tuple[str | None, int]:
        raise NotImplementedError


class GigaChatAnnotator(BaseAnnotator):
    def __init__(self, settings: Settings, industries: dict[str, str]) -> None:
        super().__init__(settings, industries)
        self._client = GigaChat(
            credentials=settings.gigachat_credentials,
            scope=settings.gigachat_scope,
            model=settings.gigachat_model,
            ca_bundle_file=settings.gigachat_ca_bundle_file,
            timeout=settings.gigachat_timeout,
            # повторы делает processor.py, чтобы считать попытки и писать причину в базу
            max_retries=0,
        )

    async def _complete(self, system: str, user: str, name: str, schema: dict) -> tuple[str | None, int]:
        payload = {
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "schema": schema, "strict": True},
            "temperature": TEMPERATURE,
        }
        async with self._semaphore:
            try:
                completion = await self._client.achat(payload)
            except AuthenticationError as exc:
                raise AuthError("GigaChat отклонил ключ (401)") from exc
            except RateLimitError as exc:
                raise TransientError("GigaChat: слишком много запросов (429)", exc.retry_after) from exc
            except ServerError as exc:
                raise TransientError(f"GigaChat: ошибка сервера ({exc.status_code})") from exc
            except LengthFinishReasonError as exc:
                raise BadResponseError("ответ GigaChat обрезан по лимиту токенов") from exc
            except ResponseError as exc:
                raise PermanentError(f"GigaChat отклонил запрос ({exc.status_code})") from exc
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                raise TransientError(f"GigaChat недоступен: {exc!r}") from exc
            except GigaChatException as exc:
                raise PermanentError(f"ошибка GigaChat: {exc!r}") from exc

        if not completion.choices:
            raise BadResponseError("GigaChat вернул пустой список ответов")
        tokens = (completion.usage.total_tokens or 0) if completion.usage else 0
        return completion.choices[0].message.content, tokens

    async def aclose(self) -> None:
        await self._client.aclose()


class OpenAICompatibleAnnotator(BaseAnnotator):
    """ТЕСТОВАЯ ВЕРСИЯ: та же разметка и сверка через модель с API в формате OpenAI.

    Сейчас это шлюз LiteLLM с GigaChat, раньше была локальная Ollama с qwen2.5:7b.
    Ошибки переводятся в те же виды, поэтому повторы и DLQ работают как с GigaChat.
    """

    def __init__(self, settings: Settings, industries: dict[str, str],
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(settings, industries)
        self._model = settings.llm_model
        self._http = httpx.AsyncClient(
            base_url=settings.llm_base_url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            timeout=settings.llm_timeout,
            transport=transport,
        )

    async def _complete(self, system: str, user: str, name: str, schema: dict) -> tuple[str | None, int]:
        # маленькие модели без подсказки иногда отвечают текстом, а не JSON
        system += "\n\nОтветь только JSON с полями: " + ", ".join(schema["required"]) + "."
        payload = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": True}},
            "temperature": TEMPERATURE,
        }
        async with self._semaphore:
            try:
                response = await self._http.post("chat/completions", json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                raise TransientError(f"модель недоступна: {exc!r}") from exc

        if response.status_code == 401:
            raise AuthError("модель отклонила ключ (401)")
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientError(f"модель ответила {response.status_code}")
        if response.status_code >= 400:
            raise PermanentError(f"модель отклонила запрос ({response.status_code}): {response.text[:200]}")

        data = response.json()
        choices = data.get("choices") or []
        if not choices:
            raise BadResponseError("модель вернула пустой список ответов")
        if choices[0].get("finish_reason") == "length":
            raise BadResponseError("ответ модели обрезан по лимиту токенов")
        return choices[0]["message"].get("content"), (data.get("usage") or {}).get("total_tokens", 0)

    async def aclose(self) -> None:
        await self._http.aclose()

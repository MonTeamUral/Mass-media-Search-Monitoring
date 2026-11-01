"""Выжимка и отрасли статьи через GigaChat: один запрос со строгой JSON-схемой.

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

logger = logging.getLogger(__name__)

# Длинная статья обрезается: для выжимки хватает начала, а токены у ключа физлица ограничены
MAX_ARTICLE_CHARS = 6000
MAX_INDUSTRIES = 3

SYSTEM_PROMPT = """Ты референт Министерства экономики. Тебе дают экономическую новость.
Напиши выжимку из 2–3 предложений на русском языке: что произошло и почему это важно для экономики.
Выбери от 1 до 3 отраслей, к которым относится новость, строго из списка кодов ниже.
Если ни одна отрасль не подходит, выбери other.

Отрасли (код: название):
{industries}"""


@dataclass
class Annotation:
    summary: str
    industry_codes: list[str]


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
        },
        "required": ["summary", "industry_codes"],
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
    return Annotation(summary=summary, industry_codes=codes)


class GigaChatAnnotator:
    def __init__(self, settings: Settings, industries: dict[str, str]) -> None:
        self._industries = industries
        self._schema = response_schema(list(industries))
        self._system = SYSTEM_PROMPT.format(
            industries="\n".join(f"{code}: {name}" for code, name in industries.items())
        )
        self._semaphore = asyncio.Semaphore(settings.gigachat_max_concurrency)
        self._client = GigaChat(
            credentials=settings.gigachat_credentials,
            scope=settings.gigachat_scope,
            model=settings.gigachat_model,
            ca_bundle_file=settings.gigachat_ca_bundle_file,
            timeout=settings.gigachat_timeout,
            # повторы делает processor.py, чтобы считать попытки и писать причину в базу
            max_retries=0,
        )

    async def annotate(self, title: str, content: str) -> tuple[Annotation, int]:
        """Возвращает выжимку с отраслями и число потраченных токенов."""
        payload = {
            "messages": [
                {"role": "system", "content": self._system},
                {"role": "user", "content": f"{title}\n\n{content[:MAX_ARTICLE_CHARS]}"},
            ],
            "response_format": {"type": "json_schema", "schema": self._schema, "strict": True},
            "temperature": 0.2,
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
        annotation = parse_annotation(completion.choices[0].message.content, self._industries)
        tokens = (completion.usage.total_tokens or 0) if completion.usage else 0
        return annotation, tokens

    async def aclose(self) -> None:
        await self._client.aclose()


class OpenAICompatibleAnnotator:
    """ТЕСТОВАЯ ВЕРСИЯ: та же выжимка и отрасли через модель с API в формате OpenAI.

    Временная замена GigaChat, пока нет ключа: например, локальная Ollama с qwen2.5:7b.
    Ошибки переводятся в те же виды, поэтому повторы и DLQ работают как с GigaChat.
    """

    def __init__(self, settings: Settings, industries: dict[str, str],
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._industries = industries
        self._schema = response_schema(list(industries))
        self._system = SYSTEM_PROMPT.format(
            industries="\n".join(f"{code}: {name}" for code, name in industries.items())
        ) + "\n\nОтветь только JSON с полями summary и industry_codes."
        self._model = settings.llm_model
        self._semaphore = asyncio.Semaphore(settings.gigachat_max_concurrency)
        self._http = httpx.AsyncClient(
            base_url=settings.llm_base_url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            timeout=settings.llm_timeout,
            transport=transport,
        )

    async def annotate(self, title: str, content: str) -> tuple[Annotation, int]:
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": self._system},
                {"role": "user", "content": f"{title}\n\n{content[:MAX_ARTICLE_CHARS]}"},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "annotation", "schema": self._schema, "strict": True},
            },
            "temperature": 0.2,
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
        annotation = parse_annotation(choices[0]["message"].get("content"), self._industries)
        return annotation, (data.get("usage") or {}).get("total_tokens", 0)

    async def aclose(self) -> None:
        await self._http.aclose()

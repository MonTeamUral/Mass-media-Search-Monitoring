"""Обёртка над официальным SDK GigaChat (AsyncGigaChat-режим через GigaChat).

Сервис работает только через этот модуль: вся коммуникация с LLM API
(эмбеддинги + структурированная генерация) проходит через GigachatLLM.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Protocol

import httpx
from gigachat import GigaChat
from gigachat.exceptions import GigaChatException, LengthFinishReasonError
from pydantic import BaseModel

from app.core.config import Settings

logger = logging.getLogger(__name__)


class LLMError(Exception):
    """Ошибка обращения к LLM API (транслируется клиенту как 502)."""


class LLMProtocol(Protocol):
    """Интерфейс LLM-клиента (для инъекции фейка в тестах)."""

    async def embed(self, texts: list[str]) -> list[list[float]]: ...

    async def complete_structured(
        self,
        messages: list[dict[str, str]],
        schema: type[BaseModel],
        *,
        json_schema: dict[str, Any] | None = None,
        **params: Any,
    ) -> tuple[BaseModel, dict[str, int]]: ...

    async def aclose(self) -> None: ...


class GigachatLLM:
    """Клиент GigaChat API: эмбеддинги и структурированная генерация."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._model = settings.gigachat_model
        self._embedding_model = settings.gigachat_embeddings_model
        self._client = GigaChat(
            credentials=settings.gigachat_credentials,
            scope=settings.gigachat_scope,
            base_url=settings.gigachat_base_url,
            auth_url=settings.gigachat_auth_url,
            model=settings.gigachat_model,
            verify_ssl_certs=settings.gigachat_verify_ssl,
            timeout=settings.gigachat_timeout,
            max_retries=settings.gigachat_max_retries,
            retry_backoff_factor=0.5,
        )

    @property
    def model(self) -> str:
        return self._model

    @property
    def embedding_model(self) -> str:
        return self._embedding_model

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Батч-эмбеддинг строк. Возвращает векторы в порядке входного списка."""
        if not texts:
            return []
        try:
            response = await self._client.aembeddings(texts, model=self._embedding_model)
        except (GigaChatException, httpx.HTTPError) as exc:
            raise LLMError(f"Ошибка GigaChat embeddings: {exc}") from exc
        vectors = sorted(response.data, key=lambda item: item.index)
        return [item.embedding for item in vectors]

    async def complete_structured(
        self,
        messages: list[dict[str, str]],
        schema: type[BaseModel],
        *,
        json_schema: dict[str, Any] | None = None,
        **params: Any,
    ) -> tuple[BaseModel, dict[str, int]]:
        """Генерация со strict-JSON-схемой; возвращает (разобранный объект, usage).

        json_schema — готовая JSON-схема (например, с инлайнными $defs); если не
        передана, используется model_json_schema() из pydantic-модели schema.
        """
        payload: dict[str, Any] = {
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "schema": json_schema if json_schema is not None else schema,
                "strict": True,
            },
        }
        if "max_tokens" in params:
            payload["max_tokens"] = params["max_tokens"]
        if "temperature" in params:
            payload["temperature"] = params["temperature"]

        try:
            completion = await self._client.achat(payload)
        except LengthFinishReasonError as exc:
            raise LLMError(
                "Ответ модели обрезан по лимиту токенов (finish_reason=length)"
            ) from exc
        except (GigaChatException, httpx.HTTPError) as exc:
            raise LLMError(f"Ошибка GigaChat chat: {exc}") from exc

        if not completion.choices:
            raise LLMError("GigaChat вернул пустой choices")

        raw = completion.choices[0].message.content
        if not raw:
            raise LLMError("GigaChat вернул пустой content")
        try:
            data = json.loads(raw)
            parsed = schema.model_validate(data)
        except (json.JSONDecodeError, ValueError) as exc:
            raise LLMError(f"Не удалось разобрать структурированный ответ: {exc}") from exc

        usage = completion.usage
        usage_info = {
            "prompt_tokens": usage.prompt_tokens or 0,
            "completion_tokens": usage.completion_tokens or 0,
            "total_tokens": usage.total_tokens or 0,
        }
        return parsed, usage_info

    async def aclose(self) -> None:
        await self._client.aclose()

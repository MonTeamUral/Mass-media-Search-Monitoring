"""Клиент REST API системы (contracts/openapi.yaml). Бот работает только через него.

С ключом доступа из кабинета (msmm_...) запросы идут от имени пользователя: его регион и скрытые источники.
Без ключа – как кабинет без входа, с регионом по умолчанию.
"""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx

NETWORK_ERROR = "Система сейчас не отвечает. Попробуйте через минуту."


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class Unauthorized(ApiError):
    """Ключ доступа отозван или неверный."""


@dataclass
class Answer:
    text: str
    sources: list[dict] = field(default_factory=list)


def params_list(params: dict) -> list[tuple[str, str]]:
    """Параметры запроса: списки – повтором ключа, None пропускается."""
    items = []
    for key, value in params.items():
        if value is None:
            continue
        for item in value if isinstance(value, (list, tuple)) else [value]:
            items.append((key, str(item)))
    return items


class Api:
    def __init__(self, base_url: str, timeout: float = 200.0, transport: httpx.AsyncBaseTransport | None = None):
        # trust_env=False: backend внутренний, к нему ходим напрямую, мимо прокси из окружения
        # X-Client: bot – журнал действий backend отличает бота от кабинета и других программ (#71)
        self._http = httpx.AsyncClient(base_url=base_url.rstrip("/") + "/", timeout=timeout, transport=transport,
                                       trust_env=False, headers={"X-Client": "bot"})

    async def aclose(self) -> None:
        await self._http.aclose()

    @staticmethod
    def _headers(token: str | None) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"} if token else {}

    @staticmethod
    def _check(response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        try:
            message = response.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = f"Система ответила ошибкой {response.status_code}. Попробуйте позже."
        if response.status_code == 401:
            raise Unauthorized(401, message)
        raise ApiError(response.status_code, message)

    async def get(self, path: str, token: str | None = None, **params):
        try:
            response = await self._http.get(path, params=params_list(params), headers=self._headers(token))
        except httpx.HTTPError as exc:
            raise ApiError(0, NETWORK_ERROR) from exc
        self._check(response)
        return response.json()

    async def send(self, method: str, path: str, token: str | None, body: dict | None = None):
        """PUT, POST или DELETE; 204 – None."""
        try:
            response = await self._http.request(method, path, json=body, headers=self._headers(token))
        except httpx.HTTPError as exc:
            raise ApiError(0, NETWORK_ERROR) from exc
        self._check(response)
        return None if response.status_code == 204 else response.json()

    async def me(self, token: str) -> dict:
        return await self.get("me", token)

    async def focus(self, token: str) -> dict:
        return await self.get("focus", token)

    async def regions(self) -> list[dict]:
        """Субъекты РФ: code, name, federal_district."""
        return await self.get("regions")

    async def set_region(self, token: str, region: str | None) -> dict:
        """Мой регион. Фокус меняется целиком, поэтому отрасль и задача берутся текущие."""
        focus = await self.focus(token)
        return await self.send("PUT", "focus", token, {"industry_code": focus.get("industry_code"),
                                                        "task_text": focus.get("task_text") or "",
                                                        "region_code": region})

    async def overview(self, token: str | None, **params) -> dict:
        return await self.get("news/overview", token, **params)

    async def article(self, token: str | None, news_id: int) -> dict:
        return await self.get(f"news/{news_id}", token)

    async def topics(self, token: str | None, **params) -> list[dict]:
        return await self.get("topics", token, **params)

    async def sources(self, token: str | None) -> list[dict]:
        return await self.get("sources", token)

    async def hide_source(self, token: str, source_id: int, hidden: bool) -> None:
        await self.send("PUT" if hidden else "DELETE", f"sources/{source_id}/hidden", token)

    async def moods(self, token: str | None, **params) -> dict:
        return await self.get("queries/moods", token, **params)

    async def query(self, token: str | None, query_id: int, **params) -> dict:
        return await self.get(f"queries/{query_id}", token, **params)

    async def news(self, token: str | None, **params) -> dict:
        return await self.get("news", token, **params)

    async def digest(self, token: str | None, **params) -> dict:
        return await self.get("news/digest", token, **params)

    async def queries(self, token: str | None, **params) -> dict:
        return await self.get("queries", token, **params)

    async def chat(self, token: str | None, messages: list[dict],
                   on_status: Callable[[str], Awaitable[None]] | None = None,
                   article_ids: list[int] | None = None) -> Answer:
        """Вопрос ассистенту, при article_ids – об отмеченных статьях (до 3). Ответ приходит потоком событий
        (text/event-stream), бот собирает его целиком."""
        answer = Answer(text="")
        body = {"messages": messages, "article_ids": article_ids or []}
        try:
            async with self._http.stream("POST", "assistant/chat", json=body,
                                         headers=self._headers(token) | {"Accept": "text/event-stream"}) as response:
                if response.status_code >= 400:
                    await response.aread()
                    self._check(response)
                name, data = None, None
                async for line in response.aiter_lines():
                    if line.startswith("event:"):
                        name = line[6:].strip()
                    elif line.startswith("data:"):
                        data = json.loads(line[5:].strip() or "{}")
                    elif not line and name:
                        if await self._event(answer, name, data, on_status):
                            break
                        name, data = None, None
        except httpx.HTTPError as exc:
            raise ApiError(0, NETWORK_ERROR) from exc
        return answer

    @staticmethod
    async def _event(answer: Answer, name: str, data, on_status) -> bool:
        """Одно событие потока; True – ответ закончен."""
        if name == "delta":
            answer.text += data.get("text", "")
        elif name == "sources":
            answer.sources = data or []
        elif name == "reset":
            # модель сбилась на другой язык: начатый ответ стирается, следом придет новый
            answer.text = ""
        elif name == "status" and on_status:
            await on_status(data.get("text", ""))
        elif name == "error":
            raise ApiError(200, data.get("message") or "Ассистент не ответил. Попробуйте еще раз.")
        return name == "done"

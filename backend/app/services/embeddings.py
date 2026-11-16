from typing import Annotated

import httpx
from fastapi import Depends, Request

from app.services.model_limit import ModelLimitReached, limit_message


class EmbeddingsError(Exception):
    """Сервис эмбеддингов недоступен или ответил не так, как ожидалось."""


class EmbeddingsLimitReached(EmbeddingsError, ModelLimitReached):
    """Шлюз отказал по лимиту (бюджет, частые запросы): эмбеддинги идут через тот же шлюз, что и модель."""


class EmbeddingsClient:
    def __init__(self, http: httpx.AsyncClient, url: str, model: str, dim: int, api_key: str = ""):
        self.http = http
        self.url = url
        self.model = model
        self.dim = dim
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    async def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            response = await self.http.post(self.url, json={"input": texts, "model": self.model}, headers=self.headers)
            response.raise_for_status()
            items = sorted(response.json()["data"], key=lambda item: item["index"])
        except httpx.HTTPStatusError as exc:
            message = limit_message(exc.response.status_code, exc.response.text)
            if message:
                raise EmbeddingsLimitReached(message) from exc
            raise EmbeddingsError(f"embedder: {exc!r}") from exc
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise EmbeddingsError(f"embedder: {exc!r}") from exc

        vectors = [item["embedding"] for item in items]
        if len(vectors) != len(texts) or any(len(vector) != self.dim for vector in vectors):
            raise EmbeddingsError("embedder вернул неожиданное число векторов или размерность")
        return vectors

    async def embed_one(self, text: str) -> list[float]:
        return (await self.embed([text]))[0]


def get_embeddings(request: Request) -> EmbeddingsClient:
    return request.app.state.embeddings


Embeddings = Annotated[EmbeddingsClient, Depends(get_embeddings)]
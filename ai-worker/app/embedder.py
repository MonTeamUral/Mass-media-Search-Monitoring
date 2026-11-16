import httpx

from app.errors import BudgetExceeded, PermanentError, TransientError, is_budget_exceeded

# Больше 16 текстов за раз в embedder не отправляем
BATCH_SIZE = 16


class EmbeddingsClient:
    """Клиент эмбеддингов в формате OpenAI (/v1/embeddings): шлюз с EmbeddingsGigaR, ключ – в заголовке."""

    def __init__(self, url: str, model: str, dim: int, api_key: str = "", timeout: float = 60.0) -> None:
        self._url = url
        self._model = model
        self._dim = dim
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx.AsyncClient(timeout=timeout, headers=headers)

    @property
    def model(self) -> str:
        return self._model

    async def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            vectors.extend(await self._embed_batch(texts[start:start + BATCH_SIZE]))
        return vectors

    async def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        try:
            response = await self._http.post(self._url, json={"model": self._model, "input": texts})
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise TransientError(f"embedder недоступен: {exc!r}") from exc

        if response.status_code == 429 or response.status_code >= 500:
            raise TransientError(f"embedder ответил {response.status_code}")
        # у эмбеддингов тот же шлюз и тот же бюджет, что у модели
        if is_budget_exceeded(response.status_code, response.text):
            raise BudgetExceeded(f"шлюз исчерпал бюджет расходов ({response.status_code})")
        if response.status_code >= 400:
            raise PermanentError(f"embedder ответил {response.status_code}: {response.text[:300]}")

        items = sorted(response.json()["data"], key=lambda item: item["index"])
        vectors = [item["embedding"] for item in items]
        if len(vectors) != len(texts) or any(len(vector) != self._dim for vector in vectors):
            raise PermanentError(f"embedder вернул векторы не той размерности, ожидалось {self._dim}")
        return vectors

    async def aclose(self) -> None:
        await self._http.aclose()

import httpx

from app.config import settings


async def embed(text: str) -> list[float] | None:
    """Вектор текста от embedder; None, если сервис недоступен."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                settings.embeddings_url, json={"model": settings.embeddings_model, "input": [text]}
            )
            response.raise_for_status()
            return response.json()["data"][0]["embedding"]
    except (httpx.HTTPError, KeyError, IndexError, ValueError):
        return None

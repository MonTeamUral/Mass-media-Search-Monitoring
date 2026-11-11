"""Заглушка сервиса эмбеддингов для тестов."""

import math

EMBEDDINGS_DIM = 2560

# Тематические «оси» для поддельных векторов: текст про газ получает вектор вдоль оси 0 и т. д.
TOPICS = {
    "газ": 0,
    "нефт": 1,
    "ставк": 2,
    "банк": 2,
    "стал": 3,
    "металл": 3,
    "зерн": 4,
    "урожа": 4,
}


def fake_vector(text_value: str) -> list[float]:
    """Детерминированный «эмбеддинг»: близкие по теме тексты получают близкие векторы."""
    vector = [0.01] * EMBEDDINGS_DIM
    lowered = text_value.lower()
    for keyword, axis in TOPICS.items():
        if keyword in lowered:
            vector[axis] += 1.0
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector]


class FakeEmbeddings:
    """Заглушка EmbeddingsClient: тот же интерфейс, без сети. fail=True имитирует упавший embedder."""

    def __init__(self) -> None:
        self.fail = False
        self.calls: list[list[str]] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        from app.services.embeddings import EmbeddingsError

        self.calls.append(texts)
        if self.fail:
            raise EmbeddingsError("embedder недоступен (тест)")
        return [fake_vector(t) for t in texts]

    async def embed_one(self, text_value: str) -> list[float]:
        return (await self.embed([text_value]))[0]

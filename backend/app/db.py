import asyncpg

from app.config import settings

_pool: asyncpg.Pool | None = None


async def connect() -> None:
    global _pool
    _pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=10)


async def disconnect() -> None:
    if _pool is not None:
        await _pool.close()


def pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("База не подключена")
    return _pool


def vector_literal(vector: list[float]) -> str:
    """Вектор текстом вида [0.1,0.2,...]: в SQL приводится через ::text::vector, кодек pgvector не нужен."""
    return "[" + ",".join(repr(float(value)) for value in vector) + "]"

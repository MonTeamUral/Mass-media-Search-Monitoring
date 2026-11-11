"""Общие фикстуры тестов.

Тесты работают с настоящим PostgreSQL + pgvector из docker compose, но с отдельной базой
<имя базы>_test: она создаётся заново при каждом запуске теми же SQL-миграциями из db/migrations,
что и рабочая. Рабочие данные тесты не трогают. Embedder не нужен — его заменяет FakeEmbeddings.

Перед запуском: docker compose up -d postgres  (из корня репозитория).
"""

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = BACKEND_DIR.parent / "db" / "migrations"


def _read_env_file() -> dict[str, str]:
    values: dict[str, str] = {}
    env_path = BACKEND_DIR / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip("'\"")
    return values


# --- Настройки тестов: ДО импорта приложения, иначе app.config прочитает рабочую базу ---
MAIN_DATABASE_URL = os.environ.get("DATABASE_URL") or _read_env_file().get("DATABASE_URL")
if not MAIN_DATABASE_URL:
    raise RuntimeError("Нет DATABASE_URL: заполните backend/.env (см. .env.example)")
_base, _, _main_db = MAIN_DATABASE_URL.rpartition("/")
_main_db = _main_db.split("?")[0]
if _main_db.endswith("_test"):  # повторный импорт в том же процессе
    _main_db = _main_db.removesuffix("_test")
    MAIN_DATABASE_URL = f"{_base}/{_main_db}"
TEST_DB_NAME = f"{_main_db}_test"
TEST_DATABASE_URL = f"{_base}/{TEST_DB_NAME}"

os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["JWT_SECRET"] = "test-jwt-secret-that-is-long-enough-for-hs256"

import asyncio  # noqa: E402

import asyncpg  # noqa: E402
import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from sqlalchemy import text  # noqa: E402

from tests.fakes import FakeEmbeddings  # noqa: E402

def pytest_collection_modifyitems(items):
    # Все тесты — в одном event loop на всю сессию: пул соединений SQLAlchemy привязан к циклу
    marker = pytest.mark.asyncio(loop_scope="session")
    for item in items:
        if pytest_asyncio.is_async_test(item):
            item.add_marker(marker, append=False)


@pytest_asyncio.fixture(scope="session", loop_scope="session", autouse=True)
async def database():
    """Создать тестовую базу заново и применить миграции (только секции migrate:up)."""
    admin = await asyncpg.connect(MAIN_DATABASE_URL)
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}" WITH (FORCE)')
        await admin.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    finally:
        await admin.close()

    conn = await asyncpg.connect(TEST_DATABASE_URL)
    try:
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            sql = path.read_text(encoding="utf-8")
            up = sql.split("-- migrate:up", 1)[1].split("-- migrate:down", 1)[0]
            await conn.execute(up)
    finally:
        await conn.close()

    yield

    from app.db import engine

    await engine.dispose()


@pytest.fixture(scope="session")
def fake_embeddings() -> FakeEmbeddings:
    return FakeEmbeddings()


@pytest.fixture(scope="session")
def app(database, fake_embeddings):
    """Приложение с подменённым embedder. Lifespan не запускается — всё нужное подставляем сами."""
    from app import mcp_server
    from app.main import app as fastapi_app
    from app.services.embeddings import get_embeddings

    fastapi_app.dependency_overrides[get_embeddings] = lambda: fake_embeddings
    mcp_server.set_embeddings_client(fake_embeddings)
    yield fastapi_app
    fastapi_app.dependency_overrides.clear()


@pytest_asyncio.fixture(loop_scope="session")
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


@pytest_asyncio.fixture(loop_scope="session", autouse=True)
async def clean_tables(database, fake_embeddings):
    """После каждого теста — пустые таблицы (справочник отраслей остаётся)."""
    yield
    fake_embeddings.fail = False
    fake_embeddings.calls.clear()
    from app.db import SessionLocal
    from app.services import events

    # журнал действий пишет в фоне: дождаться записи, иначе она столкнется с очисткой таблиц
    while events._tasks:
        await asyncio.gather(*list(events._tasks), return_exceptions=True)
    async with SessionLocal() as db:
        await db.execute(text("TRUNCATE api_tokens, user_config, users, news, sources RESTART IDENTITY CASCADE"))
        await db.execute(text("TRUNCATE user_events"))
        await db.execute(text("TRUNCATE search_queries RESTART IDENTITY CASCADE"))
        # слова-фильтры из миграции добавлены одной командой, с одним временем; добавленные тестами – удаляются
        await db.execute(text(
            "DELETE FROM search_stoplist WHERE created_at <> (SELECT min(created_at) FROM search_stoplist)"
        ))
        await db.commit()


@pytest_asyncio.fixture(loop_scope="session")
async def db():
    """Сессия для подготовки данных и проверок прямо в базе."""
    from app.db import SessionLocal

    async with SessionLocal() as session:
        yield session

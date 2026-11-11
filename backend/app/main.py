import asyncio
import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.config import settings
from app.db import engine
from app.errors import register_error_handlers
from app.mcp_server import mcp_routes, session_manager, set_embeddings_client
from app.routers import admin, assistant, auth, focus, industries, news, queries, system, tokens
from app.services import events
from app.services.embeddings import EmbeddingsClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


async def clean_events() -> None:
    while True:
        try:
            removed = await events.cleanup(settings.events_keep_days)
            if removed:
                logging.getLogger(__name__).info("Журнал действий: удалено старых событий %s", removed)
        except Exception:
            logging.getLogger(__name__).exception("Журнал действий: очистка не удалась")
        await asyncio.sleep(24 * 3600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # при старте: один HTTP-клиент на всё приложение (пул соединений к шлюзу эмбеддингов)
    # trust_env=False: к шлюзу ходим напрямую, мимо системного прокси из HTTP_PROXY/HTTPS_PROXY
    http = httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0), trust_env=False)
    embeddings_url = settings.embeddings_url or settings.llm_base_url.rstrip("/") + "/embeddings"
    app.state.embeddings = EmbeddingsClient(
        http, embeddings_url, settings.embeddings_model, settings.embeddings_dim,
        settings.embeddings_api_key or settings.llm_api_key,
    )
    set_embeddings_client(app.state.embeddings)  # тот же клиент для MCP-инструментов
    # журнал действий: раз в сутки удалять события старше events_keep_days
    cleanup = asyncio.create_task(clean_events())
    try:
        # MCP SDK: менеджер Streamable HTTP должен работать всё время жизни приложения
        async with session_manager.run():
            yield
    finally:
        cleanup.cancel()
        # при остановке: закрыть соединения с embedder и с базой
        await http.aclose()
        await engine.dispose()


# Группы в /docs — как tags в contracts/openapi.yaml
TAGS = [
    {"name": "auth", "description": "Регистрация и вход"},
    {"name": "focus", "description": "Рабочий фокус аналитика — отрасль и текущая задача"},
    {"name": "tokens", "description": "Ключи доступа для подключения ИИ-ассистента по MCP"},
    {"name": "news", "description": "Новости и источники для экранов кабинета"},
    {"name": "queries", "description": "Поисковые запросы жителей: настроения по сферам жизни"},
    {"name": "assistant", "description": "Чат с ИИ-ассистентом в кабинете"},
    {"name": "admin", "description": "Журнал действий пользователей и аналитика для администратора"},
    {"name": "system", "description": "Состояние системы"},
]

app = FastAPI(
    title="Мониторинг СМИ — API личного кабинета",
    version="0.1.0",
    description="REST API личного кабинета аналитика. Контракт: contracts/openapi.yaml. MCP-сервер для ИИ-ассистентов — /mcp.",
    openapi_tags=TAGS,
    # документация под /api: Caddy проксирует на backend только /api и /mcp
    openapi_url="/api/openapi.json",
    docs_url="/api/docs",
    redoc_url=None,
    lifespan=lifespan,
)

register_error_handlers(app)
# журнал действий: каждый запрос к /api (app/services/events.py)
app.add_middleware(events.EventsMiddleware)

app.include_router(system.router)
app.include_router(auth.router)
app.include_router(industries.router)
app.include_router(focus.router)
app.include_router(tokens.router)
app.include_router(news.router)
app.include_router(queries.router)
app.include_router(assistant.router)
app.include_router(admin.router)

# MCP для ИИ-ассистентов: /mcp (Streamable HTTP) и /mcp/sse (старые клиенты). В OpenAPI не попадает:
# это не REST, а отдельный протокол со своим описанием инструментов.
app.router.routes.extend(mcp_routes)

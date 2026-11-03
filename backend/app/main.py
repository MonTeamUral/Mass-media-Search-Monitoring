from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app import db
from app.errors import ApiError, api_error_handler, validation_error_handler
from app.mcp_server import mcp_routes, session_manager
from app.routers import assistant, auth, cabinet, news


@asynccontextmanager
async def lifespan(_: FastAPI):
    await db.connect()
    try:
        # MCP SDK: менеджер Streamable HTTP должен работать всё время жизни приложения
        async with session_manager.run():
            yield
    finally:
        await db.disconnect()


app = FastAPI(title="Мониторинг СМИ: API кабинета", lifespan=lifespan)
app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.include_router(auth.router)
app.include_router(cabinet.router)
app.include_router(news.router)
app.include_router(assistant.router)

# MCP для ИИ-ассистентов: /mcp (Streamable HTTP) и /mcp/sse (старые клиенты), ключ из кабинета
app.router.routes.extend(mcp_routes)


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ping")
def ping_check() -> dict[str, str]:
    return {"ping": "pong"}

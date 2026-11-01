from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db import engine
from app.routers import industries, auth
from app.errors import register_error_handlers

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        await engine.dispose()

app = FastAPI(
    title="Мониторинг СМИ - API личного кабинета",
    version="0.1.0",
    lifespan=lifespan,
)

register_error_handlers(app)

app.include_router(auth.router)
app.include_router(industries.router)

@app.get("/api/health", tags=["system"], summary="Сервис жив")
def health_check() -> dict[str, str]:
    return {"status": "ok"}

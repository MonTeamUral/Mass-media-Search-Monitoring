from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app import db
from app.errors import ApiError, api_error_handler, validation_error_handler
from app.routers import assistant, auth, cabinet, news


@asynccontextmanager
async def lifespan(_: FastAPI):
    await db.connect()
    yield
    await db.disconnect()


app = FastAPI(title="Мониторинг СМИ: API кабинета", lifespan=lifespan)
app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.include_router(auth.router)
app.include_router(cabinet.router)
app.include_router(news.router)
app.include_router(assistant.router)


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ping")
def ping_check() -> dict[str, str]:
    return {"ping": "pong"}

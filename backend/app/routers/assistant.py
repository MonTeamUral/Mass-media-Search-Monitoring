from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.db import DbSession
from app.errors import responses
from app.schemas import ChatRequest
from app.services.assistant import find_articles, stream_answer
from app.services.embeddings import Embeddings

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


@router.post(
    "/chat",
    response_class=StreamingResponse,
    summary="Вопрос ассистенту",
    description=(
        "Ответ по собранным статьям, при необходимости с поиском в интернете. Приходит потоком событий "
        "(text/event-stream): status, sources, delta, reset, error, done – формат в app/services/assistant.py."
    ),
    responses=responses(404, 422, 503),
)
async def chat(data: ChatRequest, db: DbSession, embeddings: Embeddings):
    # статьи ищутся до начала потока, чтобы ошибку поиска можно было вернуть обычным ответом
    articles = await find_articles(db, embeddings, data)
    return StreamingResponse(
        stream_answer(data, articles),
        media_type="text/event-stream",
        # Caddy и nginx не должны копить ответ, иначе текст появится только в конце
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

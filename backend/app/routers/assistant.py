import time
from collections import deque

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.config import settings
from app.db import DbSession
from app.deps import CurrentUser
from app.errors import TooManyRequestsError, responses
from app.schemas import ChatRequest
from app.services.assistant import find_articles, load_profile, stream_answer
from app.services.embeddings import Embeddings

router = APIRouter(prefix="/api/assistant", tags=["assistant"])

HOUR = 3600.0
# когда пользователь задавал вопросы за последний час: user_id → моменты time.monotonic().
# Один процесс backend – счетчик в памяти; после перезапуска он начинается заново, это не страшно
_questions: dict[int, deque[float]] = {}


def check_limit(user_id: int, now: float | None = None) -> None:
    """Не больше assistant_per_hour вопросов в час на пользователя; больше – 429 с временем ожидания."""
    limit = settings.assistant_per_hour
    if limit <= 0:
        return
    now = time.monotonic() if now is None else now
    asked = _questions.setdefault(user_id, deque())
    while asked and now - asked[0] >= HOUR:
        asked.popleft()
    if len(asked) >= limit:
        wait = int(HOUR - (now - asked[0])) + 1
        raise TooManyRequestsError(
            f"Не больше {limit} вопросов в час. Следующий можно задать через {max(1, wait // 60)} мин.", wait
        )
    asked.append(now)


@router.post(
    "/chat",
    response_class=StreamingResponse,
    summary="Вопрос ассистенту",
    description=(
        "Ответ по собранным статьям, при необходимости с поиском в интернете. Приходит потоком событий "
        "(text/event-stream): status, sources, delta, reset, error, done – формат в app/services/assistant.py. "
        "Только после входа (JWT или ключ доступа), не больше ASSISTANT_PER_HOUR вопросов в час на пользователя."
    ),
    responses=responses(401, 404, 422, 429, 503),
)
async def chat(data: ChatRequest, db: DbSession, embeddings: Embeddings, user: CurrentUser, request: Request):
    # только после входа и не больше assistant_per_hour вопросов в час: модель дорогая
    check_limit(user.id)
    # журнал действий: о чем спросили и по каким статьям
    request.state.event = {"question": data.messages[-1].content, "article_ids": data.article_ids,
                           "article_id": data.article_id}
    # задача и регион из личного кабинета: модель учитывает их, вопрос о задаче ищется по ее тексту
    profile = await load_profile(db, user.id)
    # статьи ищутся до начала потока, чтобы ошибку поиска можно было вернуть обычным ответом
    articles = await find_articles(db, embeddings, data, profile)
    return StreamingResponse(
        stream_answer(data, articles, profile),
        media_type="text/event-stream",
        # Caddy и nginx не должны копить ответ, иначе текст появится только в конце
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

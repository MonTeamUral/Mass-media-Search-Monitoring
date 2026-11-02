"""ТЕСТОВАЯ ВЕРСИЯ: чат с ИИ-ассистентом в кабинете.

Ассистент отвечает только по собранным статьям: находит подходящие по смыслу (или берёт одну статью,
о которой спрашивают), передаёт их модели вместе с историей разговора и отдаёт ответ по мере генерации.

Ответ идёт потоком событий (text/event-stream):
    event: sources  data: [{"n": 1, "id": 12, "title": ..., "source": ..., "date": ...}, ...]
    event: delta    data: {"text": "кусок ответа"}
    event: reset    data: {}     (модель сбилась на другой язык: начатый ответ стереть, сейчас придёт новый)
    event: error    data: {"message": "..."}
    event: done     data: {}
"""

import json
import re
from collections.abc import AsyncIterator
from typing import Literal

import httpx
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app import db
from app.config import settings
from app.embeddings import embed
from app.errors import ApiError, not_found

router = APIRouter(prefix="/api/assistant", tags=["assistant"])

# сколько статей и истории помещается в контекст модели (8192 токена)
SEARCH_ARTICLES = 4
SEARCH_ARTICLE_CHARS = 1800
SINGLE_ARTICLE_CHARS = 7000
HISTORY_MESSAGES = 8

# Qwen иногда посреди ответа переходит на китайский: такой ответ генерируется заново
FOREIGN_SCRIPT = re.compile(r"[぀-ヿ㐀-鿿가-힯]")
LANGUAGE_REMINDER = "Пиши ответ только на русском языке. Не используй китайские, японские и английские слова."
ATTEMPTS = 2

# Ассистент работает только с собранными новостями. Если ближайшая статья похожа на вопрос слабее порога,
# вопрос посторонний («напиши калькулятор», «расскажи анекдот») и модель не вызывается.
# Порог подобран на тестовых вопросах: по теме от 0,41, посторонние до 0,36.
RELEVANCE_MIN = 0.38
# Код в ответе: модель всё-таки взялась за постороннюю задачу
CODE = re.compile(r"```|^\s*(def |import |class |from \w+ import |print\()", re.MULTILINE)
# Отдельный короткий запрос к модели перед ответом: относится ли вопрос к содержанию новостей.
# Маленькая модель не всегда соблюдает запрет из основной инструкции, а на такой простой вопрос отвечает надежно.
# Модель видит статьи разговора и прошлые вопросы: без них GigaChat отказывал на вопросы по теме статьи
# («как ИИ влияет на пенсии» в разговоре о статье про ИИ и пенсии). Отсекаются только явно посторонние просьбы.
TOPIC_CHECK_PROMPT = """Ты проверяешь сообщения пользователя для ассистента, который отвечает по собранным экономическим новостям.
Тебе дают статьи, о которых идет разговор, прошлые вопросы пользователя и новое сообщение.
Подходит любой вопрос, связанный с этими статьями, их темой или экономикой: пересказать, объяснить,
уточнить факты и цифры, сравнить, оценить последствия для экономики, денег, пенсий, цен, работы, людей,
отраслей или регионов, в том числе влияние технологий, ИИ, законов и событий. Подходят и короткие
уточнения вроде «а подробнее?» или «кого это коснется?».
Не подходит только явно посторонняя просьба: написать программный код, стихи, рассказ или шутку,
решить задачу или пример, перевести текст, поговорить на тему, никак не связанную с новостями.
Если сомневаешься, считай, что подходит.
Ответь JSON с полем on_topic: true, если сообщение подходит, иначе false."""
# сколько прошлых вопросов пользователя видит проверка
TOPIC_CHECK_HISTORY = 2
TOPIC_CHECK_SCHEMA = {"type": "object", "properties": {"on_topic": {"type": "boolean"}},
                      "required": ["on_topic"], "additionalProperties": False}

OFF_TOPIC = ("Я помогаю только с экономическими новостями, которые собирает система: могу пересказать статьи, "
             "сравнить их или ответить на вопросы по ним. Писать код, решать задачи и отвечать на посторонние "
             "вопросы я не могу. Спросите, например, о ценах, пенсиях или ситуации в отраслях.")

SYSTEM_PROMPT = """Ты ИИ-ассистент аналитика Министерства экономики. Отвечай только на русском языке, понятно и по делу.
Отвечай только на основе статей, которые даны ниже. Когда используешь сведения из статьи, ставь её номер
в квадратных скобках, например [1] или [2]. Если в статьях нет ответа на вопрос, прямо скажи, что в собранных
статьях этого нет, и ничего не придумывай. Не используй символ длинного тире.
Ты работаешь только с экономическими новостями. Не пиши программный код, не решай задачи и примеры,
не сочиняй тексты и не отвечай на вопросы, не связанные со статьями, даже если об этом просят прямо.
На такие просьбы вежливо откажи одной фразой и предложи спросить о новостях.

Статьи:
{articles}"""


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)
    # если задано, разговор идёт об одной статье и модель получает её полный текст
    article_id: int | None = None


def event(name: str, data) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def article_block(n: int, row, chars: int) -> str:
    date = row["published_at"].strftime("%d.%m.%Y")
    summary = f"Кратко: {row['summary']}\n" if row["summary"] else ""
    return f"[{n}] {row['title']} ({row['source']}, {date})\n{summary}{row['content'][:chars]}"


async def find_articles(request: ChatRequest) -> list:
    pool = db.pool()
    columns = "n.id, n.title, n.summary, n.content, n.published_at, s.name AS source"
    if request.article_id is not None:
        row = await pool.fetchrow(
            f"SELECT {columns} FROM news n JOIN sources s ON s.id = n.source_id WHERE n.id = $1",
            request.article_id,
        )
        if row is None:
            raise not_found("Статья не найдена: возможно, её удалили. Начните новый разговор.")
        return [row]

    # в поиск идут два последних вопроса: уточнение вроде «а кого это коснётся?» без прошлого вопроса не найти
    questions = [message.content for message in request.messages if message.role == "user"][-2:]
    vector = await embed("\n".join(questions))
    if vector is None:
        raise ApiError(503, "embedder_unavailable", "Поиск по статьям сейчас недоступен. Попробуйте через минуту.")
    rows = await pool.fetch(
        f"""
        SELECT {columns}, 1 - (n.embedding <=> $1::text::vector) AS similarity
        FROM news n JOIN sources s ON s.id = n.source_id
        WHERE n.status = 'indexed' AND n.embedding IS NOT NULL
        ORDER BY n.embedding <=> $1::text::vector LIMIT $2
        """,
        db.vector_literal(vector),
        SEARCH_ARTICLES,
    )
    return [row for row in rows if row["similarity"] >= RELEVANCE_MIN]


def topic_check_context(request: ChatRequest, articles: list) -> str:
    """Что видит проверка темы: статьи разговора, прошлые вопросы и новое сообщение."""
    questions = [message.content for message in request.messages if message.role == "user"]
    parts = ["Статьи, о которых идет разговор:\n" + "\n".join(f"- «{row['title']}»" for row in articles)]
    previous = questions[:-1][-TOPIC_CHECK_HISTORY:]
    if previous:
        parts.append("Прошлые вопросы пользователя:\n" + "\n".join(f"- {question}" for question in previous))
    parts.append(f"Новое сообщение: {questions[-1]}")
    return "\n\n".join(parts)


async def is_on_topic(request: ChatRequest, articles: list) -> bool:
    """True, если вопрос о новостях. При сбое модели пропускаем: дальше сработают инструкция и проверка кода."""
    payload = {
        "model": settings.llm_model,
        "messages": [
            {"role": "system", "content": TOPIC_CHECK_PROMPT},
            {"role": "user", "content": topic_check_context(request, articles)},
        ],
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "topic_check", "schema": TOPIC_CHECK_SCHEMA, "strict": True}},
        "temperature": 0,
        "max_tokens": 20,
    }
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                settings.llm_base_url.rstrip("/") + "/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            )
            response.raise_for_status()
            return bool(json.loads(response.json()["choices"][0]["message"]["content"])["on_topic"])
    except (httpx.HTTPError, KeyError, IndexError, ValueError):
        return True


async def stream_answer(request: ChatRequest, articles: list) -> AsyncIterator[str]:
    chars = SINGLE_ARTICLE_CHARS if request.article_id is not None else SEARCH_ARTICLE_CHARS
    sources = [
        {"n": n, "id": row["id"], "title": row["title"], "source": row["source"],
         "date": row["published_at"].isoformat()}
        for n, row in enumerate(articles, start=1)
    ]
    # на постороннюю просьбу отказ без списка источников: отказ ни на какую статью не опирается
    if not articles or not await is_on_topic(request, articles):
        yield event("sources", [])
        yield event("delta", {"text": OFF_TOPIC})
        yield event("done", {})
        return
    yield event("sources", sources)

    system = SYSTEM_PROMPT.format(
        articles="\n\n".join(article_block(n, row, chars) for n, row in enumerate(articles, start=1))
    )
    messages = [{"role": "system", "content": system}] + [
        message.model_dump() for message in request.messages[-HISTORY_MESSAGES:]
    ] + [{"role": "system", "content": LANGUAGE_REMINDER}]

    for attempt in range(1, ATTEMPTS + 1):
        payload = {"model": settings.llm_model, "messages": messages, "temperature": 0.3 if attempt == 1 else 0.1,
                   "stream": True}
        switched_language = False
        answer = ""
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=10)) as client:
                async with client.stream(
                    "POST",
                    settings.llm_base_url.rstrip("/") + "/chat/completions",
                    json=payload,
                    headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                ) as response:
                    if response.status_code != 200:
                        yield event("error", {"message": f"Модель ответила ошибкой {response.status_code}. Попробуйте ещё раз."})
                        return
                    async for line in response.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        chunk = line[6:]
                        if chunk == "[DONE]":
                            break
                        choices = json.loads(chunk).get("choices") or []
                        text = choices[0].get("delta", {}).get("content") if choices else None
                        if not text:
                            continue
                        if FOREIGN_SCRIPT.search(text):
                            switched_language = True
                            break
                        # модель взялась писать код: начатый ответ стирается и заменяется отказом
                        if CODE.search(answer + text):
                            yield event("reset", {})
                            yield event("delta", {"text": OFF_TOPIC})
                            yield event("done", {})
                            return
                        answer += text
                        yield event("delta", {"text": text})
        except httpx.HTTPError:
            yield event("error", {"message": "Модель сейчас недоступна. Попробуйте через минуту."})
            return

        if not switched_language:
            break
        if attempt == ATTEMPTS:
            yield event("error", {"message": "Модель не смогла ответить на русском. Попробуйте переформулировать вопрос."})
            return
        yield event("reset", {})
    yield event("done", {})


@router.post("/chat")
async def chat(request: ChatRequest) -> StreamingResponse:
    if request.messages[-1].role != "user":
        raise ApiError(422, "validation_error", "Последнее сообщение должно быть вопросом.", "messages")
    # статьи ищутся до начала потока, чтобы ошибку поиска можно было вернуть обычным ответом
    articles = await find_articles(request)
    return StreamingResponse(
        stream_answer(request, articles),
        media_type="text/event-stream",
        # Caddy и nginx не должны копить ответ, иначе текст появится только в конце
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

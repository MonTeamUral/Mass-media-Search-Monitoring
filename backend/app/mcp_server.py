"""ТЕСТОВАЯ ВЕРСИЯ: MCP-сервер для ИИ-ассистентов (Cursor, Claude, OpenClaw и других) поверх базы live-demo.

Повторяет MCP-сервер из main (backend/app/mcp_server.py бэкендера): те же адреса, ключи и поиск с учетом
фокуса пользователя, только на asyncpg, как остальной backend этой ветки. В результатах дополнительно
приоритет новости, причины и надежность источника, есть инструмент «важные новости за период».

Адреса (внутри того же FastAPI, что и REST):
- /mcp            – Streamable HTTP (основной транспорт);
- /mcp/sse        – SSE для старых клиентов, сообщения они шлют на /mcp/messages/.

Авторизация: заголовок Authorization: Bearer <ключ из кабинета, раздел «Подключение ассистента»>.
Проверяется на каждом HTTP-запросе: нет ключа, ключ неверный или отозван – 401 еще до MCP.
"""

import contextvars
import hashlib
import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Any

from fastapi.responses import JSONResponse
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from app import db
from app.embeddings import embed

logger = logging.getLogger(__name__)

# новости российских СМИ: границы дней и даты в ответе по Москве
LOCAL_TZ = timezone(timedelta(hours=3))
DEFAULT_DAYS = 30
CANDIDATES = 50
EXCERPT_CHARS = 300
ARTICLE_MAX_CHARS = 20_000
# итоговая оценка в поиске: близость к запросу, к задаче пользователя и свежесть
WEIGHT_QUERY, WEIGHT_TASK, WEIGHT_FRESH = 0.6, 0.25, 0.15
FRESHNESS_HALF_LIFE_DAYS = 7
TRUST_LABELS = {"official": "официальный источник", "media": "СМИ", "other": "прочий источник"}
PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}

# id пользователя текущего запроса: кладет McpAuth, читают инструменты
current_user_id: contextvars.ContextVar[int | None] = contextvars.ContextVar("mcp_user_id", default=None)

INSTRUCTIONS = """\
Сервер ищет экономические новости российских СМИ для аналитика министерства экономики.
Каждый пользователь заранее задал в личном кабинете фокус – отрасль и текущую задачу; поиск сам учитывает
его, передавать отрасль не нужно. В ответе поиска поле focus показывает, какой фокус применен.
Порядок работы: search_economic_news – найти статьи по теме; get_important_news – что важного за период;
get_news_article – прочитать полный текст нужной статьи по id. Отвечая пользователю, ссылайся на статьи по url.
У статей есть priority (high, medium, low) с причинами и надежность источника: официальные источники
надежнее СМИ. Если summary_check = issues, выжимка расходится со статьей: опирайся на полный текст.
"""

server = MCPServer(name="mass-media-monitoring", title="Мониторинг СМИ", instructions=INSTRUCTIONS, version="0.1.0")

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


class SearchInputError(ValueError):
    """Неверные параметры: текст ошибки показывается модели, чтобы она поправила вызов."""


def require_user_id() -> int:
    user_id = current_user_id.get()
    if user_id is None:  # сюда не попасть мимо McpAuth, но на всякий случай
        raise ToolError("Нет авторизации: подключите ассистента с ключом доступа из личного кабинета.")
    return user_id


def resolve_period(date_from: date | None, date_to: date | None, default_days: int) -> tuple[datetime, datetime, dict]:
    end = date_to or datetime.now(LOCAL_TZ).date()
    start = date_from or end - timedelta(days=default_days)
    if start > end:
        raise ToolError(f"Начало периода ({start.isoformat()}) позже конца ({end.isoformat()}). Поменяйте даты местами.")
    # конец дня date_to включительно
    return (datetime.combine(start, time.min, LOCAL_TZ), datetime.combine(end + timedelta(days=1), time.min, LOCAL_TZ),
            {"from": start.isoformat(), "to": end.isoformat()})


def excerpt(content: str) -> str:
    plain = " ".join(content.split())
    if len(plain) <= EXCERPT_CHARS:
        return plain
    return plain[:EXCERPT_CHARS].rsplit(" ", 1)[0].rstrip(",.;:-") + "…"


def article_item(row, with_excerpt: bool = True) -> dict[str, Any]:
    item = {
        "id": row["id"],
        "title": row["title"],
        "source": row["source"],
        "source_trust": TRUST_LABELS.get(row["trust"], row["trust"]),
        "published_at": row["published_at"].astimezone(LOCAL_TZ).isoformat(),
        "url": row["url"],
        # выжимку, в которой сверка нашла расхождения со статьей, не отдаем: опора на текст статьи
        "summary": row["summary"] if row["summary_check"] != "issues" else None,
        "summary_check": row["summary_check"],
        "priority": row["priority"],
        "priority_reasons": list(row["priority_reasons"]),
    }
    if with_excerpt:
        item["excerpt"] = excerpt(row["content"])
    return item


async def load_focus(user_id: int) -> dict[str, Any]:
    row = await db.pool().fetchrow(
        """
        SELECT uc.industry_code, i.name AS industry_name, uc.task_text, uc.task_embedding::text AS task_vector
        FROM user_config uc LEFT JOIN industries i ON i.code = uc.industry_code WHERE uc.user_id = $1
        """,
        user_id,
    )
    if row is None:
        return {"industry_code": None, "industry_name": None, "task_text": "", "task_vector": None}
    return dict(row)


ARTICLE_COLUMNS = """
    n.id, n.title, n.url, n.summary, n.summary_check, n.content, n.published_at, n.priority, n.priority_reasons,
    s.name AS source, s.trust
"""
NO_FOCUS_NOTE = ("Фокус пользователя не задан: поиск шел по всем отраслям. Чтобы выдача учитывала отрасль "
                 "и задачу, их можно выбрать в личном кабинете.")


@server.tool(title="Поиск экономических новостей", annotations=READ_ONLY)
async def search_economic_news(
    query: Annotated[str, Field(min_length=2, max_length=500, description=(
        "Что искать – своими словами, на русском: тема, компания, событие, показатель. "
        "Например: «санкции и поставки газа в Европу», «ставка ЦБ и кредитование бизнеса»."))],
    date_from: Annotated[date | None, Field(
        description="Начало периода, ГГГГ-ММ-ДД, включительно. Если не указано – 30 дней до date_to.")] = None,
    date_to: Annotated[date | None, Field(
        description="Конец периода, ГГГГ-ММ-ДД, включительно. Если не указано – сегодня.")] = None,
    limit: Annotated[int, Field(ge=1, le=10, description="Сколько статей вернуть, от 1 до 10. По умолчанию 5.")] = 5,
) -> dict[str, Any]:
    """Ищет экономические новости по смыслу запроса с учетом фокуса пользователя.

    Используй, когда пользователь спрашивает о новостях, событиях, ситуации на рынке, в отрасли или
    в компании за какой-то период: «что нового по…», «найди новости про…», «что писали за неделю о…».
    Поиск смысловой: запрос не обязан совпадать со словами в статьях.

    Учитывает фокус пользователя из личного кабинета: показывает только новости его отрасли
    и поднимает выше статьи, близкие к его текущей задаче. Если фокус не задан, ищет по всем отраслям
    и сообщает об этом в поле note.

    Возвращает: focus – примененный фокус; period – период поиска; results – статьи по убыванию relevance (0..1),
    у каждой id, title, source, source_trust, published_at, url, summary, priority, priority_reasons и excerpt
    (начало текста). Для полного текста вызови get_news_article(id).
    """
    user_id = require_user_id()
    start, end, period = resolve_period(date_from, date_to, DEFAULT_DAYS)
    focus = await load_focus(user_id)
    vector = await embed(query.strip())
    if vector is None:
        raise ToolError("Сервис поиска временно недоступен. Повторите запрос через минуту.")

    async with db.pool().acquire() as connection, connection.transaction():
        # HNSW сначала находит ближайших, потом применяет фильтры; итеративное сканирование добирает LIMIT
        await connection.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        rows = await connection.fetch(
            f"""
            SELECT {ARTICLE_COLUMNS},
                   1 - (n.embedding <=> $1::text::vector) AS sim_query,
                   CASE WHEN $5::text IS NULL THEN NULL ELSE 1 - (n.embedding <=> $5::text::vector) END AS sim_task
            FROM news n JOIN sources s ON s.id = n.source_id
            WHERE n.status = 'indexed' AND n.embedding IS NOT NULL
              AND n.published_at >= $2 AND n.published_at < $3
              AND ($4::text IS NULL OR n.industry_codes @> ARRAY[$4::text])
            ORDER BY n.embedding <=> $1::text::vector
            LIMIT {CANDIDATES}
            """,
            db.vector_literal(vector), start, end, focus["industry_code"], focus["task_vector"],
        )

    weight_task = WEIGHT_TASK if focus["task_vector"] else 0.0
    total = WEIGHT_QUERY + weight_task + WEIGHT_FRESH
    now = datetime.now(timezone.utc)
    scored = []
    for row in rows:
        age_days = max(0.0, (now - row["published_at"]).total_seconds() / 86400)
        freshness = 0.5 ** (age_days / FRESHNESS_HALF_LIFE_DAYS)
        score = (WEIGHT_QUERY * row["sim_query"] + weight_task * (row["sim_task"] or 0.0)
                 + WEIGHT_FRESH * freshness) / total
        scored.append((score, row))
    scored.sort(key=lambda item: item[0], reverse=True)

    result: dict[str, Any] = {
        "focus": {"industry": focus["industry_name"], "task": focus["task_text"] or None},
        "period": period,
        "results": [{**article_item(row), "relevance": round(max(0.0, min(1.0, score)), 2)}
                    for score, row in scored[:limit]],
    }
    notes = [NO_FOCUS_NOTE] if focus["industry_code"] is None else []
    if not result["results"]:
        notes.append("За этот период подходящих новостей не нашлось. Можно расширить период (date_from, date_to) "
                     "или переформулировать запрос.")
    if notes:
        result["note"] = " ".join(notes)
    logger.info("MCP search_economic_news user_id=%s results=%s", user_id, len(result["results"]))
    return result


@server.tool(title="Важные новости за период", annotations=READ_ONLY)
async def get_important_news(
    date_from: Annotated[date | None, Field(
        description="Начало периода, ГГГГ-ММ-ДД, включительно. Если не указано – сегодня.")] = None,
    date_to: Annotated[date | None, Field(
        description="Конец периода, ГГГГ-ММ-ДД, включительно. Если не указано – сегодня.")] = None,
    include_medium: Annotated[bool, Field(
        description="Добавить новости среднего приоритета после высокого. По умолчанию только высокий.")] = False,
    limit: Annotated[int, Field(ge=1, le=20, description="Сколько статей вернуть, от 1 до 20. По умолчанию 10.")] = 10,
) -> dict[str, Any]:
    """Новости с высоким приоритетом за период, в отрасли пользователя, если фокус задан.

    Используй для вопросов «что важного сегодня», «главное за неделю», «что требует внимания».
    Приоритет ставит система: высокий – решения российских властей и Банка России и заметные события
    в регионе министерства (Свердловская область и Урал); средний – показатели, рынки, крупные компании.

    Возвращает: focus, period и results – статьи от высокого приоритета к среднему, внутри приоритета новые
    выше; у каждой id, title, source, source_trust, published_at, url, summary, priority и priority_reasons.
    """
    user_id = require_user_id()
    start, end, period = resolve_period(date_from, date_to, 0)
    focus = await load_focus(user_id)
    priorities = ["high", "medium"] if include_medium else ["high"]
    rows = await db.pool().fetch(
        f"""
        SELECT {ARTICLE_COLUMNS} FROM news n JOIN sources s ON s.id = n.source_id
        WHERE n.status = 'indexed' AND n.priority = ANY($3::text[])
          AND n.published_at >= $1 AND n.published_at < $2
          AND ($4::text IS NULL OR n.industry_codes @> ARRAY[$4::text])
        ORDER BY array_position($3::text[], n.priority), n.published_at DESC
        LIMIT $5
        """,
        start, end, priorities, focus["industry_code"], limit,
    )
    result: dict[str, Any] = {
        "focus": {"industry": focus["industry_name"], "task": focus["task_text"] or None},
        "period": period,
        "results": [article_item(row, with_excerpt=False) for row in rows],
    }
    notes = [NO_FOCUS_NOTE] if focus["industry_code"] is None else []
    if not rows:
        notes.append("Важных новостей за этот период нет. Можно расширить период или добавить средний приоритет "
                     "(include_medium = true).")
    if notes:
        result["note"] = " ".join(notes)
    return result


@server.tool(title="Полный текст новости", annotations=READ_ONLY)
async def get_news_article(
    id: Annotated[int, Field(ge=1, description="id статьи из результатов search_economic_news или get_important_news.")],
) -> dict[str, Any]:
    """Возвращает полный текст новости по ее id.

    Используй, когда выжимки мало: чтобы процитировать статью, уточнить цифры, даты и участников
    или подробно пересказать содержание.

    Возвращает: id, title, source, source_trust, published_at, url, industries, summary, summary_check
    (ok – выжимка сверена со статьей, issues – расходится, null – не проверялась), summary_issues,
    priority, priority_reasons, content (полный текст; если очень длинный, обрезан – тогда truncated = true).
    """
    require_user_id()
    row = await db.pool().fetchrow(
        f"""
        SELECT {ARTICLE_COLUMNS}, n.summary_issues,
               ARRAY(SELECT i.name FROM industries i WHERE i.code = ANY(n.industry_codes) ORDER BY i.name) AS industries
        FROM news n JOIN sources s ON s.id = n.source_id WHERE n.id = $1
        """,
        id,
    )
    if row is None:
        raise ToolError(f"Новости с id={id} нет. Возьмите id из результатов search_economic_news.")
    content = row["content"]
    return {
        **article_item(row, with_excerpt=False),
        "summary": row["summary"],
        "summary_issues": list(row["summary_issues"]),
        "industries": list(row["industries"]),
        "content": content[:ARTICLE_MAX_CHARS],
        "truncated": len(content) > ARTICLE_MAX_CHARS,
    }


# ---------- Авторизация по ключу доступа ----------

UNAUTHORIZED_MESSAGE = ("Нужен действующий ключ доступа. Создайте ключ в личном кабинете и передайте его "
                        "в заголовке Authorization: Bearer <ключ>.")


def bearer_token(scope: Scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name == b"authorization":
            scheme, _, token = value.decode("latin-1").partition(" ")
            if scheme.lower() == "bearer" and token.strip():
                return token.strip()
    return None


async def authenticate_api_token(token: str) -> int | None:
    """id пользователя по ключу или None, если ключа нет в базе или он отозван (хеш как в security.new_api_token)."""
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    # когда ключом пользовались, видно в кабинете; пишем не чаще раза в минуту
    return await db.pool().fetchval(
        """
        UPDATE api_tokens
        SET last_used_at = CASE WHEN last_used_at IS NULL OR last_used_at < now() - interval '1 minute'
                                THEN now() ELSE last_used_at END
        WHERE token_hash = $1 AND revoked_at IS NULL
        RETURNING user_id
        """,
        token_hash,
    )


class McpAuth:
    """ASGI-обертка: пускает к MCP только с действующим ключом и запоминает пользователя."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token = bearer_token(scope)
        user_id = await authenticate_api_token(token) if token else None
        if user_id is None:
            response = JSONResponse({"error": {"code": "unauthorized", "message": UNAUTHORIZED_MESSAGE}},
                                    status_code=401, headers={"WWW-Authenticate": "Bearer"})
            await response(scope, receive, send)
            return
        reset_token = current_user_id.set(user_id)
        try:
            await self.app(scope, receive, send)
        finally:
            current_user_id.reset(reset_token)


# ---------- ASGI-приложения транспорта ----------

# Проверку заголовка Host от DNS-rebinding делает SDK. Перед нами стоит Caddy, а без отключения SDK отвечал бы
# 421 на любой адрес, кроме localhost (в том числе на 192.168.102.24)
_security = TransportSecuritySettings(enable_dns_rebinding_protection=False)

# json_response – ответ обычным JSON, а не SSE-потоком; stateless_http – без сессий в памяти
_streamable_app = server.streamable_http_app(streamable_http_path="/mcp", json_response=True, stateless_http=True,
                                             transport_security=_security)
_sse_app = server.sse_app(sse_path="/mcp/sse", message_path="/mcp/messages/", transport_security=_security)

# Route, а не Mount: Mount("/mcp") перенаправлял бы /mcp на /mcp/
mcp_routes = [
    Route("/mcp", endpoint=McpAuth(_streamable_app)),
    Route("/mcp/sse", endpoint=McpAuth(_sse_app)),
    Route("/mcp/messages/", endpoint=McpAuth(_sse_app)),
]

# Менеджер сессий Streamable HTTP: его run() входит в lifespan приложения (app/main.py)
session_manager = server.session_manager

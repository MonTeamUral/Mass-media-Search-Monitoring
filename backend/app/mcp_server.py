"""MCP-сервер для ИИ-ассистентов: поиск новостей с учётом фокуса пользователя.

Адреса (внутри того же FastAPI, что и REST):
- /mcp            — Streamable HTTP (основной транспорт);
- /mcp/sse        — SSE для старых клиентов, сообщения они шлют на /mcp/messages/.

Авторизация: заголовок Authorization: Bearer <ключ из /api/tokens>. Проверяется на каждом HTTP-запросе:
нет ключа, ключ неверный или отозван — 401 ещё до MCP. По ключу находим пользователя, по пользователю —
его фокус (отрасль и задача). Учитывает ли его сервер или отбирает по нему сам ассистент, задает
настройка search_use_focus (app/config.py).
"""

import contextvars
import logging
import time
from datetime import date, timedelta
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from sqlalchemy import func, or_, select, update
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import settings
from app.db import SessionLocal
from app.errors import error_response
from app.models import ApiToken
from app.security import hash_api_token
from app.services.embeddings import EmbeddingsClient, EmbeddingsError
from app.services.news_search import SearchInputError, get_article, important_news, load_focus, search_news

logger = logging.getLogger(__name__)

# id пользователя текущего запроса. Кладёт McpAuth, читают инструменты.
# Задачи, которые SDK запускает для обработки запроса, получают копию контекста — значение видно и там.
current_user_id: contextvars.ContextVar[int | None] = contextvars.ContextVar("mcp_user_id", default=None)

# Клиент embedder создаётся в lifespan приложения (app/main.py) и передаётся сюда
_embeddings: EmbeddingsClient | None = None


def set_embeddings_client(client: EmbeddingsClient) -> None:
    global _embeddings
    _embeddings = client


if settings.search_use_focus:
    FOCUS_INSTRUCTIONS = (
        "Каждый пользователь заранее задал в личном кабинете фокус – отрасль и текущую задачу; поиск сам учитывает "
        "его, передавать отрасль не нужно. В ответе поиска поле focus показывает, какой фокус применен."
    )
else:
    FOCUS_INSTRUCTIONS = (
        "Пользователь задал в личном кабинете фокус – отрасль и текущую задачу; он приходит в поле focus каждого "
        "ответа. Поиск идет по всем новостям, поэтому отбирай и сортируй по фокусу сам: ставь выше статьи его "
        "отрасли (поле industries у статьи) и близкие к его задаче, посторонние темы не показывай, если о них "
        "не спросили."
    )

INSTRUCTIONS = f"""\
Сервер ищет новости российских СМИ для аналитика министерства. В базе все новости источников, не только
экономические.
{FOCUS_INSTRUCTIONS}
Порядок работы: search_economic_news – найти статьи по теме; get_important_news – что важного за период;
get_news_article – прочитать полный текст нужной статьи по id. Отвечая пользователю, ссылайся на статьи по url.
У статей есть приоритет: priority_score от 1 до 10 – важность для всех, priority_score_for_regions – для
регионов статьи (regions, коды субъектов РФ), priority (high от 7, medium от 4, low) и причины. abroad = only –
событие за рубежом, Россию не касается. Надежность источника: официальные источники надежнее СМИ. Если summary_check = issues, выжимка расходится со статьей: опирайся на полный текст.
"""

server = MCPServer(
    name="mass-media-monitoring",
    title="Мониторинг СМИ",
    instructions=INSTRUCTIONS,
    version="0.1.0",
)

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def require_user_id() -> int:
    user_id = current_user_id.get()
    if user_id is None:  # сюда не попасть мимо McpAuth, но на всякий случай
        raise ToolError("Нет авторизации: подключите ассистента с ключом доступа из личного кабинета.")
    return user_id


@server.tool(title="Поиск новостей", annotations=READ_ONLY)
async def search_economic_news(
    query: Annotated[
        str,
        Field(
            min_length=2,
            max_length=500,
            description=(
                "Что искать — своими словами, на русском: тема, компания, событие, показатель. "
                "Например: «санкции и поставки газа в Европу», «ставка ЦБ и кредитование бизнеса»."
            ),
        ),
    ],
    date_from: Annotated[
        date | None,
        Field(description="Начало периода, ГГГГ-ММ-ДД, включительно. Если не указано — 30 дней до date_to."),
    ] = None,
    date_to: Annotated[
        date | None,
        Field(description="Конец периода, ГГГГ-ММ-ДД, включительно. Если не указано — сегодня."),
    ] = None,
    limit: Annotated[
        int,
        Field(ge=1, le=10, description="Сколько статей вернуть, от 1 до 10. По умолчанию 5."),
    ] = 5,
) -> dict[str, Any]:
    """Ищет новости по смыслу запроса.

    Используй, когда пользователь спрашивает о новостях, событиях, ситуации на рынке, в отрасли или
    в компании за какой-то период: «что нового по…», «найди новости про…», «что писали за неделю о…».
    Поиск смысловой: запрос не обязан совпадать со словами в статьях. Имя инструмента осталось от первой
    версии, ищет он по всем новостям, не только экономическим.

    Фокус пользователя из личного кабинета (отрасль и задача) приходит в поле focus. Как он применен,
    сказано в описании сервера; если фокус не задан или отбирать по нему нужно самому, об этом скажет поле note.

    Возвращает: focus – фокус пользователя; period – период поиска; results – статьи по убыванию relevance
    (0..1), у каждой id, title, source, source_trust, published_at, url, summary (выжимка), summary_check,
    priority, priority_reasons, industries и excerpt (начало текста). Для полного текста вызови
    get_news_article(id).
    """
    user_id = require_user_id()
    if _embeddings is None:
        raise ToolError("Сервис поиска ещё запускается. Повторите запрос через несколько секунд.")

    started = time.perf_counter()
    async with SessionLocal() as db:
        focus = await load_focus(db, user_id)
        try:
            result = await search_news(db, _embeddings, focus, query, date_from, date_to, limit)
        except SearchInputError as exc:
            raise ToolError(str(exc)) from exc
        except EmbeddingsError as exc:
            logger.warning("MCP: embedder недоступен", exc_info=True)
            raise ToolError("Сервис поиска временно недоступен. Повторите запрос через минуту.") from exc

    logger.info(
        "MCP search_economic_news user_id=%s results=%s за %.2f с",
        user_id,
        len(result["results"]),
        time.perf_counter() - started,
    )
    return result


@server.tool(title="Важные новости за период", annotations=READ_ONLY)
async def get_important_news(
    date_from: Annotated[
        date | None,
        Field(description="Начало периода, ГГГГ-ММ-ДД, включительно. Если не указано – сегодня."),
    ] = None,
    date_to: Annotated[
        date | None,
        Field(description="Конец периода, ГГГГ-ММ-ДД, включительно. Если не указано – сегодня."),
    ] = None,
    include_medium: Annotated[
        bool,
        Field(description="Добавить новости среднего приоритета после высокого. По умолчанию только высокий."),
    ] = False,
    limit: Annotated[
        int,
        Field(ge=1, le=20, description="Сколько статей вернуть, от 1 до 20. По умолчанию 10."),
    ] = 10,
) -> dict[str, Any]:
    """Новости с высоким приоритетом для пользователя за период.

    Используй для вопросов «что важного сегодня», «главное за неделю», «что требует внимания».
    Приоритет ставит система по шкале 1–10: высокий (от 7) – решения российских властей и Банка России
    и события масштаба страны; средний (от 4) – показатели, рынки, крупные компании. Для статей о регионе
    пользователя (выбирается в кабинете, по умолчанию Свердловская область) решения властей региона и события
    в его городах весят больше.

    Возвращает: focus, period и results – статьи по убыванию приоритета для пользователя, при равенстве новые
    выше; у каждой id, title, source, source_trust, published_at, url, summary, summary_check, industries,
    priority, priority_score, priority_score_for_regions, regions, abroad и priority_reasons.
    """
    user_id = require_user_id()
    async with SessionLocal() as db:
        focus = await load_focus(db, user_id)
        try:
            return await important_news(db, focus, date_from, date_to, include_medium, limit)
        except SearchInputError as exc:
            raise ToolError(str(exc)) from exc


@server.tool(title="Полный текст новости", annotations=READ_ONLY)
async def get_news_article(
    id: Annotated[
        int, Field(ge=1, description="id статьи из результатов search_economic_news или get_important_news.")
    ],
) -> dict[str, Any]:
    """Возвращает полный текст новости по её id.

    Используй после search_economic_news, когда выжимки и начала текста мало: чтобы процитировать статью,
    уточнить цифры, даты и участников или подробно пересказать содержание.

    Возвращает: id, title, source, source_trust, published_at, url, industries (отрасли статьи), summary
    (выжимка), summary_check (ok – выжимка сверена со статьей, issues – расходится, null – не проверялась),
    summary_issues, priority, priority_reasons, content (полный текст; если он очень длинный, обрезан –
    тогда truncated = true).
    """
    require_user_id()
    async with SessionLocal() as db:
        article = await get_article(db, id)
    if article is None:
        raise ToolError(f"Новости с id={id} нет. Возьмите id из результатов search_economic_news.")
    return article


# ---------- Авторизация по ключу доступа ----------

UNAUTHORIZED_MESSAGE = (
    "Нужен действующий ключ доступа. Создайте ключ в личном кабинете и передайте его "
    "в заголовке Authorization: Bearer <ключ>."
)


def bearer_token(scope: Scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name == b"authorization":
            scheme, _, token = value.decode("latin-1").partition(" ")
            if scheme.lower() == "bearer" and token.strip():
                return token.strip()
    return None


async def authenticate_api_token(token: str) -> int | None:
    """id пользователя по ключу или None, если ключа нет в базе или он отозван."""
    async with SessionLocal() as db:
        row = (
            await db.execute(
                select(ApiToken.id, ApiToken.user_id).where(
                    ApiToken.token_hash == hash_api_token(token),
                    ApiToken.revoked_at.is_(None),
                )
            )
        ).first()
        if row is None:
            return None
        # Когда ключом пользовались — видно в кабинете. Пишем не чаще раза в минуту, чтобы не нагружать базу.
        await db.execute(
            update(ApiToken)
            .where(
                ApiToken.id == row.id,
                or_(ApiToken.last_used_at.is_(None), ApiToken.last_used_at < func.now() - timedelta(minutes=1)),
            )
            .values(last_used_at=func.now())
        )
        await db.commit()
        return row.user_id


class McpAuth:
    """ASGI-обёртка: пускает к MCP только с действующим ключом и запоминает пользователя."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token = bearer_token(scope)
        user_id = await authenticate_api_token(token) if token else None
        if user_id is None:
            response = error_response(401, "unauthorized", UNAUTHORIZED_MESSAGE, headers={"WWW-Authenticate": "Bearer"})
            await response(scope, receive, send)
            return
        reset_token = current_user_id.set(user_id)
        try:
            await self.app(scope, receive, send)
        finally:
            current_user_id.reset(reset_token)


# ---------- ASGI-приложения транспорта ----------

# Проверку заголовка Host от DNS-rebinding делает SDK. Перед нами стоит Caddy, который сам решает,
# какие домены пускать, а без отключения SDK отвечал бы 421 на любой домен, кроме localhost.
_security = TransportSecuritySettings(enable_dns_rebinding_protection=False)

# json_response — ответ обычным JSON, а не SSE-потоком; stateless_http — без сессий в памяти
# (у клиентов старой версии протокола). Серверу не нужно ничего слать клиенту по своей инициативе.
_streamable_app = server.streamable_http_app(
    streamable_http_path="/mcp",
    json_response=True,
    stateless_http=True,
    transport_security=_security,
)
_sse_app = server.sse_app(sse_path="/mcp/sse", message_path="/mcp/messages/", transport_security=_security)

# Маршруты добавляются в FastAPI как есть (Route, а не Mount): Mount("/mcp") перенаправлял бы /mcp на /mcp/.
# Каждый передаёт запрос целиком во внутреннее приложение SDK, где путь совпадает.
mcp_routes = [
    Route("/mcp", endpoint=McpAuth(_streamable_app)),
    Route("/mcp/sse", endpoint=McpAuth(_sse_app)),
    Route("/mcp/messages/", endpoint=McpAuth(_sse_app)),
]

# Менеджер сессий Streamable HTTP: его run() входит в lifespan приложения (app/main.py)
session_manager = server.session_manager

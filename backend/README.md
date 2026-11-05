# Backend

FastAPI-сервис: REST API личного кабинета (`/api`) и MCP-сервер для ИИ-ассистентов (`/mcp`). Задача — issue #15.

- Контракт REST: `contracts/openapi.yaml`. Живая документация бэкенда: `/api/docs`, схема — `/api/openapi.json`.
- Таблицы создают миграции `db/migrations` (dbmate), у бэкенда своих миграций нет.
- Векторы считает сервис `embedder` (`POST $EMBEDDINGS_URL`, формат OpenAI, вектор 1024).

## Запуск локально

Инфраструктура — в Docker, сам бэкенд — из IDE (Python 3.12, как в `Dockerfile`).

```powershell
# из корня репозитория: база (миграции применятся сами) и embedder
docker compose up -d postgres migrations embedder

# из папки backend
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env      # пароль базы — POSTGRES_PASSWORD из корневого .env
uvicorn app.main:app --reload
```

Документация: http://127.0.0.1:8000/api/docs. Целиком в Docker: `docker compose --profile app up -d --build backend`.

## Проверки

```powershell
pip install -r requirements-dev.txt
pytest                             # тесты; нужен только postgres из docker compose
python -m scripts.check_contract   # OpenAPI бэкенда против contracts/openapi.yaml
```

Тесты создают отдельную базу `<имя базы>_test` (тем же пользователем, что в `backend/.env`), применяют к ней
миграции из `db/migrations` и после каждого теста очищают таблицы. Рабочие данные не трогаются.
Embedder в тестах заменён заглушкой (`tests/fakes.py`).

С кабинетом: в `web/.env.development` поставить `VITE_API_MOCK=false` (не коммитить), затем `npm --prefix web run dev`.

## Кабинет: новости и чат ассистента

Эндпоинты для экранов кабинета (`app/routers/news.py`, `app/routers/assistant.py`), открыты без токена:

| Адрес | Что отдает |
|---|---|
| `GET /api/news` | лента, новые сверху (`limit` до 2000, по умолчанию 500) |
| `GET /api/news/{id}` | статья целиком и похожие по смыслу |
| `GET /api/news/{id}/original` | страница статьи, сохраненная collector в Garage |
| `GET /api/sources` | источники и счетчики по ним |
| `GET /api/search?q=` | поиск по смыслу |
| `POST /api/assistant/chat` | ответ ассистента потоком событий (text/event-stream) |

Чат отвечает любой моделью с API в формате OpenAI (`LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, на сервере
это шлюз GigaChat). Если в статьях нет ответа, ассистент ищет в интернете через SearXNG (`WEB_SEARCH_URL`,
сервис `searxng` в `docker-compose.live-demo.yml`) и берет только сайты из списков в `app/services/web_search.py`.
Сохраненные страницы читаются ключом S3 только на чтение (`S3_*`, см. `.env.example`).

## MCP

| Адрес | Транспорт |
|---|---|
| `http://localhost:8000/mcp` (на сервере `https://<домен>/mcp`) | Streamable HTTP |
| `http://localhost:8000/mcp/sse` | SSE для старых клиентов |

Авторизация — ключ из кабинета (`POST /api/tokens`) в заголовке `Authorization: Bearer msmm_…`.
Без ключа или с отозванным ключом — `401`.

Инструменты:
- `search_economic_news(query, date_from?, date_to?, limit=5)` – поиск по смыслу по всем новостям (имя осталось
  от первой версии). Фокус пользователя по умолчанию приходит в ответе, и отбирает по нему сам ассистент.
  С `SEARCH_USE_FOCUS=true` поиск учитывает фокус на сервере:
  только отрасль пользователя, выше – статьи, близкие к его задаче, и свежие. Период по умолчанию — 30 дней, `limit` ≤ 10.
  Веса пересортировки и другие параметры — `search_*` в `app/config.py` (переопределяются переменными окружения).
- `get_important_news(date_from?, date_to?, include_medium=false, limit=10)` – новости высокого приоритета
  за период, по умолчанию за сегодня.
- `get_news_article(id)` – полный текст статьи.

### Тестовые данные

Пока collector и ai-worker не наполнили базу, искать нечего:

```powershell
python -m scripts.seed_news          # ~15 выдуманных новостей с векторами, статус indexed
python -m scripts.seed_news --clean  # удалить их
```

### MCP Inspector

```powershell
npx @modelcontextprotocol/inspector
```

Add Servers → Server ID — любое имя (например `news-monitoring`), Transport — `streamable-http`,
URL — `http://localhost:8000/mcp` → Add. В Settings карточки добавить заголовок
`Authorization: Bearer msmm_…`, включить тумблер (Connected) → Tools → List Tools: должны быть оба инструмента.

### Cursor

`~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "news-monitoring": {
      "url": "http://localhost:8000/mcp",
      "headers": { "Authorization": "Bearer msmm_…" }
    }
  }
}
```

### Claude Desktop и другие клиенты без заголовков — через mcp-remote

`claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "news-monitoring": {
      "command": "npx",
      "args": ["mcp-remote", "http://localhost:8000/mcp", "--header", "Authorization:${AUTH_HEADER}"],
      "env": { "AUTH_HEADER": "Bearer msmm_…" }
    }
  }
}
```

Заголовок передаётся через переменную окружения, потому что пробел в аргументе ломает запуск на Windows.
Для `http://` не на localhost mcp-remote нужен флаг `--allow-http`.

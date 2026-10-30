# ai-service

Сервис ИИ-обработки для системы мониторинга СМИ: принимает новости от Collector,
хранит их в векторной БД (Qdrant) и формирует стандартизированные RAG-сводки
через GigaChat API со ссылками на первоисточники.

Подробная документация: [DOC.md](DOC.md) — форматы данных, схема БД, полное
описание API, логика RAG-пайплайна и конфигурация.

**Стек:** Python 3.11+, FastAPI, pydantic v2, официальный SDK `gigachat`,
`qdrant-client`.

## Возможности

- **Приём новостей** (`POST /api/v1/news`): батч до 100 сообщений, идемпотентно
  по `external_id`, автоматический чанкинг длинных текстов, батч-эмбеддинги
  GigaChat (`Embeddings-2`, 1024 координаты).
- **RAG-сводка** (`POST /api/v1/summaries`): векторный поиск с фильтрами
  (период, источники, типы, темы) → нумерованный контекст → GigaChat
  (`GigaChat-2-Max`) со **strict JSON-схемой** → валидация цитат (повтор при
  ссылках на несуществующие номера) → ответ с `sources[]` и ссылками на
  первоисточники.
- **Отладочный поиск** (`POST /api/v1/search`): retrieval без генерации.
- **Векторная БД**: локальный Qdrant (файловое хранилище в `QDRANT_PATH`) или
  сервер/облако (`QDRANT_URL` + `QDRANT_API_KEY`) — один код на оба варианта.

## Быстрый старт

```bash
cd ai-service
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env   # заполнить GIGACHAT_CREDENTIALS
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8001
```

Swagger: <http://localhost:8001/docs>

Тесты (не требуют сети и ключей — LLM подменяется фейком):

```bash
.venv/bin/python -m pytest
```

Docker:

```bash
docker build -t ai-service .
docker run -p 8001:8001 -v ai-data:/app/data --env-file .env ai-service
```

## Конфигурация

См. [.env.example](.env.example). Ключевые переменные:

| Переменная | Назначение |
|---|---|
| `GIGACHAT_CREDENTIALS` (алиас `LLM_API_KEY`) | Ключ авторизации GigaChat API |
| `GIGACHAT_MODEL` / `GIGACHAT_EMBEDDINGS_MODEL` | Модели генерации и эмбеддингов |
| `QDRANT_PATH` / `QDRANT_URL` | Локальное хранилище **или** сервер/облако |
| `RAG_MAX_DOCUMENTS`, `RAG_MIN_SCORE` | Количество документов и порог релевантности |
| `EMBEDDING_QUERY_INSTRUCTION` | Префикс запроса для retrieval-моделей (EmbeddingsGigaR) |

## API

### `POST /api/v1/news` — приём пакета новостей

Вход (1–100 элементов):

```json
[
  {
    "external_id": "tass-2026-1019-123",
    "url": "https://tass.ru/ekonomika/20261019-minpromtorg.html",
    "source": "ТАСС",
    "type": "news",
    "title": "Минпромторг анонсировал новые меры поддержки машиностроения",
    "content": "Полный текст сообщения...",
    "published_at": "2026-10-19T10:12:00+03:00",
    "topics": ["Экономика", "Промышленность"],
    "lang": "ru"
  }
]
```

`type`: `news` | `tender` | `report` | `query`.

Выход:

```json
{
  "accepted": 1, "created": 1, "updated": 0, "failed": 0,
  "results": [{"external_id": "tass-2026-1019-123", "status": "created", "chunks": 1, "error": null}]
}
```

Повторная отправка того же `external_id` обновляет запись (статус `updated`).

### `GET /api/v1/news` — список с фильтрами

Параметры: `source`, `type`, `topic`, `date_from`, `date_to`, `limit`, `offset`.

### `DELETE /api/v1/news/{external_id}` — удалить новость

### `POST /api/v1/summaries` — RAG-сводка

Вход:

```json
{
  "prompt": "Какие основные тенденции в сфере машиностроения за последнюю неделю?",
  "date_from": "2026-10-12T00:00:00+03:00",
  "date_to": "2026-10-19T23:59:59+03:00",
  "filters": {"sources": ["ТАСС"], "types": ["news"], "topics": ["Машиностроение"]},
  "max_documents": 10
}
```

Все поля кроме `prompt` необязательны.

Выход:

```json
{
  "insufficient_data": false,
  "intro": "По результатам анализа последних 7 дней выделяются три тенденции.",
  "points": [
    {
      "title": "Рост государственной поддержки",
      "text": "Анонсированы новые меры субсидирования и льготного лизинга.",
      "source_ids": [1, 3]
    }
  ],
  "conclusion": "Стоит отслеживать развитие мер поддержки.",
  "sources": [
    {
      "id": 1,
      "external_id": "tass-2026-1019-123",
      "title": "Минпромторг анонсировал новые меры поддержки машиностроения",
      "url": "https://tass.ru/ekonomika/20261019-minpromtorg.html",
      "source": "ТАСС",
      "type": "news",
      "published_at": "2026-10-19T10:12:00+03:00",
      "relevance": 0.87
    }
  ],
  "meta": {
    "model": "GigaChat-2-Max",
    "embedding_model": "Embeddings-2",
    "documents_found": 23,
    "documents_used": 10,
    "generated_at": "2026-10-19T12:00:00+03:00",
    "usage": {"prompt_tokens": 3120, "completion_tokens": 410, "total_tokens": 3530}
  }
}
```

Каждый элемент `points[].source_ids` указывает на `id` из `sources[]` — это
гарантированно: сервис отбрасывает выдуманные моделию номера (и повторяет
генерацию при попытке сослаться на несуществующий источник). Если данных по
запросу нет — `insufficient_data: true`, `points: []`.

### `POST /api/v1/search` — отладочный векторный поиск

Вход: `{"query": "...", "limit": 10}` (+ те же фильтры, что у сводки). Выход:
`results[]` с `relevance` и `snippet`.

### `GET /health`, `GET /readyz`

Живость процесса и доступность векторной БД.

## Как это работает

1. **Ingestion**: валидация pydantic → чанкинг текста (>3500 символов — по
   абзацам с перекрытием 200 символов; Embeddings-2 ограничен 512 токенами) →
   батч-эмбеддинги (по 32 строки, при ошибке батча — по одному) → upsert в
   Qdrant (id = UUIDv5 от `external_id`, коллекция с Cosine-метрикой).
2. **Retrieval**: эмбеддинг запроса → поиск с payload-фильтрами и порогом
   `RAG_MIN_SCORE` → дедупликация по `external_id` → смешивание косинусной
   близости со «свежестью» (time-decay с полупериодом 7 дней) → топ-N.
3. **Генерация**: нумерованный контекст `[N] Заголовок | Источник | Дата | URL`
   + системный промпт (отвечать только по материалам, цитировать `[N]`) →
   GigaChat со strict JSON-схемой (`SummaryDraft`).
4. **Валидация цитат**: номера из `source_ids` сверяются с контекстом; при
   нарушении — одна повторная генерация с correction-промптом, затем «санация»
   (выводы без валидных ссылок отбрасываются, иначе — фолбэк
   `insufficient_data` с первоисточниками).

## Ограничения (MVP)

- Синхронные эндпоинты сводки (до ~20–30 сек); стриминг не реализован.
- RabbitMQ-конsumer и публикация результатов в Backend — следующий этап
  (форматы ingestion/summary выше уже служат контрактом).
- Аутентификация входящих запросов не реализована (предполагается внутренняя
  сеть); при необходимости добавить `X-API-Key`.

# Документация ai-service

Сервис ИИ-обработки системы «Мониторинг СМИ и поисковых запросов»: принимает
новости от Collector, хранит их в векторной БД (Qdrant) и формирует
стандартизированные RAG-сводки через GigaChat API со ссылками на
первоисточники.

---

## 1. Назначение и место в системе

По схеме из корневого Readme Collector собирает данные и ставит задачи в
RabbitMQ, ai-service обрабатывает их через LLM и отправляет результаты в
Backend, Frontend показывает сводки госслужащему.

В текущей итерации ai-service — автономный HTTP-сервис с двумя главными
ролями:

| Роль | Эндпоинт | Кто вызывает |
|---|---|---|
| Хранилище новостей с семантическим поиском | `POST /api/v1/news` | Collector (или Backend) |
| RAG-сводка по запросу | `POST /api/v1/summaries` | Backend / Frontend (через Backend) |

Форматы входа и выхода сервиса являются контрактом для будущего
RabbitMQ-consumer: сообщение из очереди должно содержать те же поля, что и
тело `POST /api/v1/news`.

## 2. Архитектура

```
Collector ──HTTP POST /api/v1/news──▶ ai-service ──▶ Qdrant (векторная БД)
                                                   │
Backend/Frontend ──POST /api/v1/summaries──▶ ai-service
                                               │  retrieval (эмбеддинг запроса
                                               │  + фильтры + косинусная близость)
                                               ▼
                                          GigaChat API
                                       (GigaChat-2-Max,
                                        Embeddings-2)
```

### Структура кода

```
ai-service/
├── app/
│   ├── main.py                 # create_app(), lifespan, обработчики ошибок
│   ├── core/
│   │   ├── config.py           # Settings (pydantic-settings, env + .env)
│   │   └── logging.py
│   ├── api/
│   │   ├── deps.py             # DI-фикстуры (settings, store, сервисы)
│   │   └── routers/
│   │       ├── health.py       # /health, /readyz
│   │       ├── news.py         # приём/список/удаление новостей
│   │       └── summaries.py    # RAG-сводка, отладочный поиск
│   ├── models/
│   │   ├── news.py             # NewsItemIn/Out, IngestResponse, DeleteResponse
│   │   └── summary.py          # SummaryRequest/Response, SummaryDraft, Search*
│   ├── services/
│   │   ├── gigachat_client.py  # обёртка над SDK gigachat (embeddings, chat)
│   │   ├── vector_store.py     # Qdrant: upsert, поиск, фильтры, выборки
│   │   ├── chunking.py         # разбиение текста на чанки
│   │   ├── ingest.py           # пайплайн приёма новостей
│   │   └── rag.py              # retrieval → генерация → валидация цитат
│   └── prompts/
│       └── summary_system.md   # системный промпт сводки
├── tests/                      # pytest (LLM подменяется фейком)
├── pyproject.toml
├── Dockerfile
└── .env.example
```

### Стек и зависимости

- **Python 3.11+**, **FastAPI**, **pydantic v2**, **pydantic-settings**
- **gigachat** — официальный SDK GigaChat (автообновление OAuth-токена,
  retry, async-методы `achat`, `aembeddings`)
- **qdrant-client** — векторная БД: in-process локальный режим или
  сервер/облако; переключение только конфигурацией
- **pytest**, **pytest-asyncio** — тесты (внешние зависимости не нужны)

## 3. Конфигурация

Все параметры — переменные окружения или `.env` (см. `.env.example`).

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `GIGACHAT_CREDENTIALS` (алиас `LLM_API_KEY`) | — | Ключ авторизации GigaChat API |
| `GIGACHAT_SCOPE` | `GIGACHAT_API_PACS` | Область доступа ключа |
| `GIGACHAT_BASE_URL` (алиас `LLM_API_URL`) | `https://api.giga.chat/v1` | Базовый URL API |
| `GIGACHAT_MODEL` | `GigaChat-2-Max` | Модель генерации сводок |
| `GIGACHAT_EMBEDDINGS_MODEL` | `Embeddings-2` | Модель эмбеддингов (1024 координаты) |
| `GIGACHAT_VERIFY_SSL` | `false` | Проверка TLS (в проде — `true` + CA-сертификат Минцифры) |
| `GIGACHAT_TIMEOUT` | `60` | Таймаут запросов к API, сек |
| `GIGACHAT_MAX_RETRIES` | `3` | Автоповторы при 429/5xx |
| `QDRANT_PATH` | `./data/qdrant` | Локальный режим: каталог файлового хранилища |
| `QDRANT_URL` / `QDRANT_API_KEY` | — | Режим сервера/облака (альтернатива `QDRANT_PATH`) |
| `QDRANT_COLLECTION` | `news` | Имя коллекции |
| `EMBEDDING_DIM` | авто | Размерность векторов; если не задана — определяется при старте пробным запросом |
| `INGEST_BATCH_SIZE` | `32` | Размер батча эмбеддингов при приёме |
| `INGEST_MAX_ITEMS` | `100` | Максимум сообщений в одном POST |
| `CHUNK_MAX_CHARS` | `3500` | Максимальный размер чанка (≈512 токенов Embeddings-2) |
| `CHUNK_OVERLAP_CHARS` | `200` | Перекрытие чанков |
| `RAG_MAX_DOCUMENTS` | `10` | Сколько документов участвует в контексте по умолчанию |
| `RAG_TOP_K_MULTIPLIER` | `2` | Во сколько раз шире брать кандидатов на retrieval |
| `RAG_MIN_SCORE` | `0.45` | Порог косинусной близости |
| `RAG_DOC_MAX_CHARS` | `600` | Обрезка текста документа в контексте LLM |
| `RAG_MAX_TOKENS` | `2000` | Лимит генерации сводки |
| `RAG_RECENCY_HALF_LIFE_DAYS` | `7` | Полупериод «свежести» при ранжировании |
| `RAG_RECENCY_WEIGHT` | `0.25` | Доля веса свежести в итоговой сортировке |
| `EMBEDDING_QUERY_INSTRUCTION` | пусто | Префикс запроса для retrieval-моделей (`EmbeddingsGigaR`) |
| `LOG_LEVEL` | `INFO` | Уровень логирования |

## 4. Формат хранения данных (Qdrant)

Коллекция `news` (имя — `QDRANT_COLLECTION`), метрика **Cosine**, размерность —
от выбранной модели эмбеддингов (1024 для `Embeddings-2`).

Одна точка = один чанк новости. Длинные новости хранятся в нескольких точках
с общим `external_id` и разными `chunk_index`.

- **id точки**: `UUIDv5(неймспейс, "{external_id}::{chunk_index}")` —
  повторная загрузка той же новости перезаписывает точки, не создавая дублей.
- **vector**: эмбеддинг текста `"{заголовок}\n{чанк}"`.

**payload:**

| Поле | Тип | Описание |
|---|---|---|
| `external_id` | string | Внешний ID сообщения (уникален у Collector) |
| `chunk_index` | int | Номер чанка (0 — первый) |
| `url` | string | Ссылка на первоисточник |
| `source` | string | Название источника («ТАСС», «РБК»…) |
| `type` | string | `news` \| `tender` \| `report` \| `query` |
| `title` | string | Заголовок |
| `content` | string | Текст чанка |
| `published_at` | string | Дата публикации, ISO 8601 (UTC) |
| `published_ts` | float | Та же дата как unix-время — для range-фильтров по периоду |
| `topics` | string[] | Темы (матчатся пересечением) |
| `lang` | string | Язык, ISO 639-1 |
| `ingested_at` | string | Когда сервис принял сообщение, ISO 8601 (UTC) |

При обновлении новости с меньшим числом чанков устаревшие точки удаляются.

## 5. Эндпоинты

Swagger UI: `http://<host>:8001/docs`, OpenAPI: `/openapi.json`.

### 5.1. `POST /api/v1/news` — приём пакета новостей

Принимает JSON-массив из 1..`INGEST_MAX_ITEMS` объектов. Идемпотентен по
`external_id`: повторная отправка обновляет запись (статус `updated`).

**Вход:**

```json
[
  {
    "external_id": "tass-2026-1019-123",
    "url": "https://tass.ru/ekonomika/20261019-minpromtorg.html",
    "source": "ТАСС",
    "type": "news",
    "title": "Минпромторг анонсировал новые меры поддержки машиностроения",
    "content": "Минпромторг России представил новый пакет мер поддержки...",
    "published_at": "2026-10-19T10:12:00+03:00",
    "topics": ["Экономика", "Промышленность"],
    "lang": "ru"
  }
]
```

| Поле | Обяз. | Ограничения |
|---|---|---|
| `external_id` | да | 1–256 символов |
| `url` | да | должен начинаться с `http://`/`https://` |
| `source` | да | 1–200 символов |
| `type` | нет | по умолчанию `news` |
| `title` | да | 1–500 символов |
| `content` | да | любой текст; длинный автоматически режется на чанки |
| `published_at` | да | ISO 8601; без таймзоны трактуется как UTC |
| `topics` | нет | до 30 тем, пустые отбрасываются, дубли убираются |
| `lang` | нет | по умолчанию `ru` |

**Выход (200):**

```json
{
  "accepted": 1, "created": 1, "updated": 0, "failed": 0,
  "results": [
    {"external_id": "tass-2026-1019-123", "status": "created", "chunks": 1, "error": null}
  ]
}
```

`status`: `created` | `updated` | `failed` (с текстом ошибки в `error` —
например, при недоступности GigaChat; батч при этом не теряет остальные
элементы). Пустой массив → 422, превышение лимита → 422.

### 5.2. `GET /api/v1/news` — список новостей

Параметры: `source`, `type`, `topic`, `date_from`, `date_to` (по
`published_at`), `limit` (1–200, по умолчанию 50), `offset`.

**Выход (200):**

```json
{
  "total": 1248,
  "items": [
    {
      "external_id": "tass-2026-1019-123",
      "url": "https://tass.ru/ekonomika/20261019-minpromtorg.html",
      "source": "ТАСС", "type": "news",
      "title": "Минпромторг анонсировал новые меры поддержки машиностроения",
      "content": "Минпромторг России представил...",
      "published_at": "2026-10-19T07:12:00Z",
      "topics": ["Экономика", "Промышленность"], "lang": "ru",
      "ingested_at": "2026-10-19T07:13:02Z"
    }
  ]
}
```

### 5.3. `DELETE /api/v1/news/{external_id}` — удаление

Удаляет все чанки новости. **200**: `{"external_id": "...", "deleted_chunks": 2}`;
**404**, если не найдена.

### 5.4. `POST /api/v1/summaries` — RAG-сводка

Главный эндпоинт. Выполняет retrieval по векторной БД и генерирует ответ через
GigaChat со строгой JSON-схемой.

**Вход:**

```json
{
  "prompt": "Какие основные тенденции в сфере машиностроения за последнюю неделю?",
  "date_from": "2026-10-12T00:00:00+03:00",
  "date_to": "2026-10-19T23:59:59+03:00",
  "filters": {
    "sources": ["ТАСС", "РБК"],
    "types": ["news", "tender"],
    "topics": ["Машиностроение"]
  },
  "max_documents": 10
}
```

Обязателен только `prompt` (2–2000 символов). Фильтры опциональны; пустые
списки означают «без ограничения». `max_documents` — 1..20, по умолчанию
`RAG_MAX_DOCUMENTS`. `date_from` > `date_to` → 422.

**Выход (200):**

```json
{
  "insufficient_data": false,
  "intro": "По результатам анализа последних 7 дней выделяются три тенденции.",
  "points": [
    {
      "title": "Рост государственной поддержки",
      "text": "Минпромторг анонсировал субсидирование ставок и льготный лизинг.",
      "source_ids": [1, 3]
    }
  ],
  "conclusion": "Стоит отслеживать развитие мер поддержки в следующем периоде.",
  "sources": [
    {
      "id": 1,
      "external_id": "tass-2026-1019-123",
      "title": "Минпромторг анонсировал новые меры поддержки машиностроения",
      "url": "https://tass.ru/ekonomika/20261019-minpromtorg.html",
      "source": "ТАСС",
      "type": "news",
      "published_at": "2026-10-19T07:12:00Z",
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

**Гарантия ссылок:** каждый элемент `points[].source_ids` указывает на `id` из
`sources[]`. Сервис не допускает выдуманных моделю номеров (см. §6, шаг 4).
`sources[].url` — ссылка на первоисточник, которую Frontend показывает у
каждого вывода (критерий №4 паспорта проекта).

**Фолбэк:** если по запросу нет данных (БД пуста, ничего не прошло порог
релевантности, период не покрыт) — `insufficient_data: true`, `points: []`,
`intro` с пояснением. Если модель не смогла дать ни одного вывода с валидными
ссылками — тоже `insufficient_data: true`, но `sources` содержит найденные
материалы, чтобы госслужащий увидел первоисточники.

### 5.5. `POST /api/v1/search` — отладочный поиск

Retrieval без генерации — для проверки релевантности при настройке порогов.

**Вход:** `{"query": "...", "limit": 10, "date_from": null, "date_to": null, "filters": {...}}`
**Выход:** `{"query": "...", "documents_found": 3, "results": [{"external_id": "...", "title": "...", "url": "...", "source": "ТАСС", "type": "news", "published_at": "...", "topics": [], "relevance": 0.87, "snippet": "начало текста чанка..."}]}`

### 5.6. `GET /health` и `GET /readyz`

- `/health` — живость процесса, всегда `{"status": "ok"}`.
- `/readyz` — доступность векторной БД; при недоступности — 503.

## 6. Логика работы

### 6.1. Приём новости (`POST /api/v1/news`)

1. **Валидация** pydantic-моделью `NewsItemIn` (URL, даты, типы).
2. **Чанкинг**: текст ≤ `CHUNK_MAX_CHARS` — один чанк; длинный — по абзацам
   с перекрытием `CHUNK_OVERLAP_CHARS`; сверхдлинный абзац режется по символам.
3. **Батч-эмбеддинг**: текст чанка = `заголовок + "\n" + чанк"`, батчи по
   `INGEST_BATCH_SIZE`; при ошибке батча — по одному тексту, чтобы падение не
   теряло весь пакет.
4. **Upsert** в Qdrant: точки с UUIDv5; устаревшие чанки (если новость
   уменьшилась) удаляются.

### 6.2. RAG-сводка (`POST /api/v1/summaries`)

1. **Эмбеддинг запроса** (с префиксом `EMBEDDING_QUERY_INSTRUCTION`, если
   задан — для retrieval-моделей вроде `EmbeddingsGigaR`).
2. **Retrieval**: фильтры Qdrant (`published_ts`-диапазон, `source`, `type`,
   `topics`) → выборка `max_documents × RAG_TOP_K_MULTIPLIER` → отсечение по
   `RAG_MIN_SCORE` → дедупликация по `external_id` (остаётся лучший чанк) →
   сортировка `(1-w)·близость + w·exp(-возраст/полупериод)` → топ-N.
3. **Контекст**: нумерованные блоки `[N] Заголовок | Источник | Дата | URL` +
   текст (до `RAG_DOC_MAX_CHARS`).
4. **Генерация**: системный промпт «отвечать только по материалам, цитировать
   `[N]`, не выдумывать факты» + GigaChat с `response_format=json_schema`
   (strict) для схемы `SummaryDraft` (`insufficient_data`, `intro`, `points[]`
   с `source_ids`, `conclusion`); схема передаётся инлайном без `$ref`.
5. **Валидация цитат**: номера из `source_ids` сверяются с контекстом. При
   наличии несуществующих — **одна** повторная генерация с correction-промптом
   («допустимы только 1..N»). Затем санация: невалидные номера выбрасываются,
   выводы без единой валидной ссылки отбрасываются; если не осталось ни одного
   вывода — фолбэк `insufficient_data` (см. §5.4).
6. **Сборка ответа**: маппинг номеров на `sources[]`, заполнение `meta`
   (модели, счётчики документов, usage токенов двух попыток).

### 6.3. Обработка ошибок

| Условие | Ответ |
|---|---|
| Ошибка валидации входа | 422 с деталями pydantic |
| Пустой пакет / превышен лимит | 422 |
| Новость не найдена (DELETE) | 404 |
| Ошибка GigaChat API (таймаут, 4xx/5xx, обрезанный ответ) | 502 `{"detail": "Ошибка LLM API: ..."}` |
| Ошибка/недоступность Qdrant | 503 `{"detail": "Векторная БД недоступна: ..."}` |
| Ошибка эмбеддинга при приёме | элемент пакета получает `status: "failed"`, остальные обрабатываются |

Ошибки GigaChat при **приёме** не роняют запрос — пакет обрабатывается
поэлементно. Ошибки при **сводке** возвращают 502: клиент может повторить
запрос.

## 7. Запуск

### Локально

```bash
cd ai-service
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env   # заполнить GIGACHAT_CREDENTIALS
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8001
```

### Docker

```bash
docker build -t ai-service .
docker run -p 8001:8001 -v ai-data:/app/data --env-file .env ai-service
```

Объём `/app/data` хранит локальный Qdrant.

### Режимы векторной БД

- **Локально (по умолчанию)**: `QDRANT_PATH` — файловое хранилище без
  отдельного сервиса; подходит для разработки и MVP.
- **Сервер/облако**: задать `QDRANT_URL` (и `QDRANT_API_KEY` для Qdrant
  Cloud) вместо `QDRANT_PATH` — код не меняется.

## 8. Тестирование

```bash
.venv/bin/python -m pytest
```

25 тестов: чанкинг, ingestion (идемпотентность, фильтры, удаление), retrieval
и RAG (цитаты, повтор генерации, фолбэки, фильтр по периоду), инлайн
JSON-схемы, health-эндпоинты. Внешние сервисы не нужны: LLM подменяется
детерминированным фейком (`tests/conftest.py`), Qdrant работает в локальном
режиме во временном каталоге.

## 9. Ограничения MVP и планы

- Синхронные эндпоинты сводки (ответ занимает до ~20–30 сек); стриминг не реализован.
- RabbitMQ-consumer и публикация результатов в Backend — следующий этап;
  форматы §5.1 и §5.4 уже служат контрактом.
- Классификация/приоритизация новостей (критерий №3 паспорта) — планируется
  отдельным эндпоинтом поверх того же клиента GigaChat.
- Аутентификация входящих запросов не реализована (предполагается внутренняя
  сеть); при публикации наружу добавить `X-API-Key`.
- Склейка дублей одного события из разных источников — вне MVP (см. web/MVP.md).

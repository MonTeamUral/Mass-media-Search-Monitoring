# Инфраструктура

Всё, на чём работают сервисы команды: PostgreSQL с pgvector, RabbitMQ, хранилище оригиналов Garage (S3), сервис эмбеддингов embedder и reverse proxy Caddy. Архитектура и контракты описаны на странице архитектуры и в `docs/`.

```
docker-compose.yml           все сервисы; инфраструктура стартует всегда, сервисы команды — с профилем app
docker-compose.override.yml  локальная разработка: открывает порты на 127.0.0.1
docker-compose.prod.yml      сервер: Caddy на порту 80 и ежедневный бэкап базы
docker-compose.lan.yml       сервер, по желанию: база, панель RabbitMQ и Swagger эмбеддингов в локальную сеть
docker-compose.home.yml      домашний сервер: HTTPS на портах 80 и 443 (поверх prod, HOME_SERVER.md)
.env.example                 все переменные окружения, копируется в .env
db/migrations/               SQL-миграции, применяются автоматически при старте
infra/rabbitmq/init.sh       очереди и пользователи RabbitMQ, запускается автоматически
infra/garage/                конфиг Garage и разовая инициализация
infra/check.sh               проверка всей инфраструктуры
infra/caddy/Caddyfile        маршруты: /api и /mcp → backend, остальное → web
infra/caddy/Caddyfile.home   те же маршруты по HTTPS для домашнего сервера
infra/certs/                 корневой сертификат Минцифры для GigaChat
```

## Локальный запуск

Нужен Docker (на Windows — Docker Desktop).

1. Создать `.env` со случайными паролями и секретами:
   ```bash
   ./infra/gen-env.sh
   ```
   Ключ GigaChat API (`GIGACHAT_CREDENTIALS`) вписывается вручную, когда он будет.
2. Поднять инфраструктуру:
   ```bash
   docker compose up -d
   ```
   При первом запуске embedder скачивает модель (~2,3 ГБ), это занимает несколько минут.
3. Один раз после первого запуска настроить Garage (на Windows — из Git Bash):
   ```bash
   ./infra/garage/init.sh
   ```
4. Проверить:
   ```bash
   ./infra/check.sh local
   ```
   Скрипт проверяет контейнеры, схему базы, очереди и права RabbitMQ, запись в Garage, эмбеддинги и соединение с GigaChat и по каждой проверке пишет OK или FAIL.

Свой сервис удобно запускать прямо из IDE, подключаясь к инфраструктуре через localhost. Когда у сервиса появится Dockerfile, всё целиком поднимается так:

```bash
docker compose --profile app up -d --build
```

## Как подключаться

| Что | Из IDE (локально) | Из контейнера | Учётные данные |
|---|---|---|---|
| PostgreSQL | `localhost:5432` | `postgres:5432` | `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` |
| RabbitMQ | `localhost:5672` | `rabbitmq:5672` | collector и ai-worker — свои пользователи из `.env` |
| Панель RabbitMQ | http://localhost:15672 | — | `RABBITMQ_DEFAULT_USER` / `RABBITMQ_DEFAULT_PASS` |
| Garage (S3) | `http://localhost:3900` | `http://garage:3900` | `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, регион `garage`; у backend свой ключ только на чтение `S3_BACKEND_*` |
| Эмбеддинги | `http://localhost:8080/v1/embeddings` | `http://embedder:80/v1/embeddings` | не нужны |

Какие переменные получает каждый сервис в контейнере, видно в `docker-compose.yml`: это и есть контракт.

**Garage** работает только с path-style адресами (`http://garage:3900/raw-pages/ключ`). В AWS SDK for Java это `forcePathStyle(true)`.

## RabbitMQ

- `news_indexing` — задачи индексации, тело `{"news_id": 12345}`. Отклонённые сообщения (`reject` / `nack` без `requeue`) сами уходят в `news_indexing.dlq`.
- Очереди создаёт `rabbitmq-init`. В коде объявляйте очередь пассивно (`passive=True`) или с теми же аргументами, иначе RabbitMQ ответит `PRECONDITION_FAILED`.
- Права: collector может только публиковать в `news_indexing`; ai-worker читает `news_indexing` и `news_indexing.dlq` и может публиковать (повторная постановка задач).

## Миграции

Схема базы меняется только миграциями. Новая миграция — файл `db/migrations/ГГГГММДДччммсс_описание.sql` с двумя секциями:

```sql
-- migrate:up
ALTER TABLE news ADD COLUMN lang text;

-- migrate:down
ALTER TABLE news DROP COLUMN lang;
```

Применяется автоматически при следующем `docker compose up`. Уже применённые миграции не редактировать — только добавлять новые.

## Эмбеддинги

Векторы считает сервис `embedder`: открытая модель [deepvk/USER-bge-m3](https://huggingface.co/deepvk/USER-bge-m3) на процессоре сервера, запущенная в [Text Embeddings Inference](https://github.com/huggingface/text-embeddings-inference). Ключ и интернет для работы не нужны, лимитов по токенам нет. Ai-worker считает векторы статей, backend — векторы поисковых запросов и задач пользователей.

- API как у OpenAI: `POST /v1/embeddings` с телом `{"model": "deepvk/USER-bge-m3", "input": ["текст 1", "текст 2"]}`, до 16 текстов за раз. Подходит любой OpenAI-совместимый клиент.
- Вектор на 1024 числа, уже нормализованный: близость считается косинусом (в pgvector — оператор `<=>`). Префиксы вроде `query:` / `passage:` модели не нужны.
- Тексты длиннее 1024 токенов обрезаются. Поэтому для статьи передавайте заголовок, выжимку и начало текста — именно в таком порядке.
- Скорость на сервере: ~0,1 с на короткий запрос, ~6 с на статью. Ускорения от больших пачек нет, процессор считает по очереди.
- Модель и её версия зафиксированы в `docker-compose.yml`. Если их поменять, все векторы в базе придётся пересчитать.

## GigaChat и сертификат Минцифры

GigaChat используется в ai-worker для выжимки и определения отрасли. API работает на сертификатах Минцифры, без корневого сертификата соединение падает с `CERTIFICATE_VERIFY_FAILED`. Файл лежит в `infra/certs/russian_trusted_root_ca.crt`. В контейнере ai-worker он подключён, а переменная `GIGACHAT_CA_BUNDLE_FILE` указывает на него, SDK `gigachat` подхватывает её сам. Отключать проверку SSL не нужно.

Бесплатный тариф для физлиц покрывает только генерацию текста, эмбеддинги GigaChat платные — поэтому они считаются локально. У физлица один поток: запросы к GigaChat идут строго по одному.

Локально задайте ту же переменную с путём к файлу в репозитории. Если обращаетесь к API без SDK, передайте путь в `verify=` у httpx или requests.

Ассистент и сводка в backend обращаются к модели через шлюз в формате OpenAI (LiteLLM с GigaChat): `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`. Ai-worker – тоже через шлюз, если `LLM_PROVIDER=openai`, иначе напрямую по `GIGACHAT_CREDENTIALS`.

Шлюз банит по IP за частые запросы. Поэтому ai-worker обращается к модели не чаще `LLM_RPM` раз в минуту (по умолчанию 6) и сам берет паузу после отказов: «слишком много запросов» (429) – 5 минут, отказ доступа (403) два раза подряд – 30 минут, 5 сбоев подряд – 5 минут. Во время паузы статьи сохраняются с вектором, без выжимки, а догонялка размечает их позже. `LLM_DAILY_LIMIT` ограничивает запросы в сутки, `SUMMARY_CHECK=false` выключает сверку выжимок – запросов почти вдвое меньше. Как идут дела, видно в логе ai-worker раз в минуту: строка «Итого», в ней число запросов за сутки и пауза, если она есть.

## Telegram-бот

Сервис `bot` (папка `bot/`, #31). Бот создается в @BotFather, токен – в `.env` (`TELEGRAM_BOT_TOKEN`), адрес бота
без @ – в `TELEGRAM_BOT_USERNAME`: по нему кабинет показывает кнопку «Подключить Telegram». Бот ходит в REST API
backend и в Telegram (api.telegram.org); если сервер не достает до Telegram, нужен прокси в `TELEGRAM_PROXY`.
Без токена контейнер не падает, а пишет в лог, что бот не запущен. Подробно – `bot/README.md`.

## Домашний сервер

Кабинет из интернета по HTTPS с домашнего компьютера (Windows и Docker Desktop): `docker-compose.home.yml` поверх `docker-compose.prod.yml`, `infra/caddy/Caddyfile.home` с сертификатом Let's Encrypt на домен или на IP-адрес. Пошагово, вместе с роутером и брандмауэром Windows, – в [HOME_SERVER.md](HOME_SERVER.md).

## Сервер

Виртуалка `192.168.102.24`, пользователь `kaban`. В `~/msmm` лежит клон репозитория, там же `.env` с боевыми секретами и бэкапы (в git не попадают). Сервер забирает код с GitHub по deploy key только на чтение.

Какие compose-файлы использовать, на сервере задано в `.env` строкой `COMPOSE_FILE`, поэтому все команды пишутся просто `docker compose ...`, без `-f`:

```
COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml:docker-compose.lan.yml
```

`docker-compose.lan.yml` открывает в локальную сеть PostgreSQL, панель RabbitMQ и Swagger эмбеддингов — чтобы смотреть их со своего компьютера:

| Адрес | Что там |
|---|---|
| http://192.168.102.24:15672 | панель RabbitMQ: очереди, пользователи, сообщения. Логин `RABBITMQ_DEFAULT_USER`, пароль `RABBITMQ_DEFAULT_PASS` |
| http://192.168.102.24:8080/docs | Swagger embedder: можно отправить текст и получить вектор |
| `192.168.102.24:5432` | PostgreSQL для DBeaver или pgAdmin: база и пользователь из `POSTGRES_DB` / `POSTGRES_USER` |

Их видит любой компьютер в локальной сети. Чтобы закрыть, уберите `:docker-compose.lan.yml` из `COMPOSE_FILE` и выполните `docker compose up -d`. Порт сообщений RabbitMQ (5672) и S3 (3900) в сеть не открываются никогда.

Обновить сервер до свежего кода:

```bash
ssh kaban@192.168.102.24
cd ~/msmm
git pull
docker compose up -d
# свежий бэкап уже с новой схемой: после миграций вчерашний бэкап вернул бы старую
docker compose restart pg-backup
./infra/check.sh
```

Чтобы поднять вместе с сервисами команды и proxy, к `up` добавляется `--profile app --build`.

- После обновления или перезагрузки сервера запускайте `./infra/check.sh`. На сервере он дополнительно проверяет свежесть бэкапа и то, что в сеть открыто только разрешённое.
- Сервер доступен только в локальной сети, поэтому proxy работает по HTTP на порту 80. Когда появится домен, HTTPS включается в `infra/caddy/Caddyfile`.
- Бэкап базы делается раз в сутки в `~/msmm/backups`, хранятся последние 7 дней. Логи контейнеров ограничены: до 3 файлов по 10 МБ на контейнер.

## Бэкап и восстановление

Раз в месяц и после изменений схемы проверяйте, что бэкап действительно восстанавливается:

```bash
./infra/restore-check.sh
```

Скрипт разворачивает последний дамп во временную базу, сравнивает её схему с рабочей и показывает, сколько строк восстановилось, а потом удаляет временную базу. Рабочую базу он не меняет. Это же делается в CI на каждый PR.

Восстановить рабочую базу из бэкапа (все данные после даты бэкапа пропадут):

```bash
P="docker compose"
$P stop backend ai-worker collector pg-backup
$P exec -T postgres sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
gunzip -c backups/msmm_ГГГГ-ММ-ДД.sql.gz | $P exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -q' >/dev/null
$P --profile app up -d
./infra/check.sh
```

## CI

`.github/workflows/infra.yml` запускается на каждый PR, который меняет compose-файлы, миграции или `infra/`. Он поднимает инфраструктуру на чистой машине, прогоняет `check.sh`, откатывает и заново применяет все миграции, делает бэкап сервисом `pg-backup` и восстанавливает его. Проверка соединения с GigaChat в CI пропускается: с серверов GitHub API Сбера может быть недоступен.

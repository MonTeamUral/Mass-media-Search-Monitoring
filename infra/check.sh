#!/usr/bin/env bash
# Проверка инфраструктуры. Запуск из корня репозитория:
#   ./infra/check.sh         на сервере (docker-compose.yml + docker-compose.prod.yml)
#                            и на домашнем сервере (COMPOSE_FILE с docker-compose.home.yml, infra/HOME_SERVER.md)
#   ./infra/check.sh local   локально (docker-compose.yml + override)
# Код выхода 0 — все проверки прошли.
set -uo pipefail
# Git Bash на Windows превращает пути вида /garage в пути Windows, и команды внутри контейнеров не находятся
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/.."
set -a
. ./.env
set +a

mode=${1:-server}
if [ "$mode" = "local" ] || [ -n "${COMPOSE_FILE:-}" ]; then
    # на сервере набор файлов задаёт COMPOSE_FILE в .env
    dc=(docker compose)
else
    dc=(docker compose -f docker-compose.yml -f docker-compose.prod.yml)
fi

# адреса, на которых что-то слушает TCP: 0.0.0.0:80, [::]:443, 127.0.0.1:5432. ss – на Linux,
# netstat – на Windows (Docker Desktop, домашний сервер, запуск из Git Bash)
listening() {
    if command -v ss >/dev/null 2>&1; then
        ss -ltnH | awk '{print $4}'
    else
        netstat -an | awk '$1 == "TCP" && /LISTEN/ {print $2}'
    fi
}
export -f listening

fails=0
ok() { printf '  OK    %s\n' "$1"; }
fail() { printf '  FAIL  %s\n' "$1"; fails=$((fails + 1)); }
check() {
    local name=$1
    shift
    if "$@" >/dev/null 2>&1; then ok "$name"; else fail "$name"; fi
}

q() { "${dc[@]}" exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "$1" 2>/dev/null; }
health() { docker inspect -f '{{.State.Health.Status}}' "$("${dc[@]}" ps -q "$1")" 2>/dev/null; }
exited_ok() { [ "$("${dc[@]}" ps -a --format '{{.State}} {{.ExitCode}}' "$1" 2>/dev/null)" = "exited 0" ]; }
rmq() { "${dc[@]}" exec -T rabbitmq rabbitmqctl -q "$@" 2>/dev/null; }
garage() { "${dc[@]}" exec -T garage /garage "$@" 2>/dev/null; }
# curl из контейнера во внутренней сети compose (имя сети зависит от имени проекта)
net_curl() {
    local net
    net=$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$("${dc[@]}" ps -q garage)" | awk '{print $1}')
    docker run --rm --network "$net" curlimages/curl:8.21.0 -fsS "$@"
}
s3() { net_curl --aws-sigv4 aws:amz:garage:s3 --user "$S3_ACCESS_KEY_ID:$S3_SECRET_ACCESS_KEY" "$@"; }
# размер вектора, который embedder возвращает для короткого текста
embedding_dim() {
    net_curl -H 'Content-Type: application/json' -d '{"model":"deepvk/USER-bge-m3","input":["проверка эмбеддинга"]}' \
        http://embedder:80/v1/embeddings | grep -o '"embedding":\[[^]]*\]' | tr ',' '\n' | wc -l | tr -d ' '
}
s3_roundtrip() {
    local url="http://garage:3900/$S3_BUCKET/check/probe-$(date +%s).txt"
    s3 -X PUT --data-binary probe "$url" &&
        [ "$(s3 "$url")" = probe ] &&
        s3 -X DELETE "$url"
}

echo "Контейнеры"
for s in postgres rabbitmq garage embedder; do
    check "$s работает (healthy)" test "$(health "$s")" = healthy
done
check "migrations завершились без ошибок" exited_ok migrations
check "rabbitmq-init завершился без ошибок" exited_ok rabbitmq-init
if [ "$mode" != "local" ]; then
    check "pg-backup работает" test "$("${dc[@]}" ps --format '{{.State}}' pg-backup)" = running
fi

echo "База"
# Основные таблицы на месте. Общее число таблиц не проверяется: каждая новая миграция его меняет (#48 добавила
# regions, topics, news_topics, user_hidden_sources), а что все миграции применились, проверяет пункт ниже
check "основные таблицы схемы" test "$(q "select count(*) from pg_tables where schemaname = 'public' and tablename in ('industries', 'sources', 'news', 'users', 'user_config', 'api_tokens')")" = 6
check "справочник отраслей заполнен" test "$(q "select count(*) >= 14 from industries")" = t
check "news.embedding — vector(1024)" test "$(q "select format_type(atttypid, atttypmod) from pg_attribute where attrelid = 'news'::regclass and attname = 'embedding'")" = "vector(1024)"
check "HNSW-индекс по embedding" grep -q hnsw <<<"$(q "select indexdef from pg_indexes where indexname = 'news_embedding_idx'")"
check "нет непримененных миграций" "${dc[@]}" run --rm --no-deps migrations status --exit-code

echo "RabbitMQ"
queues=$(rmq list_queues name arguments)
check "очередь news_indexing с DLQ" grep -q "news_indexing.dlq" <<<"$(grep -E '^news_indexing\s' <<<"$queues")"
check "очередь news_indexing.dlq" grep -qE '^news_indexing\.dlq\s' <<<"$queues"
check "collector не может читать очереди" grep -qE '^/\s+\^news_indexing\$\s+\^amq\.default\$\s+\^\$$' <<<"$(rmq list_user_permissions "$RABBITMQ_COLLECTOR_USER")"
check "пользователь ai-worker есть" grep -qE "^$RABBITMQ_WORKER_USER\s" <<<"$(rmq list_users)"

echo "Garage"
check "узел в раскладке" grep -q "dc1" <<<"$(garage status)"
check "у collector права RW на $S3_BUCKET" grep -qE "RW\s+$S3_ACCESS_KEY_ID" <<<"$(garage bucket info "$S3_BUCKET")"
check "запись, чтение и удаление файла по ключу collector" s3_roundtrip
if [ -n "${S3_BACKEND_ACCESS_KEY_ID:-}" ]; then
    check "у backend права только на чтение $S3_BUCKET" \
        grep -qE "^R\s+$S3_BACKEND_ACCESS_KEY_ID" <<<"$(garage bucket info "$S3_BUCKET")"
fi

echo "Эмбеддинги"
check "embedder возвращает вектор размером 1024" test "$(embedding_dim)" = 1024

echo "GigaChat"
if [ "${CHECK_SKIP_GIGACHAT:-}" = 1 ]; then
    # в CI на серверах GitHub API Сбера может быть недоступен
    echo "  SKIP  TLS с сертификатом Минцифры (CHECK_SKIP_GIGACHAT=1)"
else
    code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 --retry 1 --retry-all-errors \
        --cacert infra/certs/russian_trusted_root_ca.crt https://gigachat.devices.sberbank.ru/api/v1/models 2>&1)
    # без ключа API отвечает 401 — значит, TLS-соединение установилось
    check "TLS с сертификатом Минцифры (ответ: ${code:0:120})" grep -qE '^[1-5][0-9]{2}$' <<<"$code"
fi

if [ "$mode" != "local" ]; then
    echo "Сервер"
    latest=$(find backups -name 'msmm_*.sql.gz' -mtime -2 2>/dev/null | sort | tail -1)
    check "свежий бэкап базы (не старше 2 суток)" test -n "$latest"
    # pg_dump пишет эту строку последней: если её нет, дамп пустой или оборван
    check "бэкап полный: ${latest:-нет файла}" bash -c "gunzip -c '$latest' | tail -n 5 | grep -q 'PostgreSQL database dump complete'"
    # открытым в сеть считается любой порт, слушающий не только 127.0.0.1 / ::1
    closed='5432|5672|15672|3900|8080'
    if [[ "${COMPOSE_FILE:-}" == *docker-compose.lan.yml* ]]; then
        closed='5672|3900'
        echo "  INFO  открыты в локальную сеть (docker-compose.lan.yml): 5432, 15672, 8080"
    fi
    check "закрыты для сети: ${closed//|/, }" bash -c \
        "! listening | grep -vE '^(127\.0\.0\.1|\[::1\]):' | grep -qE ':($closed)\$'"
    # домашний сервер (docker-compose.home.yml): HTTPS с сертификатом Let's Encrypt для SITE_ADDRESS
    if [[ "${COMPOSE_FILE:-}" == *docker-compose.home.yml* ]]; then
        check "сертификат HTTPS для ${SITE_ADDRESS:-?} получен (если нет – docker compose logs proxy)" bash -c \
            "${dc[*]} exec -T proxy sh -c 'ls /data/caddy/certificates/*/' 2>/dev/null | grep -qxF '${SITE_ADDRESS:-}'"
    fi
fi

echo
if [ "$fails" -eq 0 ]; then
    echo "Все проверки прошли"
else
    echo "Не прошло проверок: $fails"
fi
exit $((fails > 0))

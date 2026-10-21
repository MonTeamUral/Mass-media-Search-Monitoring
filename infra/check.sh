#!/usr/bin/env bash
# Проверка инфраструктуры. Запуск из корня репозитория:
#   ./infra/check.sh         на сервере (docker-compose.yml + docker-compose.prod.yml)
#   ./infra/check.sh local   локально (docker-compose.yml + override)
# Код выхода 0 — все проверки прошли.
set -uo pipefail

cd "$(dirname "$0")/.."
set -a
. ./.env
set +a

mode=${1:-server}
if [ "$mode" = "local" ]; then
    dc=(docker compose)
else
    dc=(docker compose -f docker-compose.yml -f docker-compose.prod.yml)
fi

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
s3() {
    docker run --rm --network msmm_default curlimages/curl:8.21.0 -fsS \
        --aws-sigv4 aws:amz:garage:s3 --user "$S3_ACCESS_KEY_ID:$S3_SECRET_ACCESS_KEY" "$@"
}

echo "Контейнеры"
for s in postgres rabbitmq garage; do
    check "$s работает (healthy)" test "$(health "$s")" = healthy
done
check "migrations завершились без ошибок" exited_ok migrations
check "rabbitmq-init завершился без ошибок" exited_ok rabbitmq-init
if [ "$mode" != "local" ]; then
    check "pg-backup работает" test "$("${dc[@]}" ps --format '{{.State}}' pg-backup)" = running
fi

echo "База"
check "6 таблиц схемы" test "$(q "select count(*) from pg_tables where schemaname = 'public' and tablename <> 'schema_migrations'")" = 6
check "справочник отраслей заполнен" test "$(q "select count(*) >= 14 from industries")" = t
check "news.embedding — halfvec(2560)" test "$(q "select format_type(atttypid, atttypmod) from pg_attribute where attrelid = 'news'::regclass and attname = 'embedding'")" = "halfvec(2560)"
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
probe="check/probe-$(date +%s).txt"
check "запись, чтение и удаление файла по ключу collector" bash -c "
    $(declare -f s3)
    S3_ACCESS_KEY_ID=$S3_ACCESS_KEY_ID S3_SECRET_ACCESS_KEY=$S3_SECRET_ACCESS_KEY
    s3 -X PUT --data-binary probe http://garage:3900/$S3_BUCKET/$probe &&
    [ \"\$(s3 http://garage:3900/$S3_BUCKET/$probe)\" = probe ] &&
    s3 -X DELETE http://garage:3900/$S3_BUCKET/$probe"

echo "GigaChat"
gigachat() {
    curl -sS -o /dev/null -w '%{http_code}' --max-time 10 --retry 1 --retry-all-errors \
        --cacert infra/certs/russian_trusted_root_ca.crt https://gigachat.devices.sberbank.ru/api/v1/models 2>&1
}
code=$(gigachat)
# без ключа API отвечает 401 — значит, TLS-соединение установилось
check "TLS с сертификатом Минцифры (ответ: ${code:0:120})" grep -qE '^[1-5][0-9]{2}$' <<<"$code"

if [ "$mode" != "local" ]; then
    echo "Сервер"
    check "свежий бэкап базы (не старше 2 суток)" bash -c "find backups -name 'msmm_*.sql.gz' -mtime -2 | grep -q ."
    check "база, очередь и S3 не открыты наружу" bash -c "! ss -ltnH | grep -qE ':(5432|5672|15672|3900)\s'"
fi

echo
if [ "$fails" -eq 0 ]; then
    echo "Все проверки прошли"
else
    echo "Не прошло проверок: $fails"
fi
exit $((fails > 0))

#!/bin/sh
# Создаёт очереди и пользователей RabbitMQ через HTTP API management.
# Запускается сервисом rabbitmq-init при каждом старте, повторный запуск безопасен.
set -eu

API="http://rabbitmq:15672/api"
AUTH="$RABBITMQ_DEFAULT_USER:$RABBITMQ_DEFAULT_PASS"

put() {
    curl -fsS -u "$AUTH" -H "content-type: application/json" -X PUT "$API/$1" -d "$2" -o /dev/null
    echo "ok: $1"
}

i=0
until curl -fsS -u "$AUTH" "$API/overview" -o /dev/null; do
    i=$((i + 1))
    [ "$i" -ge 30 ] && { echo "RabbitMQ API не отвечает" >&2; exit 1; }
    sleep 2
done

# Очередь задач индексации. Отклонённые сообщения уходят в news_indexing.dlq.
put "queues/%2F/news_indexing.dlq" '{"durable":true}'
put "queues/%2F/news_indexing" '{"durable":true,"arguments":{"x-dead-letter-exchange":"","x-dead-letter-routing-key":"news_indexing.dlq"}}'

# user <имя> <пароль> <configure> <write> <read> — права задаются регулярными выражениями по именам.
# Публикация идёт через exchange по умолчанию, для прав он называется amq.default.
user() {
    put "users/$1" "{\"password\":\"$2\",\"tags\":\"\"}"
    put "permissions/%2F/$1" "{\"configure\":\"$3\",\"write\":\"$4\",\"read\":\"$5\"}"
}

user "$RABBITMQ_COLLECTOR_USER" "$RABBITMQ_COLLECTOR_PASS" '^news_indexing$' '^amq.default$' '^$'
user "$RABBITMQ_WORKER_USER" "$RABBITMQ_WORKER_PASS" '^news_indexing(.dlq)?$' '^amq.default$' '^news_indexing(.dlq)?$'

echo "RabbitMQ готов"

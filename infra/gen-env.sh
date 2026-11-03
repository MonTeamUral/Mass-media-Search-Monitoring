#!/usr/bin/env bash
# Создаёт .env из .env.example и заполняет пустые пароли и секреты случайными значениями.
# Запуск из любого места: ./infra/gen-env.sh
# Существующий .env не трогает. GIGACHAT_CREDENTIALS остаётся пустым — ключ вписывается вручную.
set -euo pipefail

cd "$(dirname "$0")/.."

if [ -f .env ]; then
    echo ".env уже есть, не трогаю"
    exit 0
fi

# случайная hex-строка из n байт; без openssl, чтобы работало и в Git Bash
hex() { head -c "$1" /dev/urandom | od -An -tx1 | tr -d ' \n'; }

sed -e "s/^POSTGRES_PASSWORD=$/POSTGRES_PASSWORD=$(hex 24)/" \
    -e "s/^RABBITMQ_DEFAULT_PASS=$/RABBITMQ_DEFAULT_PASS=$(hex 24)/" \
    -e "s/^RABBITMQ_COLLECTOR_PASS=$/RABBITMQ_COLLECTOR_PASS=$(hex 24)/" \
    -e "s/^RABBITMQ_WORKER_PASS=$/RABBITMQ_WORKER_PASS=$(hex 24)/" \
    -e "s/^GARAGE_RPC_SECRET=$/GARAGE_RPC_SECRET=$(hex 32)/" \
    -e "s/^S3_ACCESS_KEY_ID=$/S3_ACCESS_KEY_ID=GK$(hex 12)/" \
    -e "s/^S3_SECRET_ACCESS_KEY=$/S3_SECRET_ACCESS_KEY=$(hex 32)/" \
    -e "s/^S3_BACKEND_ACCESS_KEY_ID=$/S3_BACKEND_ACCESS_KEY_ID=GK$(hex 12)/" \
    -e "s/^S3_BACKEND_SECRET_ACCESS_KEY=$/S3_BACKEND_SECRET_ACCESS_KEY=$(hex 32)/" \
    -e "s/^JWT_SECRET=$/JWT_SECRET=$(hex 32)/" \
    .env.example >.env
chmod 600 .env

echo ".env создан. Когда будет ключ GigaChat API, впишите его в GIGACHAT_CREDENTIALS."

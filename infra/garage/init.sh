#!/usr/bin/env bash
# Разовая настройка Garage после первого запуска: раскладка узла, бакет и ключ для collector.
# Запуск из корня репозитория: ./infra/garage/init.sh
# Повторный запуск безопасен: уже сделанные шаги пропускаются.
set -euo pipefail
# Git Bash на Windows превращает пути вида /garage в пути Windows, и команды внутри контейнеров не находятся
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/../.."
set -a
. ./.env
set +a

g() { docker compose exec -T garage /garage "$@"; }

node_id=$(g node id -q | cut -d@ -f1)

if g layout show | grep -q "${node_id:0:16}"; then
    echo "раскладка узла уже применена"
else
    g layout assign -z dc1 -c 50G "$node_id"
    g layout apply --version 1
fi

if g bucket info "$S3_BUCKET" >/dev/null 2>&1; then
    echo "бакет $S3_BUCKET уже есть"
else
    g bucket create "$S3_BUCKET"
fi

if g key info "$S3_ACCESS_KEY_ID" >/dev/null 2>&1; then
    echo "ключ collector уже есть"
else
    g key import --yes -n collector "$S3_ACCESS_KEY_ID" "$S3_SECRET_ACCESS_KEY"
fi

g bucket allow --read --write "$S3_BUCKET" --key "$S3_ACCESS_KEY_ID"

# backend только читает сохраненные страницы. В старых .env этого ключа нет: шаг пропускается
if [ -z "${S3_BACKEND_ACCESS_KEY_ID:-}" ]; then
    echo "S3_BACKEND_ACCESS_KEY_ID не задан, ключ backend не создается"
elif g key info "$S3_BACKEND_ACCESS_KEY_ID" >/dev/null 2>&1; then
    echo "ключ backend уже есть"
else
    g key import --yes -n backend "$S3_BACKEND_ACCESS_KEY_ID" "$S3_BACKEND_SECRET_ACCESS_KEY"
fi
if [ -n "${S3_BACKEND_ACCESS_KEY_ID:-}" ]; then
    g bucket allow --read "$S3_BUCKET" --key "$S3_BACKEND_ACCESS_KEY_ID"
fi
echo "Garage готов"

#!/usr/bin/env bash
# Разовая настройка Garage после первого запуска: раскладка узла, бакет и ключ для collector.
# Запуск из корня репозитория: ./infra/garage/init.sh
# Повторный запуск безопасен: уже сделанные шаги пропускаются.
set -euo pipefail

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
echo "Garage готов"

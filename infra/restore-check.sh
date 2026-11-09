#!/usr/bin/env bash
# Проверка, что бэкап действительно восстанавливается: разворачивает дамп во временную базу,
# сравнивает её схему с рабочей и показывает, сколько строк восстановилось. Потом временную базу удаляет.
#   ./infra/restore-check.sh                  последний дамп из backups/
#   ./infra/restore-check.sh путь/к/дампу.sql.gz
# Рабочую базу не меняет. Код выхода 0 — бэкап восстанавливается и схема совпадает.
set -euo pipefail
# Git Bash на Windows превращает пути вида /garage в пути Windows, и команды внутри контейнеров не находятся
export MSYS_NO_PATHCONV=1

cd "$(dirname "$0")/.."
set -a
. ./.env
set +a

dump=${1:-$(ls -t backups/msmm_*.sql.gz 2>/dev/null | head -1 || true)}
if [ -z "$dump" ] || [ ! -f "$dump" ]; then
    echo "Нет файла бэкапа: ${dump:-backups/ пуст}" >&2
    exit 1
fi

if ! gunzip -c "$dump" | tail -n 5 | grep -q 'PostgreSQL database dump complete'; then
    echo "  FAIL  $dump пустой или оборван: в конце нет отметки о завершении pg_dump" >&2
    exit 1
fi

tmp=restore_check
pg() { docker compose -f docker-compose.yml exec -T postgres "$@"; }
sql() { pg psql -U "$POSTGRES_USER" -v ON_ERROR_STOP=1 -X "$@"; }
# схема без комментариев и без строк \restrict/\unrestrict, в которых pg_dump пишет случайный ключ
schema() { pg pg_dump -U "$POSTGRES_USER" --schema-only --no-owner -d "$1" | grep -vE '^(--|\\(un)?restrict )' | grep -v '^$'; }

sql -d postgres -q -c "SET client_min_messages TO warning" -c "DROP DATABASE IF EXISTS $tmp" -c "CREATE DATABASE $tmp"
trap 'sql -d postgres -qc "DROP DATABASE IF EXISTS $tmp" >/dev/null 2>&1 || true' EXIT

echo "Восстанавливаю $dump во временную базу $tmp"
gunzip -c "$dump" | sql -d "$tmp" -q >/dev/null

version() { sql -d "$1" -Atc "select coalesce(max(version), '') from schema_migrations"; }
backup_version=$(version "$tmp")
live_version=$(version "$POSTGRES_DB")
if [ "$backup_version" != "$live_version" ]; then
    echo "  FAIL  бэкап сделан до миграции: в нём версия схемы $backup_version, в рабочей базе $live_version."
    echo "        Сам дамп восстанавливается, но вернёт старую схему. Сделайте свежий бэкап:"
    echo "        docker compose -f docker-compose.yml -f docker-compose.prod.yml restart pg-backup"
    exit 1
fi

if diff <(schema "$POSTGRES_DB") <(schema "$tmp") >/dev/null; then
    echo "  OK    схема восстановленной базы совпадает с рабочей"
else
    echo "  FAIL  схема восстановленной базы отличается от рабочей:"
    diff <(schema "$POSTGRES_DB") <(schema "$tmp") | head -20
    exit 1
fi

echo "Строк в таблицах (в бэкапе / сейчас в рабочей базе):"
count_all() {
    sql -d "$1" -Atc "select string_agg(format('%s=%s', relname, n), ' ' order by relname) from (
        select c.relname, (xpath('/row/n/text()', query_to_xml(format('select count(*) as n from public.%I', c.relname), false, true, '')))[1]::text::bigint as n
        from pg_class c join pg_namespace s on s.oid = c.relnamespace
        where s.nspname = 'public' and c.relkind = 'r') t"
}
restored=$(count_all "$tmp")
live=$(count_all "$POSTGRES_DB")
for pair in $restored; do
    name=${pair%%=*}
    printf '  %-18s %8s / %s\n' "$name" "${pair#*=}" "$(tr ' ' '\n' <<<"$live" | grep "^$name=" | cut -d= -f2)"
done

echo "Бэкап восстанавливается"

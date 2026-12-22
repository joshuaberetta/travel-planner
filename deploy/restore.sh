#!/bin/sh
# Restore a backup into the running stack's database. DESTRUCTIVE: replaces
# all data. Usage: deploy/restore.sh /var/backups/travel/travel-<stamp>.sql.gz
set -eu
cd "$(dirname "$0")/.."
. deploy/env.sh
load_env POSTGRES_USER POSTGRES_DB
FILE="$1"
DB="${POSTGRES_DB:-travel}"; USER="${POSTGRES_USER:-travel}"
printf "Replace ALL data in database %s with %s? Type yes: " "$DB" "$FILE"
read -r answer; [ "$answer" = "yes" ] || { echo "Cancelled."; exit 1; }
docker compose stop web
docker compose exec -T db psql -U "$USER" -d postgres -c "DROP DATABASE IF EXISTS \"$DB\" WITH (FORCE);" -c "CREATE DATABASE \"$DB\" OWNER \"$USER\";"
gunzip -c "$FILE" | docker compose exec -T db psql -q -U "$USER" -d "$DB"
docker compose start web
echo "Restored $FILE"

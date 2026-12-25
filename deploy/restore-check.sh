#!/bin/sh
# Prove a backup can be restored, without touching the live database: load the
# newest dump into a throwaway Postgres container, count what came back, then
# remove the container. Run it by hand now and then, or monthly from cron:
#   30 4 1 * * root cd /opt/travel && deploy/restore-check.sh >> /var/log/travel-backup.log 2>&1
# Usage: deploy/restore-check.sh [dump.sql.gz]   (default: the newest in BACKUP_DIR)
set -eu

cd "$(dirname "$0")/.."
. deploy/env.sh
load_env BACKUP_DIR BACKUP_PING_URL
BACKUP_DIR="${BACKUP_DIR:-/var/backups/travel}"
FILE="${1:-$(ls -1t "$BACKUP_DIR"/travel-*.sql.gz 2>/dev/null | head -n 1)}"
[ -n "$FILE" ] && [ -r "$FILE" ] || { echo "No backup to check in $BACKUP_DIR" >&2; exit 1; }

NAME="travel-restore-check-$$"
cleanup() { docker rm -f "$NAME" > /dev/null 2>&1 || true; }
trap cleanup EXIT INT TERM

# Its own container, on no shared network and with no volume: gone when removed.
docker run -d --name "$NAME" --network none -e POSTGRES_PASSWORD=check -e POSTGRES_DB=check \
  postgres:16-alpine > /dev/null
i=0
until docker exec "$NAME" pg_isready -q -U postgres -d check; do
  i=$((i + 1)); [ "$i" -lt 60 ] || { echo "The check database didn't start" >&2; exit 1; }
  sleep 1
done
sleep 2  # the image restarts Postgres once after its first start

gunzip -c "$FILE" | docker exec -i "$NAME" psql -q -v ON_ERROR_STOP=1 -U postgres -d check > /dev/null
count() { docker exec "$NAME" psql -At -U postgres -d check -c "SELECT count(*) FROM $1"; }
USERS="$(count auth_user)"
STAYS="$(count travel_stay)"
MIGRATIONS="$(count django_migrations)"
[ "$USERS" -gt 0 ] && [ "$MIGRATIONS" -gt 0 ] || { echo "Restored $FILE but it looks empty" >&2; exit 1; }
echo "$(date -u) restore check passed: $(basename "$FILE"): $USERS accounts, $STAYS stays, $MIGRATIONS migrations"
if [ -n "${BACKUP_PING_URL:-}" ]; then
  curl -fsS -m 10 --retry 3 "$BACKUP_PING_URL/restore-check" > /dev/null 2>&1 || true
fi

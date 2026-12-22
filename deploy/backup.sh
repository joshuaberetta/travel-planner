#!/bin/sh
# Nightly Postgres backup: dump, compress, copy off the server.
#
# Run from the project folder on the droplet, e.g. in root's crontab:
#   15 3 * * * cd /opt/travel && deploy/backup.sh >> /var/log/travel-backup.log 2>&1
#
# Needs in .env (see .env.example):
#   BACKUP_S3_BUCKET     e.g. my-travel-backups
#   BACKUP_S3_ENDPOINT   e.g. https://fra1.digitaloceanspaces.com
#   BACKUP_S3_KEY / BACKUP_S3_SECRET  access key for that bucket only
# Without them, backups are kept locally only (BACKUP_DIR).
# Set a lifecycle rule on the bucket to delete objects after 30 days.
set -eu

cd "$(dirname "$0")/.."
. deploy/env.sh
load_env POSTGRES_USER POSTGRES_DB BACKUP_DIR BACKUP_KEEP_LOCAL_DAYS \
  BACKUP_S3_BUCKET BACKUP_S3_ENDPOINT BACKUP_S3_KEY BACKUP_S3_SECRET BACKUP_S3_REGION

BACKUP_DIR="${BACKUP_DIR:-/var/backups/travel}"
KEEP_LOCAL_DAYS="${BACKUP_KEEP_LOCAL_DAYS:-7}"
STAMP="$(date -u +%Y-%m-%dT%H%MZ)"
FILE="$BACKUP_DIR/travel-$STAMP.sql.gz"

mkdir -p "$BACKUP_DIR"
docker compose exec -T db pg_dump -U "${POSTGRES_USER:-travel}" --no-owner "${POSTGRES_DB:-travel}" \
  | gzip -9 > "$FILE.partial"
# An empty or tiny dump means something went wrong: keep the partial file to inspect.
[ "$(wc -c < "$FILE.partial")" -gt 1000 ] || { echo "Backup too small: $FILE.partial" >&2; exit 1; }
mv "$FILE.partial" "$FILE"
echo "$(date -u) wrote $FILE ($(du -h "$FILE" | cut -f1))"

# Uploaded receipts (the "media" volume), if there are any yet.
MEDIA="$BACKUP_DIR/travel-media-$STAMP.tar.gz"
if docker compose exec -T web tar -czf - -C /app media > "$MEDIA.partial" 2>/dev/null; then
  mv "$MEDIA.partial" "$MEDIA"
  echo "$(date -u) wrote $MEDIA ($(du -h "$MEDIA" | cut -f1))"
else
  rm -f "$MEDIA.partial"; MEDIA=""
  echo "$(date -u) no uploaded files backed up" >&2
fi

for COPY in "$FILE" $MEDIA; do
if [ -n "${BACKUP_S3_BUCKET:-}" ]; then
  docker run --rm \
    -e AWS_ACCESS_KEY_ID="$BACKUP_S3_KEY" \
    -e AWS_SECRET_ACCESS_KEY="$BACKUP_S3_SECRET" \
    -e AWS_DEFAULT_REGION="${BACKUP_S3_REGION:-us-east-1}" \
    -v "$BACKUP_DIR:/backups:ro" \
    amazon/aws-cli s3 cp "/backups/$(basename "$COPY")" "s3://$BACKUP_S3_BUCKET/" \
    --endpoint-url "$BACKUP_S3_ENDPOINT" --only-show-errors
  echo "$(date -u) uploaded $(basename "$COPY") to s3://$BACKUP_S3_BUCKET/"
fi
done

find "$BACKUP_DIR" \( -name 'travel-*.sql.gz' -o -name 'travel-media-*.tar.gz' \) -mtime +"$KEEP_LOCAL_DAYS" -delete

#!/bin/sh
# Keep Vagemo's logs for 14 days at most, as the privacy page says.
#
# Run once a day as root from the project folder (setup-shared-droplet.sh
# adds it to /etc/cron.d/travel):
#   10 4 * * * root cd /opt/travel && deploy/trim-logs.sh >> /var/log/travel-jobs.log 2>&1
#
# Two kinds, and nothing else on the server:
#   /var/log/travel-*.log   scheduled jobs, backups, deploys
#   what this project's containers print: the app with its access log, the
#   gate and the database. Docker keeps that until a container is replaced,
#   which a deploy does for the app alone.
# Each is put aside every day and the 13 newest days are kept, so a line is
# gone 14 days after it was written.
set -eu
umask 077
cd "$(dirname "$0")/.."

LOG_DIR="${LOG_DIR:-/var/log}"
STATE="${STATE:-/var/lib/travel-logs.state}"
CONF=$(mktemp)
trap 'rm -f "$CONF"' EXIT

ids=$(docker compose ps -aq)
files=""
for id in $ids; do
  file=$(docker inspect -f '{{.LogPath}}' "$id")
  if [ -n "$file" ]; then
    files="$files \"$file\""
  else
    echo "$(date -u) the log of container $id is not a file: nothing trims it" >&2
    missed=1
  fi
done

# ifempty: a quiet log's old days must go too.
cat > "$CONF" <<EOF
$LOG_DIR/travel-*.log$files {
  su root root
  daily
  rotate 13
  maxage 13
  compress
  missingok
  ifempty
  copytruncate
}
EOF
logrotate -s "$STATE" "$CONF"
[ -z "${missed:-}" ]

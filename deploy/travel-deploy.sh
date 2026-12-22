#!/usr/bin/env bash
# Deploy one commit of main. setup-shared-droplet.sh installs this as
# /usr/local/sbin/travel-deploy; GitHub Actions runs it over SSH as the
# travel-deploy user, whose key can do nothing else. By hand:
#
#   sudo travel-deploy "$(git ls-remote https://github.com/joshuaberetta/travel-planner.git main | cut -f1)"
#
# The repo's Actions logs are public, so details go to $LOG, not to the output.
set -euo pipefail

APP_DIR=/opt/travel
LOG=/var/log/travel-deploy.log
sha="${1:-}"

say() { echo "$*"; echo "$(date -u +%FT%TZ) $*" >> "$LOG"; }
die() { say "FAILED: $*. See $LOG on the droplet."; exit 1; }

[[ $sha =~ ^[0-9a-f]{40}$ ]] || { echo "usage: travel-deploy <full commit id>" >&2; exit 2; }
touch "$LOG"; chmod 600 "$LOG"
exec 9> /run/travel-deploy.lock
flock -w 900 9 || die "another deploy is still running"
cd "$APP_DIR"

git fetch -q origin main >> "$LOG" 2>&1 || die "couldn't fetch from GitHub"
git merge-base --is-ancestor "$sha" origin/main 2>> "$LOG" || die "$sha isn't on main"
# An older commit than the one running changes nothing.
git merge -q --ff-only "$sha" >> "$LOG" 2>&1 || die "couldn't fast-forward to $sha"
say "Deploying $(git rev-parse --short HEAD)"

deploy/backup.sh >> "$LOG" 2>&1 || die "backup before deploying"
APP_RELEASE=$(git rev-parse --short HEAD) docker compose up -d --build >> "$LOG" 2>&1 \
	|| die "build or start"

domain=$(sed -n 's/^DOMAIN=//p' .env)
address=$(docker compose port web 8000)
for _ in $(seq 60); do
	if curl -fsS -m 5 -H "Host: $domain" "http://$address/healthz" > /dev/null 2>&1; then
		docker image prune -f >> "$LOG" 2>&1 || true
		docker builder prune -f --filter until=168h >> "$LOG" 2>&1 || true
		say "Live: $(git rev-parse --short HEAD)"
		exit 0
	fi
	sleep 2
done
docker compose logs --tail 80 web >> "$LOG" 2>&1 || true
die "the app didn't become healthy"

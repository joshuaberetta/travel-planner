#!/usr/bin/env bash
# Deploy one commit of main. setup-shared-droplet.sh installs this as
# /usr/local/sbin/travel-deploy; GitHub Actions runs it over SSH as the
# travel-deploy user, whose key can do nothing else. By hand:
#
#   sudo travel-deploy "$(git ls-remote https://github.com/joshuaberetta/travel-planner.git main | cut -f1)"
#
# Nobody should notice an update. The new version is built and started next
# to the running one, and the running one is stopped only once the new one
# answers /healthz; the gate (deploy/gate/Caddyfile) sends visits to whichever
# answers. Two cases stop the running version first, and the gate then holds
# visits for up to half a minute and shows "back in a minute" after that:
# a migration the running code can't work beside (manage.py migration_safety),
# and too little free memory for two copies.
#
# If the new version doesn't come up, the previous one is kept (or put back)
# and the checkout returns to its commit.
#
# The repo's Actions logs are public, so details go to $LOG, not to the output.
set -euo pipefail

APP_DIR=/opt/travel
LOG=/var/log/travel-deploy.log
ROLL_NEEDS_MB=400  # free memory for a second copy of the app while both run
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
before=$(git rev-parse HEAD)
# An older commit than the one running changes nothing.
git merge -q --ff-only "$sha" >> "$LOG" 2>&1 || die "couldn't fast-forward to $sha"
say "Deploying $(git rev-parse --short HEAD)"
APP_RELEASE=$(git rev-parse --short HEAD)
export APP_RELEASE

# The app answers inside its container, whatever is in front of it.
PROBE='import os, urllib.request as u
host = os.environ["DJANGO_ALLOWED_HOSTS"].split(",")[0]
u.urlopen(u.Request("http://127.0.0.1:8000/healthz", headers={"Host": host}), timeout=5)'
healthy() { docker exec "$1" python -c "$PROBE" > /dev/null 2>&1; }
wait_healthy() {
	[[ -n ${1:-} ]] || return 1
	for _ in $(seq 90); do
		healthy "$1" && return 0
		# One that keeps falling over on start won't get better by waiting.
		[[ $(docker inspect -f '{{.RestartCount}}' "$1" 2> /dev/null || echo 0) -lt 3 ]] || return 1
		sleep 2
	done
	return 1
}

mapfile -t olds < <(docker compose ps -q web 2>> "$LOG" || true)
image=""
if [[ ${#olds[@]} -gt 0 ]]; then
	# The running version's image gets a second name before the build takes its
	# first one, so it can be found again. It stays until the next deploy.
	image=$(docker inspect -f '{{.Config.Image}}' "${olds[0]}")
	docker tag "$(docker inspect -f '{{.Image}}' "${olds[0]}")" "${image%%:*}:previous" \
		>> "$LOG" 2>&1 || true
fi
# Back to what was running: the image under its name, the checkout on its commit.
put_back() {
	[[ -n $image ]] && docker tag "${image%%:*}:previous" "$image" >> "$LOG" 2>&1 || true
	git reset -q --hard "$before" >> "$LOG" 2>&1 || true
}

deploy/backup.sh >> "$LOG" 2>&1 || { put_back; die "backup before deploying"; }
# Building takes the longest; the running version answers meanwhile.
docker compose build web >> "$LOG" 2>&1 || { put_back; die "build"; }

finish() {
	docker image prune -f >> "$LOG" 2>&1 || true
	docker builder prune -f --filter until=168h >> "$LOG" 2>&1 || true
	say "Live: $(git rev-parse --short HEAD) ($1)"
	exit 0
}

# No gate (a droplet with the bundled Caddy), or nothing running yet: start it.
if [[ ${#olds[@]} -eq 0 ]] || ! docker compose config --services 2>> "$LOG" | grep -qx gate; then
	docker compose up -d >> "$LOG" 2>&1 || die "start"
	new=$(docker compose ps -q web | head -1)
	if ! wait_healthy "$new"; then
		docker compose logs --tail 80 web >> "$LOG" 2>&1 || true
		die "the app didn't become healthy"
	fi
	finish "started"
fi

docker compose up -d --no-recreate db gate >> "$LOG" 2>&1 || die "database or gate"
# Picks up a changed deploy/gate/Caddyfile without dropping a visit.
docker compose exec -T gate caddy reload --config /etc/caddy/Caddyfile >> "$LOG" 2>&1 || true

way=side; why=""
if ! docker compose run --rm --no-deps -T --entrypoint python web manage.py migration_safety \
	>> "$LOG" 2>&1; then
	way=first; why="a migration the running version can't work beside"
fi
free_mb=$(awk '/^MemAvailable:/ { print int($2 / 1024) }' /proc/meminfo)
if [[ $way == side && $free_mb -lt $ROLL_NEEDS_MB ]]; then
	way=first; why="only $free_mb MB of memory free"
fi

if [[ $way == side ]]; then
	say "Starting the new version next to the running one"
	docker compose up -d --no-deps --no-recreate --scale web=$((${#olds[@]} + 1)) web \
		>> "$LOG" 2>&1 || { put_back; die "start"; }
	new=""
	for id in $(docker compose ps -q web); do
		[[ " ${olds[*]} " == *" $id "* ]] || new=$id
	done
	if ! wait_healthy "$new"; then
		[[ -n $new ]] && docker logs --tail 80 "$new" >> "$LOG" 2>&1 || true
		[[ -n $new ]] && docker rm -f "$new" >> "$LOG" 2>&1 || true
		put_back
		die "the new version didn't become healthy. The previous one never stopped answering"
	fi
	# It finishes what it is answering, then goes.
	docker stop -t 40 "${olds[@]}" >> "$LOG" 2>&1 || true
	docker rm "${olds[@]}" >> "$LOG" 2>&1 || true
	finish "no interruption"
fi

say "Stopping the running version first: $why. Visits wait at the gate"
docker compose up -d --no-deps --force-recreate web >> "$LOG" 2>&1 || true
new=$(docker compose ps -q web | head -1)
if ! wait_healthy "$new"; then
	docker compose logs --tail 80 web >> "$LOG" 2>&1 || true
	put_back
	docker compose up -d --no-deps --force-recreate web >> "$LOG" 2>&1 || true
	if wait_healthy "$(docker compose ps -q web | head -1)"; then
		die "the new version didn't become healthy. The previous one is back; the database keeps the migrations that ran, and the backup from before this deploy is there"
	fi
	die "the new version didn't become healthy, and neither did the previous one"
fi
finish "a short wait at the gate"

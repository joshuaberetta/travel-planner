#!/usr/bin/env bash
# Install (or update) the app on a droplet that already runs its own Caddy on
# ports 80/443, next to other services. For an empty droplet use docs/DEPLOY.md.
#
#   scp deploy/setup-shared-droplet.sh <user>@<ip>:
#   ssh -t <user>@<ip> sudo bash setup-shared-droplet.sh
#
# Safe to run again. What it does:
#   - installs Docker if missing, and opens port 80 in ufw (443 must be open already)
#   - clones the repo to /opt/travel and writes .env with fresh secrets (kept on reruns)
#   - runs Postgres and the app only; the app listens on 127.0.0.1:$APP_PORT
#   - adds site blocks for the app and the homepage (site/) to the host's Caddyfile (backup kept, checked
#     before reloading, put back if it's invalid); other sites are left alone
#   - adds the nightly jobs to /etc/cron.d/travel
#   - creates the first admin account if there isn't one
set -euo pipefail

HOME_DOMAIN="${HOME_DOMAIN:-vagemo.com}"      # the homepage, from site/
DOMAIN="${DOMAIN:-app.$HOME_DOMAIN}"         # the app
SITE_NAME="${SITE_NAME:-Vagemo}"
APP_PORT="${APP_PORT:-8001}"
APP_DIR=/opt/travel
REPO=https://github.com/joshuaberetta/travel-planner.git
CADDYFILE=/etc/caddy/Caddyfile

say() { printf '\n== %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "run with sudo"
[[ -f $CADDYFILE ]] || die "no $CADDYFILE: this script is for a droplet with its own Caddy"

say "Docker"
if ! command -v docker >/dev/null; then
	curl -fsSL https://get.docker.com -o /tmp/get-docker.sh
	sh /tmp/get-docker.sh
fi
docker compose version

say "Code in $APP_DIR"
if [[ -d $APP_DIR/.git ]]; then
	git -C "$APP_DIR" pull --ff-only
else
	git clone "$REPO" "$APP_DIR"
fi
cd "$APP_DIR"

if [[ ! -f .env ]]; then
	say "Writing .env with new secrets"
	(
		umask 077
		cat > .env <<EOF
DOMAIN=$DOMAIN
DJANGO_SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_urlsafe(50))')
POSTGRES_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
SITE_NAME=$SITE_NAME
HOME_URL=https://$HOME_DOMAIN
SIGNUP_MODE=invite
MCP_ENABLED=true
EOF
	)
fi

# Compose reads this file by itself. The bundled Caddy stays off.
cat > docker-compose.override.yml <<EOF
services:
  web:
    ports:
      - "127.0.0.1:$APP_PORT:8000"
  caddy:
    profiles: ["bundled-caddy"]
EOF

say "Building and starting"
docker compose up -d --build
ok=
for _ in $(seq 60); do
	if curl -fsS -m 5 -H "Host: $DOMAIN" "http://127.0.0.1:$APP_PORT/healthz" >/dev/null 2>&1; then ok=1; break; fi
	sleep 2
done
[[ -n $ok ]] || { docker compose logs --tail 50 web; die "the app didn't become healthy"; }
echo "App is healthy on 127.0.0.1:$APP_PORT"

say "Caddy site for $DOMAIN"
if grep -qF "# travel-planner: $DOMAIN" "$CADDYFILE"; then
	echo "Already there"
else
	backup="$CADDYFILE.before-travel"
	cp -p "$CADDYFILE" "$backup"
	cat >> "$CADDYFILE" <<EOF

# travel-planner: $DOMAIN
$DOMAIN {
	encode zstd gzip
	reverse_proxy 127.0.0.1:$APP_PORT
	header -Server
}

$HOME_DOMAIN {
	encode zstd gzip
	root * $APP_DIR/site
	file_server
	header -Server
	header X-Content-Type-Options nosniff
}

www.$HOME_DOMAIN {
	redir https://$HOME_DOMAIN{uri} permanent
}
EOF
	if ! caddy validate --config "$CADDYFILE" --adapter caddyfile || ! systemctl reload caddy; then
		cp -p "$backup" "$CADDYFILE"
		systemctl reload caddy || true
		die "Caddy refused the new config; the old one is back"
	fi
fi
if ufw status | grep -q 'Status: active'; then ufw allow 80/tcp; fi

say "Scheduled jobs"
cat > /etc/cron.d/travel <<EOF
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
5 * * * *  root cd $APP_DIR && docker compose exec -T web python manage.py check_overlaps >> /var/log/travel-jobs.log 2>&1
25 * * * * root cd $APP_DIR && docker compose exec -T web python manage.py run_agent >> /var/log/travel-jobs.log 2>&1
40 7 * * 1 root cd $APP_DIR && docker compose exec -T web python manage.py send_digests >> /var/log/travel-jobs.log 2>&1
15 3 * * * root cd $APP_DIR && deploy/backup.sh >> /var/log/travel-backup.log 2>&1
20 3 * * * root cd $APP_DIR && docker compose exec -T web python manage.py cleartokens >> /var/log/travel-jobs.log 2>&1
EOF
chmod 644 /etc/cron.d/travel

say "Admin account"
if docker compose exec -T web python manage.py shell -c \
	"from django.contrib.auth import get_user_model as g; raise SystemExit(0 if g().objects.filter(is_superuser=True).exists() else 3)"; then
	echo "Already there"
else
	docker compose exec web python manage.py createsuperuser
fi

say "Done: homepage https://$HOME_DOMAIN, app https://$DOMAIN"

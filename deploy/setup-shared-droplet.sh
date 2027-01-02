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
#   - runs Postgres, the app and a small gate in front of it, which listens on
#     127.0.0.1:$APP_PORT and lets an update happen without anyone noticing
#   - adds site blocks for the app and the homepage (site/) to the host's Caddyfile (backup kept, checked
#     before reloading, put back if it's invalid); other sites are left alone
#   - adds the nightly jobs to /etc/cron.d/travel
#   - lets GitHub Actions deploy: a travel-deploy user whose key can only run
#     deploy/travel-deploy.sh
#   - creates the first admin account if there isn't one
set -euo pipefail

HOME_DOMAIN="${HOME_DOMAIN:-vagemo.com}"      # the homepage, from site/
DOMAIN="${DOMAIN:-app.$HOME_DOMAIN}"         # the app
SITE_NAME="${SITE_NAME:-Vagemo}"
APP_PORT="${APP_PORT:-8001}"
APP_DIR=/opt/travel
REPO=https://github.com/joshuaberetta/travel-planner.git
# A private repository is read with a key of the server's own: its public half
# is a read-only deploy key on GitHub (docs/DEPLOY.md, "Get the code").
REPO_KEY=/root/.ssh/travel_repo
REPO_SSH=git@github.com:joshuaberetta/travel-planner.git
REPO_SSH_COMMAND="ssh -i $REPO_KEY -o IdentitiesOnly=yes -o UserKnownHostsFile=/root/.ssh/known_hosts"
CADDYFILE=/etc/caddy/Caddyfile
# Public half of the key GitHub Actions deploys with; the private half is the
# DEPLOY_SSH_KEY secret in the repo's "production" environment.
DEPLOY_KEY="${DEPLOY_KEY:-ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIIvdGfuescyb1oO2FfqCkM4FEC6VqLjxkwQJkGHQ83TJ github-actions-travel-deploy}"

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
if [[ -f $REPO_KEY ]]; then
	REPO=$REPO_SSH
	export GIT_SSH_COMMAND=$REPO_SSH_COMMAND
	ssh-keygen -F github.com -f /root/.ssh/known_hosts > /dev/null 2>&1 \
		|| ssh-keyscan -t ed25519 github.com >> /root/.ssh/known_hosts 2> /dev/null
fi
if [[ -d $APP_DIR/.git ]]; then
	[[ -f $REPO_KEY ]] && git -C "$APP_DIR" remote set-url origin "$REPO"
	git -C "$APP_DIR" pull --ff-only
else
	git clone "$REPO" "$APP_DIR"
fi
# Later fetches (each deploy) use the same key without being told.
[[ -f $REPO_KEY ]] && git -C "$APP_DIR" config core.sshCommand "$REPO_SSH_COMMAND"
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
  caddy:
    profiles: ["bundled-caddy"]
  # In front of the app, so an update can run two copies for a moment
  # (deploy/gate/Caddyfile, deploy/travel-deploy.sh).
  gate:
    image: caddy:2-alpine
    restart: unless-stopped
    ports:
      - "127.0.0.1:$APP_PORT:8080"
    volumes:
      - ./deploy/gate:/etc/caddy:ro
    depends_on:
      - web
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
	request_body {
		max_size 35MB
	}
	reverse_proxy 127.0.0.1:$APP_PORT
	header -Server
}

$HOME_DOMAIN {
	encode zstd gzip
	root * $APP_DIR/site
	file_server
	header -Server
	header X-Content-Type-Options nosniff
	header Strict-Transport-Security "max-age=2592000"
	header Referrer-Policy strict-origin-when-cross-origin
	header X-Frame-Options DENY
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
if [[ $(ufw status) == *'Status: active'* ]]; then ufw allow 80/tcp; fi

say "Scheduled jobs"
cat > /etc/cron.d/travel <<EOF
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
5 * * * *  root cd $APP_DIR && docker compose exec -T web python manage.py check_overlaps >> /var/log/travel-jobs.log 2>&1
25 * * * * root cd $APP_DIR && docker compose exec -T web python manage.py run_agent >> /var/log/travel-jobs.log 2>&1
40 7 * * 1 root cd $APP_DIR && docker compose exec -T web python manage.py send_digests >> /var/log/travel-jobs.log 2>&1
*/10 * * * * root cd $APP_DIR && docker compose exec -T web python manage.py send_travel_notes >> /var/log/travel-jobs.log 2>&1
15 3 * * * root cd $APP_DIR && deploy/backup.sh >> /var/log/travel-backup.log 2>&1
# Logs are kept for 14 days, as the privacy page says.
10 4 * * * root cd $APP_DIR && deploy/trim-logs.sh >> /var/log/travel-jobs.log 2>&1
20 3 * * * root cd $APP_DIR && docker compose exec -T web python manage.py cleartokens >> /var/log/travel-jobs.log 2>&1
# First of the month: prove the newest backup restores, in a throwaway database.
30 4 1 * * root cd $APP_DIR && deploy/restore-check.sh >> /var/log/travel-backup.log 2>&1
EOF
chmod 644 /etc/cron.d/travel

# deploy/trim-logs.sh does this now; the two would trip over each other.
rm -f /etc/logrotate.d/travel

say "Deploys from GitHub Actions"
install -o root -g root -m 755 deploy/travel-deploy.sh /usr/local/sbin/travel-deploy
id travel-deploy >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/travel-deploy --shell /bin/sh travel-deploy
install -d -o root -g travel-deploy -m 750 /var/lib/travel-deploy/.ssh
printf 'restrict,command="sudo -n /usr/local/sbin/travel-deploy \\"$SSH_ORIGINAL_COMMAND\\"" %s\n' "$DEPLOY_KEY" > /var/lib/travel-deploy/.ssh/authorized_keys
chown root:travel-deploy /var/lib/travel-deploy/.ssh/authorized_keys
chmod 640 /var/lib/travel-deploy/.ssh/authorized_keys
echo 'travel-deploy ALL=(root) NOPASSWD: /usr/local/sbin/travel-deploy' > /etc/sudoers.d/.travel-deploy.new
chmod 440 /etc/sudoers.d/.travel-deploy.new
visudo -cqf /etc/sudoers.d/.travel-deploy.new || die "bad sudoers rule"
mv /etc/sudoers.d/.travel-deploy.new /etc/sudoers.d/travel-deploy
# end of deploys

say "Admin account"
if docker compose exec -T web python manage.py shell -c \
	"from django.contrib.auth import get_user_model as g; raise SystemExit(0 if g().objects.filter(is_superuser=True).exists() else 3)"; then
	echo "Already there"
else
	docker compose exec web python manage.py createsuperuser
fi

say "Done: homepage https://$HOME_DOMAIN, app https://$DOMAIN"

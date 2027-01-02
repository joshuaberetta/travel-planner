# Security and upkeep

What was checked in the December 2026 audit, what was fixed, and what the
owner still has to do on the server. The steps in the last part are written
to be run as they stand.

## How the audit was done

Three separate reviews of the code (who can read or change what; links,
uploads and text from outside; dead code, slow pages and tests), plus checks of
the live site's responses, the git history, and the dependencies. The server
itself could not be reached from the audit, so everything about the machine
is in "Steps on the server" below and has not been checked.

## What was found, worst first

No way was found to read or change another person's stays, bookings, costs or
receipts by guessing an id. Token generation, sign-in, the connector's
permissions, the payment webhook and file storage were sound.

| # | Finding | State |
|---|---|---|
| 1 | A copy of plans for a linked friend was written straight into their account, unasked | Fixed: it is now an offer they keep or discard (#99) |
| 2 | An invitation link, opened by another signed-in person, tied them to the inviter's private contact | Fixed (#99) |
| 3 | Any account could have the site email any address, without limit, with links of its choosing | Fixed: daily ceilings, no links from names and titles (#102) |
| 4 | Sign-in and other limits were counted per server process and per proxy address, so they were far looser than written | Fixed: shared cache, the visitor's real address (#94) |
| 5 | Secret links (boards, invitations, calendars) were written to the access log and to error reports | Fixed (#94) |
| 6 | No content security policy; short HSTS | Fixed in the app (#94). Landing site: step 4 below |
| 7 | A small picture file could expand to fill the server's memory | Fixed (#94) |
| 8 | A follower with Full access saw what an early check-in cost; event notes ignored a lower level; a named companion saw a hidden stay's dates in stay limits | Fixed (#99) |
| 9 | A payment could be recorded to someone only invited to a trip | Fixed (#99) |
| 10 | One connector call could carry any number of requests under one count | Fixed (#94) |
| 11 | Place search had no ceiling per account | Fixed (#102) |
| 12 | Any account can write the shared notes on places and seasons that everyone, and the assistant, reads | Open: decision 1 below |
| 13 | The in-app assistant reads other people's text and can also change the account | Open: decision 2 below |
| 14 | Long-lived links (follow, calendar, trip invitation, shared list, shared adventure) are stored as they are and never expire | Open: decision 3 below |
| 15 | No ceiling on total model spending unless one is set | Open: decision 4 below |
| 16 | Pillow 13.0.0 has an open advisory with no fixed release yet | Watch: update when one is out. Uploads are size-limited and re-encoded |
| 17 | Backups are not encrypted before upload; nobody is told when one fails; a restore had never been tried | Tools added (#94). Steps 5 and 6 below |
| 18 | A deploy cannot be rolled back with one command | Step 8 below |
| 19 | Seven tests would have started failing on 1 January 2027, more later in the year | Fixed: tests run on a fixed clock |

## Decisions for the owner

1. **Who may write shared place notes.** Today any account can, through the
   connector. That was chosen on purpose, so people's own assistants fill the
   shared notes. The risk is one account writing false or planted text that
   everyone's assistant then reads. Options: leave it; keep a record of who
   wrote each note and let the owner take one back; or let only paid or
   long-standing accounts write.
2. **The assistant after reading other people's text.** Safest is that, once
   it has read a tip, a board card or a group message in a conversation, its
   changes become proposals to confirm. This makes it ask more often.
3. **Hashing and expiring long-lived links.** Doing this breaks every link
   already handed out (calendar feeds people subscribed to, follow links).
   Worth doing before there are many users; it needs a notice to those who
   have them.
4. **A ceiling on model spending.** Set `AGENT_GLOBAL_MONTHLY_BUDGET_USD` in
   `.env` to a figure you are happy to lose in a bad month. It is 0 (no
   ceiling) unless set.
5. **Real names in the history.** The `seed` command held a real draft plan
   with real names, and tests and planning notes used real first names. All of
   that is out of the current code (26 Dec 2026), but the repository is public
   and every earlier commit, and several old branches, still hold it. Taking
   it out means rewriting history, which cannot be undone, changes every
   commit id, and needs old branches deleted and a forced push to `main`.
   Making the repository private hides it at once, though anyone who already
   copied it keeps their copy.

## Steps on the server

Nothing here was run for you. Each block says what it does. Do them in this
order; none needs downtime unless it says so. Keep a second terminal signed in
while changing anything about sign-in or the firewall, and only close it once
a fresh sign-in works.

### 1. Updates

```sh
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y unattended-upgrades
sudo dpkg-reconfigure -plow unattended-upgrades   # answer Yes
cat /var/run/reboot-required 2>/dev/null          # if it prints, reboot at a quiet time
```

### 2. Firewall

Only SSH and the web ports need to be open. Check what is open first.

```sh
sudo ss -tlnp                      # what is listening, and on which address
sudo ufw status verbose
```

Postgres must not appear on a public address (the compose file publishes no
database port). If ufw is inactive:

```sh
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable                    # could lock you out if SSH is on another port: check first
```

Docker publishes ports past ufw. The app's port is bound to 127.0.0.1 by the
setup script; confirm with `docker compose -f /opt/travel/docker-compose.yml ps`
that no port shows `0.0.0.0`.

### 3. Who can sign in

```sh
sudo sshd -T | grep -Ei 'permitrootlogin|passwordauthentication|pubkeyauthentication'
getent passwd | awk -F: '$7 !~ /(nologin|false)$/ {print $1}'   # accounts with a shell
sudo ls -la /root/.ssh/authorized_keys /home/*/.ssh/authorized_keys 2>/dev/null
```

Wanted: `passwordauthentication no`, `permitrootlogin prohibit-password` or
`no`, and only keys you recognise. To change, with your key already working:

```sh
printf 'PasswordAuthentication no\nPermitRootLogin prohibit-password\n' | sudo tee /etc/ssh/sshd_config.d/60-hardening.conf
sudo sshd -t && sudo systemctl reload ssh      # then test a new sign-in before closing this one
sudo apt install -y fail2ban
```

The deploy key from GitHub can only run the deploy script
(`/var/lib/travel-deploy/.ssh/authorized_keys` starts with `restrict,command=`).
Check that line is still as the setup script wrote it.

### 4. The web server in front (host Caddy)

In the app's block of the host Caddyfile, add a ceiling on upload size, and in
the landing site's block the same headers the app now sends:

```
request_body {
	max_size 35MB
}
```

```
header {
	Strict-Transport-Security "max-age=31536000"
	X-Content-Type-Options "nosniff"
	Referrer-Policy "strict-origin-when-cross-origin"
	X-Frame-Options "DENY"
}
```

```sh
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile && sudo systemctl reload caddy
```

After a week with no trouble, set `DJANGO_HSTS_SECONDS=31536000` in
`/opt/travel/.env` and run `cd /opt/travel && docker compose up -d`.

If another proxy or a content network is ever put in front of Caddy, set
`TRUSTED_PROXY_COUNT=2`, or every visitor will share one address for limits.

### 5. Backups: an alarm, and a restore tried

Make a check on a "dead man's switch" service (healthchecks.io has a free
plan), copy its address into `.env` as `BACKUP_PING_URL=...`, then:

```sh
cd /opt/travel && sudo deploy/backup.sh && echo done      # the check turns green
sudo deploy/restore-check.sh                              # restores the newest dump into a throwaway database and counts rows
```

`restore-check.sh` never touches the live database. Re-running
`deploy/setup-shared-droplet.sh` adds it to the schedule for the first of
each month; or add this line to `/etc/cron.d/travel`:

```
30 4 1 * * root cd /opt/travel && deploy/restore-check.sh >> /var/log/travel-backup.log 2>&1
```

On the storage bucket: keep it private, turn on versioning, and add a rule
that deletes copies after 30 days. The dumps hold everything, so anyone with
the bucket's key can read it all; use a key that can only write to that one
bucket.

### 6. Watching

- **Is it up**: an outside check on `https://app.vagemo.com/healthz` every
  few minutes, with an alert to your phone. The same service can warn before
  the certificate expires.
- **Errors**: Sentry is wired in; set `SENTRY_DSN` if it is not set.
- **Disk**: DigitalOcean's free monitoring has a disk alert; set it at 80%.
  By hand: `df -h / && docker system df`.
- **Jobs**: `sudo tail -50 /var/log/travel-jobs.log`.

- **Logs go after 14 days**, as the privacy page says: `deploy/trim-logs.sh`,
  once a day, for `/var/log/travel-*.log` and what Vagemo's own containers
  print (the access log among it). It touches no other site's logs. On a
  droplet set up before it existed, once:

  ```sh
  echo '10 4 * * * root cd /opt/travel && deploy/trim-logs.sh >> /var/log/travel-jobs.log 2>&1' | sudo tee -a /etc/cron.d/travel
  sudo rm -f /etc/logrotate.d/travel
  cd /opt/travel && sudo deploy/trim-logs.sh && echo done
  ```

### 7. The database account

The app signs in to Postgres as the database's owner, inside a private Docker
network. That is normal for this size. Check the settings file is readable by
root alone and the database password is long:

```sh
sudo stat -c '%a %U' /opt/travel/.env                              # 600 root is right
sudo sed -n 's/^POSTGRES_PASSWORD=//p' /opt/travel/.env | wc -c     # 25 or more is right
```

### 8. Rolling back a deploy

Every deploy takes a backup first. To go back to the commit before, when the
new one did not change the database:

```sh
cd /opt/travel
sudo git log --oneline -5                         # find the commit that was running
sudo git checkout <that commit>
sudo APP_RELEASE=$(git rev-parse --short HEAD) docker compose up -d --build
curl -fsS -H "Host: app.vagemo.com" http://127.0.0.1:8001/healthz
```

The next merge to main deploys main again, so also revert the bad change on
GitHub. If the new version changed the database, restore the backup taken
just before it with `deploy/restore.sh` (this replaces the live data with the
backup: read the script's header first).

To stop merges going live by themselves while you look, remove the
`DEPLOY_HOST` variable in the repository's settings; put it back to resume.

### 9. Staff accounts

Turn on two-step sign-in for every account that can open `/admin/` or
`/business/` (on the Profile page). There should be as few of those as possible:

```sh
cd /opt/travel && docker compose exec -T web python manage.py shell -c "from django.contrib.auth import get_user_model as g; print(list(g().objects.filter(is_staff=True).values_list('username', flat=True)))"
```

## Kept up by itself

- Dependabot opens pull requests for Python, npm, Docker and GitHub Actions
  updates every week. The test suite runs on each.
- CI checks lint, types, translations, both databases and the Docker build on
  every pull request.

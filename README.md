# Travel planner

A small, self-hosted travel planner for a handful of people: stays and events
on a map and a timeline, marked work / personal / joint, private by default.
Runs at **travel.joshuaberetta.com**. See [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md)
for the plan and phases.

Django 5 · server-rendered templates + HTMX + Alpine.js · MapLibre GL (OpenFreeMap
tiles) · vis-timeline · django-allauth (invite-only) · Postgres in production,
SQLite locally · Docker Compose with Caddy for HTTPS.

## What works (Phases 0–1)

- Sign-in (username or email) with optional two-factor login; sign-up is
  closed. Accounts are made by an admin.
- Profile: display name, colour, home base.
- Stays: add, edit, delete (HTMX forms with inline validation), with place
  search (saved places first, then Photon/OpenStreetMap, cached in the DB).
- Events (conference, wedding…) inside a stay or on their own.
- Timeline: one row per person, coloured by category; tentative hatched, ideas
  dashed. Click to open, double-click empty space to add a stay on that date.
- Map: pins per stay (fill = category, ring = person), lines joining each
  person's stays in date order (dashed towards tentative plans).
- List view grouped by year.
- Filters on all three: person, category, status, date range (kept in the URL).
- Following: ask to follow someone by username or email; they approve and
  choose what you see: *Busy* (only that they're away), *Location* (city and
  dates) or *Details* (titles, events, who they're with). Emails on request
  and approval. Manage it all on the People page.
- Invites: ask to follow someone by email who isn't on here yet and they get
  a single-use sign-up link (valid 14 days). When they join, your follow
  request is waiting for them. Sign-up is otherwise closed; set
  `SIGNUP_MODE=closed` to turn invites off too.
- Overlaps: when you and someone you follow are within your overlap distance
  (default 50 km, on your profile) on the same dates, a few days apart, or
  nearby (up to 300 km). The Overlaps page lists them by friend and month,
  with how to reach them (their "How to reach me" note, and email if they
  chose to share it); a badge counts new ones. Overlapping stays glow on the
  timeline and map, and a filter shows only those. Only uses what they let
  you see at Location level or above. Trips you're on together are tucked
  away.
- People I know, by place (private): note where friends and colleagues are
  based (a city, or anywhere in a country) and how to reach them. Each of
  your upcoming stays lists who you know there, nearby or in the country,
  on the stay page and the Overlaps page, with snooze, "not this trip" and
  "met them". A reminder email comes a set time before arrival (default 3
  weeks, per person if you like). Only you ever see any of this.
- Contacts: people without an account (say, a partner not on here yet) whose
  stays you add yourself. Add, edit and delete them on the People page. Only
  you see them.
- Visibility: a stay is private unless marked "People I let follow me", and
  then followers see it at their level. Notes are never shared.
- `seed` command with Josh's and Shantara's draft 2027 plan.

## Next steps

The roadmap is in [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md#roadmap) and the
task list in [docs/NEXT_TASKS.md](docs/NEXT_TASKS.md). In short:

- **Now, live for Josh**: deploy, email provider, off-site backups,
  two-factor login.
- **Next, v1 friends and overlaps**: approximate dates, following with three
  sharing levels, invites, contacts, overlap detection, overlaps page and
  email alerts, and private reminders to reach out to people you know who
  live near where you are going.
- **Then, v1.1 Claude connector**: an MCP server so Claude can read and
  change the plan by voice or chat, and turn booking emails into drafts;
  iCal feed.
- **Later**: full layered sharing, trips and budgets, journal and links to
  other travel apps, open sign-up with Paddle subscriptions (as Vagemo), a
  proactive travel agent (paid, with place briefs: currency, SIM, plugs,
  weather, co-working, and activities that match your interests), and
  research into a reverse marketplace. A weekly newsletter for the free plan,
  with a plain privacy policy: no selling data, no training AI on it.

## Name ideas

**Chosen: Vagemo** ("wanderlust"), spelled with an *e*. The domain will be
vagemo.com (not bought yet).

The app runs at travel.joshuaberetta.com for now. Candidates for its own name
and domain, in Esperanto. Not yet checked for availability. Esperanto's
accented letters (ĉ ĝ ĥ ĵ ŝ ŭ) are awkward in domains, so the shortlist avoids
them; where a word has one, the usual fallbacks are dropping the accent
(vojago) or the "x" convention (vojagxo).

**Shortlist**

| Name | Meaning | Why |
|---|---|---|
| **Vagemo** | wanderlust (*vag-* wander, *-em-* inclination) | Closest to "wanderlust"; short, no accents, easy to say |
| **Kunvoje** | together on the way | Fits the overlap and meet-up feature, and sharing with Shantara and friends |
| **Survoje** | on the way, en route | Everyday word, friendly, no accents |
| **Mondvaganto** | world wanderer | "World traveller", distinctive, so more likely free |
| **Kien** | where to? | Very short; likely taken as .com, maybe free on .app or .io |

**Also possible**

- *Vojaĝemo* (love of travel), *Vojaĝanto* (traveller), *Vojaĝo* (journey):
  the most literal, but they have ĝ.
- *Vagado* (wandering), *Vaganto* (wanderer), *Migremo* (urge to roam).
- *Kunvojaĝanto* (travel companion): long, but says what the overlap feature does.
- *Ĉirkaŭmonde* (around the world), *Tutmonde* (worldwide).
- *Horizonto* (horizon), *Kompaso* (compass), *Valizo* (suitcase), *Itinero*
  (itinerary): more like ordinary words, so more likely taken.

Suggested order to check: vagemo, kunvoje, survoje, mondvaganto, each on .com,
.app and .io, plus a subdomain of joshuaberetta.com as a fallback
(e.g. vagemo.joshuaberetta.com).

## Run locally

Needs Python 3.12+.

```sh
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python manage.py migrate
python manage.py seed            # prints passwords for users josh and shantara
python manage.py runserver
```

Open http://localhost:8000. `/admin/` works for josh (a superuser in the seed).

Tests and lint:

```sh
python manage.py test            # uses config.settings.test automatically
ruff check . && ruff format --check .
```

Settings live in `config/settings/` (`base`, `dev`, `test`, `prod`); everything
machine-specific comes from environment variables, listed in `.env.example`.

## Deploy (DigitalOcean droplet or any small VPS)

Full walkthrough, including connecting Claude: [docs/DEPLOY.md](docs/DEPLOY.md).

The stack is three containers: `db` (Postgres 16), `web` (gunicorn), `caddy`
(HTTPS with automatic Let's Encrypt certificates). Migrations run when `web`
starts. A 1 GB droplet is plenty.

1. **DNS**: add an `A` record `travel.joshuaberetta.com` → the droplet's IPv4
   address (and `AAAA` for IPv6 if the droplet has one). Caddy cannot get a
   certificate until this resolves.
2. **Firewall**: allow 22, 80 and 443 (DigitalOcean cloud firewall and/or
   `ufw allow 80,443/tcp`).
3. **Docker** on the droplet (Ubuntu): `curl -fsSL https://get.docker.com | sh`
   (or use DigitalOcean's Docker 1-Click image).
4. **Code and config**:
   ```sh
   git clone https://github.com/joshuaberetta/travel-planner.git /opt/travel
   cd /opt/travel
   cp .env.example .env
   # fill in DJANGO_SECRET_KEY and POSTGRES_PASSWORD:
   python3 -c "import secrets; print(secrets.token_urlsafe(50))"
   ```
   If the repository is private, the clone needs a read-only deploy key
   (GitHub → repo → Settings → Deploy keys).
5. **Start**:
   ```sh
   docker compose up -d --build
   docker compose exec web python manage.py createsuperuser
   ```
   Make other accounts in `/admin/` (Users → Add). Or, for a demo, load the
   seed data: `docker compose exec web python manage.py seed`.
6. **Check**: `https://travel.joshuaberetta.com/healthz` returns `ok`. Once
   HTTPS has worked for a while, set `DJANGO_HSTS_SECONDS=31536000` in `.env`
   and `docker compose up -d`.

**Update**: `cd /opt/travel && git pull && docker compose up -d --build`.

**Email** (Resend): in Resend, add the sending domain and create the DNS
records it lists (DKIM and SPF; add a DMARC record too), then create an API
key with sending access only. In `.env` set `EMAIL_PROVIDER=resend`,
`EMAIL_API_KEY`, `DEFAULT_FROM_EMAIL` (an address on that domain), and
`DJANGO_ADMINS` to get server errors by email. Test
with `docker compose exec web python manage.py sendtestemail you@example.com --admins`.

**Backups**: all data is in Postgres. `deploy/backup.sh` dumps it, keeps 7
days locally and, with the `BACKUP_S3_*` settings, copies each dump to
S3-compatible storage such as DigitalOcean Spaces (add a 30-day lifecycle rule
on the bucket). Nightly cron on the droplet:

```sh
15 3 * * * cd /opt/travel && deploy/backup.sh >> /var/log/travel-backup.log 2>&1
```

`deploy/restore.sh <file>` restores a dump (replaces all data; asks first).

**Overlaps**: `check_overlaps` refreshes everyone's stored overlaps and emails
people who chose "straight away"; `send_digests` sends the weekly digest to
people who chose "weekly" (the default). Each overlap is emailed once, and
again only if its dates or certainty change. Every email has an unsubscribe
link (also one-click from the mail client). Cron on the droplet:

```sh
5 * * * * cd /opt/travel && docker compose exec -T web python manage.py check_overlaps >> /var/log/travel-overlaps.log 2>&1
40 7 * * 1 cd /opt/travel && docker compose exec -T web python manage.py send_digests >> /var/log/travel-overlaps.log 2>&1
```

Links in these emails use `SITE_URL`, which Compose sets to `https://$DOMAIN`.

**Claude connector (MCP)**: set `MCP_ENABLED=true` in `.env` and restart.
Then in Claude: Settings → Connectors → Add custom connector, with the URL
`https://$DOMAIN/mcp`. Claude registers itself, sends you to the site to sign
in and press Allow. It can then read and change your stays and events, and
with the opt-in budget box ticked, your trips' bookings and money. Step by
step: [docs/DEPLOY.md](docs/DEPLOY.md).
Each user can disconnect it from their profile. Expired tokens pile up, so
clear them nightly:

```sh
20 3 * * * cd /opt/travel && docker compose exec -T web python manage.py cleartokens >> /var/log/travel-overlaps.log 2>&1
```

**Calendar feed**: each user can turn on a private iCal link on their
profile and subscribe to it from Google Calendar, Apple Calendar or Outlook. Bookings
(flights, trains, check-in and check-out) are left out unless they tick
"Include my bookings" there.

**Sign-up and billing (Vagemo trial)**: `SIGNUP_MODE=open` lets anyone
join (with email confirmation); `BILLING_ENABLED=true` turns on the Free and
Plus plans, sold through Paddle. Both are off by default, and accounts made
before billing existed keep every feature. Setup and testing:
[docs/DEPLOY.md](docs/DEPLOY.md), step 9. Each user can download all their
data or delete their account from their profile.

**To do before trips (the travel agent)**: the To do page lists what to
check before upcoming stays. Schengen days and passport validity are worked
out locally for everyone; `run_agent` (hourly cron) keeps the lists fresh and
emails urgent items, and `send_digests` includes the rest weekly. With
`AGENT_ENABLED=true` and `ANTHROPIC_API_KEY` set, a research agent (Claude
with web search, Plus only, budgeted per user) adds entry rules, advisories
and shared place briefs, with sources: [docs/DEPLOY.md](docs/DEPLOY.md),
step 10.

```sh
25 * * * * cd /opt/travel && docker compose exec -T web python manage.py run_agent >> /var/log/travel-agent.log 2>&1
```

**Two-factor login**: each user turns it on from their profile page
(authenticator app, with recovery codes).

**Logs**: `docker compose logs -f web caddy`.

## Notes

- No secrets in the repository: `.env` is git-ignored.
- Frontend libraries are vendored in `static/vendor/` (see its README), so the
  only third-party requests from pages are map tiles (OpenFreeMap) and, from
  the server, place search (Photon) and daily exchange rates for budget totals
  (Frankfurter, ECB reference rates; only a date is sent, and each day is
  fetched once and kept). Set `GEOCODER_USER_AGENT` to include a contact, as
  Photon's fair-use terms ask. `FX_RATES_URL` points elsewhere if you
  self-host Frankfurter.
- Password reset needs SMTP settings in `.env`; without them emails go to the
  `web` log.

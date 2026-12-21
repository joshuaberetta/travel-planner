# Travel planner

A small, self-hosted travel planner for a handful of people: stays and events
on a map and a timeline, marked work / personal / joint, private by default.
Runs at **travel.joshuaberetta.com**. See [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md)
for the plan and phases.

Django 5 · server-rendered templates + HTMX + Alpine.js · MapLibre GL (OpenFreeMap
tiles) · vis-timeline · django-allauth (invite-only) · Postgres in production,
SQLite locally · Docker Compose with Caddy for HTTPS.

## What works (Phases 0–1)

- Sign-in (username or email); sign-up is closed. Accounts are made by an admin.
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
- Visibility: a stay is private unless marked "friends", and then only users
  the owner shares with (a `Share` row, set in the admin for now) see it.
- `seed` command with Josh's and Shantara's draft 2027 plan.

## Next steps

Not built yet; designs are in [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md):

- **Phase 2, people, following and overlaps**: follow friends, get notified
  when your plans cross (same place and time, or near misses), and reach out
  to make a plan. Contacts, invites, and several sharing levels
  (hidden / busy / location / details / full) per audience.
- **Positioning**: a planning hub that links to Polarsteps, Couchsurfing,
  Workaway, Booking.com and others (mainly via email import through Claude
  and calendar feeds), rather than competing with them.
- **Phase 3, API and MCP server**: a remote MCP connector so Claude can read
  and change the plan by voice or chat and turn travel emails into draft
  stays and bookings.
- **Phase 4, trips, bookings and budgets**: a private planning view with
  costs per trip, stay and booking.
- **Phase 6, SaaS experiment**: open sign-up with email verification,
  transactional email, and Stripe subscriptions (test mode first), to try the
  full flow of a small paid app.
- **Phase 7, proactive travel agent (paid)**: from a rough plan, research
  runs that track visas and stay limits (e.g. Schengen 90/180), advisories and
  news affecting the trip, flight prices and accommodation that fits, and
  send alerts with official sources. Suggests only; never books on its own.
- **Idea to research, reverse marketplace**: travellers post a request (area,
  dates, budget) and hotels, hosts and other businesses send their best
  offers, so the customer holds the bargaining power.

## Name ideas

**Chosen: Vagemo** ("wanderlust"). The domain spelling is to confirm: vagemo.com
matches the name, vagamo.com was reported as available.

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
   The repository is private, so the clone needs a deploy key or a token
   (GitHub → repo → Settings → Deploy keys, read-only).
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

**Backups**: the data is all in Postgres. A nightly cron on the droplet:

```sh
0 3 * * * cd /opt/travel && docker compose exec -T db pg_dump -U travel travel | gzip > /var/backups/travel-$(date +\%F).sql.gz
```

Copy those off the server (or enable DigitalOcean droplet backups).

**Logs**: `docker compose logs -f web caddy`.

## Notes

- No secrets in the repository: `.env` is git-ignored.
- Frontend libraries are vendored in `static/vendor/` (see its README), so the
  only third-party requests from pages are map tiles (OpenFreeMap) and, from
  the server, place search (Photon). Set `GEOCODER_USER_AGENT` to include a
  contact, as Photon's fair-use terms ask.
- Password reset needs SMTP settings in `.env`; without them emails go to the
  `web` log.

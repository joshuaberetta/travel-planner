# Travel planner

A small, self-hosted travel planner for a handful of people: stays and events
on a map and a timeline, marked work / personal / joint, private by default.
Runs at **travel.joshuaberetta.com**; a public trial as **Vagemo** is built
but off until configured. See [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md) for the
plan and [docs/NEXT_TASKS.md](docs/NEXT_TASKS.md) for what is done, milestone
by milestone.

Django 5 · a React, TypeScript and Vite front end (`frontend/`) · a drawn Equal
Earth map (d3-geo) · django-allauth (with two-factor login) · Postgres in
production, SQLite locally · Docker Compose with Caddy for HTTPS · django-anymail
(Resend) for email · django-oauth-toolkit for the Claude connector · Paddle for
subscriptions · the Anthropic SDK for the research agent.

## What works

**Your plans**

- Sign-in (username or email) with optional two-factor login.
- Profile: display name, colour, home base, home currency, email settings.
- In English, French, Spanish and Arabic (right to left): the app, its emails
  and the homepage. See [Languages](frontend/README.md#languages).
- Stays and events (conference, wedding…), added with forms and place
  search (saved places first, then Photon/OpenStreetMap, cached). Dates can be
  exact, approximate ("~22 Feb") or a month ("June 2027 (TBC)"); stays can be
  confirmed, tentative or an idea.
- Timeline (one row per person; tentative hatched, ideas dashed), travel
  lines, map (pins and routes per person, and play through the year) and a
  list by year, with filters kept in the URL.
- Contacts: people without an account whose stays you add yourself.
- Travel history: countries and cities you've been to on a map, with a
  comparison against friends who share theirs.
- Travelled together: the places you've been with other people, from group
  trips and the companions on your stays.
- Friends' travel history on one map, with tips: ask a friend what they'd
  recommend somewhere they've been; tips also count in "where next".
- Right now: the city you're in, for friends, only if you switch it on.
- Bucket list: adventures for someday, with no dates yet. Each shows where
  it could fit among your plans; open one to friends or ask someone along,
  see who would join, and turn it into a trip (or a group trip with those
  who are in) when it firms up. A map of the ones with a place. On paid
  plans the assistant suggests adventures from a sentence and researches
  each one (best months, cost, who to write to), within a monthly allowance.
- Leaderboard (`/been/leaderboard/`): share of the world's land covered, and
  countries, continents, capital cities and countries lived in, beside friends
  who share their history and, as a position only, all travellers (shown once
  20 people have a history). A story-sized picture of it can be posted. In
  travel history the United Kingdom counts as England, Scotland, Wales and
  Northern Ireland, so the world is 198 countries.
- Change history of web and connector edits on the profile; Claude can undo
  the latest through the connector.
- Private calendar feed (iCal) to subscribe to from Google, Apple or Outlook;
  optional bookings and people you follow.
- `seed` command with Josh's and Shantara's draft 2027 plan.

**Sharing and friends**

- Following: ask to follow someone by username or email; they approve and
  choose your level: *Busy* (away, not where), *Location* (city and dates),
  *Details* (titles, events, who they're with) or *Full* (also notes and
  bookings, never costs, for a partner or travel companion).
- Invites by email for people not on here yet (single-use link, 14 days).
- Layered sharing (Sharing page): groups of your followers ("Family", "Close
  friends"), and on any stay, event or trip a level per group that overrides
  their own, up or down, even on a private stay. Tentative stays and ideas
  can be capped at Busy or Location. "See it as a follower" previews your
  plans as one follower sees them.
- Overlaps: when you and someone you follow are near each other on the same
  dates, a few days apart, or nearby; Overlaps page with a badge, highlights
  on the timeline and map, and emails straight away or weekly.
- People I know, by place (private): where friends and colleagues are based,
  matched to your upcoming stays, with reach-out reminders before you arrive.

**Trips and money** (private; Plus when billing is on)

- Trips grouping stays and events, with the gaps between stays and private
  notes.
- Bookings (flights, trains, buses, car hire, lodging, tickets) with times in
  their time zones, references and costs; optionally in your calendar feed.
- Budgets and expenses in any currency (daily ECB rates), work
  reimbursements, splits and settle up with friends.
- Dashboard: next actions (stays without lodging, unclaimed expenses, trips
  over budget, tentative stays coming up), budget against actual, who owes
  you.

**Before your trips (the travel agent)**

- To do page: what to check or do before upcoming stays, urgent first, with
  sources; on each stay page too ("Before you go"), and a badge for urgent
  items. Mark items done or not relevant; they come back only if something
  material changes.
- Checks for everyone, worked out locally: the Schengen 90/180-day rule and
  passport validity, from your travel details (nationalities, passport
  expiry; never passport numbers).
- Research agent (Plus, off until configured): Claude with web search looks
  up entry rules, documents, health and advisories for each upcoming country,
  with official sources, and writes shared place briefs (money, SIM, plugs,
  getting around, neighbourhoods, prices, and "on the side": co-working,
  studios, classes). Weekly, after a stay changes, or on request; a monthly
  budget per user and the cost of every run logged.
- Urgent items emailed straight away, the rest in a weekly digest.

**Claude connector (MCP)**

- A place given as a name is matched with care: towns before venues, the
  country or coordinates given with it (`country`, `lat`, `lng`), and places
  near the user's neighbouring stays. When the match is doubtful the answer
  carries `place_check` with what was found and what else it could be.
- A booking is found again by its reference and route, so a changed time
  updates it and the same email twice makes no draft. Bookings take who they
  are for, the parts of a journey on one ticket (`legs`), a free-cancellation
  deadline and refund; a trip's `travel_days` read a day's transport as one
  journey, with the wait between bookings and what overlaps.

- Connect Claude (or another MCP app) at `/mcp` with OAuth: it can read your
  plans and what others share with you, plan and change stays and events
  (with dry runs and undo), turn booking emails into drafts you confirm in
  the Drafts inbox, work with trips, and, with the separate money permission,
  bookings and expenses. It can also read your to-do list and place briefs
  and save findings and briefs it researched.
- It covers the rest of the app too: running a group trip (start one from a
  trip, edit the route, tasks and ideas, invite, manage members, hand over,
  leave or end it, share a booking, answer Vee's proposals, shared costs),
  decisions and their options, who follows you and what each person sees,
  What's on and meetups, the bucket list, travel history, tips, handoff
  boards, and ticking off to-do items. Anything other people see, and
  anything that can't be undone, has a dry run and is described to the
  assistant as needing your say-so first.

**Accounts, plans and your data**

- Sign-up is invite-only by default; `SIGNUP_MODE=open` lets anyone join
  (email confirmation, a spam trap, a short welcome).
- Free and Plus plans, sold through Paddle, when `BILLING_ENABLED` is set:
  Plus adds trips and money, the research agent and following more than 5
  people. The connector is on every plan (its money tools need Plus). With billing off everyone has everything; accounts made
  before billing, and staff, keep Plus for free.
- Export everything as JSON, or delete your account, from the profile.
- Terms, privacy, refunds and contact pages (drafts until reviewed).

## Next steps

The roadmap is in [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md#roadmap) and the
task list in [docs/NEXT_TASKS.md](docs/NEXT_TASKS.md). Built so far:
milestones A to G (A2 deploy and A6 uptime check are Josh's). Still to come:

- **Going live**: deploy, then the email domain, backups bucket, Paddle
  (sandbox, then live), the vagemo.com domain and a legal read-through.
- **The travel agent, continued**: flight price watching, official advisory
  and disaster feeds (e.g. GDACS), accommodation suggestions, quiet hours and
  per-trip opt-out.
- **Later**: a weekly newsletter for the free plan, CSV import, PWA, country
  count, a light journal and links to other travel apps; research into a
  reverse marketplace and a concierge that phones places for you; a gear
  exchange between travellers (planned, milestone U).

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

Needs Python 3.12+ and Node 22+.

```sh
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python manage.py migrate
python manage.py seed            # prints passwords for users josh and shantara
(cd frontend && npm ci && npm run build)   # the pages; once, and after front-end changes
python manage.py runserver
```

Open http://localhost:8000. While working on the front end, run
`npm run dev` in `frontend/` and start Django with
`VITE_DEV_SERVER=http://localhost:5173` for instant reloads. How the two
halves fit together is in `frontend/README.md`. `/admin/` works for josh (a superuser in the seed).

Tests and lint:

```sh
python manage.py test            # uses config.settings.test automatically
ruff check . && ruff format --check .
cd frontend && npm run typecheck && npm run lint && npm test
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

**Errors and logs**: set `SENTRY_DSN` in `.env` (a Django project at
sentry.io; the free plan is plenty) and every server error, failed
scheduled job, failed connector tool call and script error in a browser
becomes a Sentry issue, tagged with the deploy's commit and the user's id
only (see `config/sentry.py` for what is never sent). Without it, the same
errors still go to `DJANGO_ADMINS` by email. Everything else is one line per
event in `docker compose logs web`: changes (`create stay id=… user=…
channel=…`), connector calls (`mcp tool=… ms=…`), sign-ins, invites,
waiting-list entries and jobs, with ids and never names or places. Find
one person's activity with
`docker compose logs web --since 24h | grep "user=42"`. To test Sentry:
`docker compose exec web python manage.py shell -c "import logging; logging.getLogger('travel').error('Sentry test')"`.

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
step 10. The bucket list's research and "Ask for ideas" use the same switch
and budgets; the admin has per-person limits, and extra research can be sold
as a one-off pack.

**What's on**: events in the cities people will be in within
`EVENTS_HORIZON_DAYS` (120) are looked up by the same hourly `run_agent`, one
city and month per run (`EVENTS_PER_RUN`), at most `EVENTS_PER_MONTH` (150) a
calendar month, and again sooner as a stay gets near (`travel/whatson.py`).
Only the city and the month are sent. People also add events and host
meetups themselves; reports are in the admin under Happening reports.

**Business**: `/business/` (superusers) shows signups, activation, return
visits, paying accounts and research cost as counts; `python manage.py
business_report` keeps a row a week and emails the owner (cron, Mondays).
**Partner links**: set `AFFILIATE_LODGING_NAME` and `AFFILIATE_LODGING_URL`
(also `ACTIVITIES`, `INSURANCE`) to offer a link on stays that still need
booking. The address is an https template with `{city}`, `{country}`,
`{checkin}` and `{checkout}`, e.g.
`https://partner.example/search?q={city}&from={checkin}&to={checkout}&ref=YOUR_ID`.
Clicks go through `/go/` and are counted; unset, nothing is shown.

**Assistant** (`/assistant/`, Plus and Max; Plus has a lower cost per
question and shorter conversations): chats about your own plans, as many
conversations as you like, on their own page and in a dock at the bottom of
every other page that minimises to a bar. A stay or trip can be attached to
a question, and the page you are on is offered. The
model gets a short list of the connector's tools and runs them as the
signed-in person; it can add or change stays, events, bookings and expenses,
each with an Undo under the answer, and nothing that reaches other people.
It shares the research agent's switch, key and monthly budget
(`AGENT_ENABLED`, `ANTHROPIC_API_KEY`); its own settings start with
`ASSISTANT_`. See `travel/assistant.py`.

**Assistant in group trips**: anyone on a group trip who agreed to it can
call it in the feed with `@Vee`. It reads the shared plan and the recent
messages of members who agreed, never private plans. It adds tasks and
ideas at once (with Undo); changes to the route wait as proposals for a
member with the right role to approve. The organiser's monthly budget pays,
capped per trip (`ASSISTANT_TRIP_MONTHLY_USD`); the organiser can switch it
off. See `travel/group_assistant.py`.

**Guides** (`/guides/`): the traveller's travel style, counted from their
own past stays, events and bookings (no model, nothing stored), and a guide
for each coming stay's place and season: how the place works, that time of
year, history, customs, food, neighbourhoods, day trips and phrases, with
sources. A guide is about the place, so one is shared by everyone going
there in that season; writing one uses the asker's budget, and it is
written again after `GUIDE_DAYS`. See `travel/guides.py`.

**Research for undecided plans**: on a decision's page the traveller ticks
which priorities to research and the agent rates each open option on them,
with sources. Only the options' places and dates and the ticked priorities
are sent. A rating without a source is saved as unknown; the traveller's
own ratings are never changed. See `travel/decide_research.py`.

**Home Screen app**: the site has a manifest and a service worker (`/sw.js`),
so it can be added to a phone's Home Screen. The worker keeps one page for
offline, `/offline/` (next stays and bookings), and drops it at sign-out.
Notifications (web push) go out with the emails, with a switch per kind in
the profile; they are off until `VAPID_PUBLIC_KEY` and `VAPID_PRIVATE_KEY`
are set (`python manage.py push_keys` prints a pair). See `travel/push.py`.

**Handoff boards**: `/boards/` makes a board and a secret link (`/b/<secret>/`,
plain HTML, no scripts) for an outside agent such as a booking concierge; the
owner's assistant uses the connector's `list_boards`, `get_board`,
`add_board_card`, `comment_on_board_card` and `change_board_card`, and can
make a board or a fresh link with `create_board` and `replace_board_link`. Only the
link's hash is stored, it expires, and replacing it is one click. See
`travel/board.py` for the rules on clashing edits.

**Organisers**: `/provider/` lets a business list its events under its own
name, see how often each was shown and its link opened (counts, never who),
and pay to feature one (`PADDLE_PRICE_FEATURE`, a one-off Paddle price;
`transaction.completed` must be among the webhook's events). An organiser
asking for an event the research found goes to the back office first.

**Campaign tags**: a link with `?utm_source=…&utm_campaign=…`, to the
homepage or the app, is kept with the waiting-list entry or account it leads
to. `/business/` shows signups, first plans, follows and paying per source.

**Demand**: `/business/demand/` totals where travellers are heading by
country, month and city, leaving out any group under `INSIGHTS_MIN_GROUP`.
For your own use: the privacy policy says data isn't sold.

**Back office**: `/office/` is the approval queue for what agents propose
through the connector's `office` tools; only people who run the site see it.

How the business side runs with agents: [docs/OPERATIONS.md](docs/OPERATIONS.md).

```sh
25 * * * * cd /opt/travel && docker compose exec -T web python manage.py run_agent >> /var/log/travel-agent.log 2>&1
```

**Travel days**: on the Right now page, a user names people (a name and an
email, no account needed) who get a short email when a booked flight, train
or bus is due to leave and when the user says they've arrived. Each person is
asked once and gets nothing more until they say yes from the link; the same
link stops it. The user also gets an email the day before a stay starts.
Followers hear when someone they follow shows a city in another country, or
one near them (`travel/whereabouts.py`); each person can switch that off.
`send_travel_notes` sends what is due:

```sh
*/10 * * * * cd /opt/travel && docker compose exec -T web python manage.py send_travel_notes >> /var/log/travel-jobs.log 2>&1
```

**Two-factor login**: each user turns it on from their profile page
(authenticator app, with recovery codes).

**Logs**: `docker compose logs -f web caddy`.

## Notes

- No secrets in the repository: `.env` is git-ignored.
- Frontend libraries are vendored in `static/vendor/` (see its README), so the
  pages make no third-party requests; from the server there are place search (Photon) and daily exchange rates for budget totals
  (Frankfurter, ECB reference rates; only a date is sent, and each day is
  fetched once and kept). Set `GEOCODER_USER_AGENT` to include a contact, as
  Photon's fair-use terms ask. With `GEOAPIFY_API_KEY` set, place search uses
  Geoapify instead (free plan: 3,000 requests a day; `GEOAPIFY_DAILY_LIMIT`
  stops at 2,800), and the place picker shows "Powered by Geoapify". `FX_RATES_URL` points elsewhere if you
  self-host Frankfurter.
- Password reset needs SMTP settings in `.env`; without them emails go to the
  `web` log.

## Licence

Vagemo is proprietary: all rights reserved, not open source. See
[LICENSE](LICENSE). The fonts and the libraries it uses keep their own
licences.

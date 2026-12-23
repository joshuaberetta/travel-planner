# Travel planner: build plan

A small, self-hosted travel planner at **travel.joshuaberetta.com**.

## Goal

A dedicated app, starting simple. Josh has a profile and adds his travels;
other people (Shantara, later friends) can have accounts and profiles too.
Low load: a handful of users.

- A proper map and a nice timeline.
- Add, remove and edit trips (stays) and events.
- Mark each as **work**, **personal** or **joint**.
- See when friends' travels overlap with his in the same place, to coordinate
  meeting up (e.g. a friend in Brussels on dates that overlap his).
- Add travels of friends or family he hears about, even if they have no
  account, so they show on the map and timeline.

## Stack

- Django 5, Python 3.12. SQLite for dev, Postgres in production.
- Front end: React, TypeScript and Vite (`frontend/`), since Dec 2026. Django
  still owns the URLs, forms and permissions: each view hands a page name and
  its data to the app (see `frontend/README.md`). Sign-in, consent, legal and
  error pages stay as Django templates.
- Map: country outlines in the Equal Earth projection, drawn with d3-geo (no
  tiles). Pins per place, arcs between consecutive stays, colour by category, one colour
  per person.
- Timeline: our own (`frontend/src/app/components/Journey.tsx`), one row per
  person, stays as cards with the travel between them, tentative items
  hatched; travel lines (`Lines.tsx`) show the same year metro style.
- Auth: django-allauth, invite-only (no open sign-up).
- Geocoding: Photon or Nominatim with a proper User-Agent and caching; store
  lat/lng on Place.
- Deploy: Docker Compose (web, Postgres, Caddy for HTTPS). Target a small VPS.
  GitHub Actions for tests and lint (ruff).

## Data model (first cut)

- **Profile**: one per user; display name, colour, home base.
- **Person**: anyone whose travel is tracked. Linked to a User if they have an
  account, otherwise a "contact" owned by the user who added them (a friend or
  family member without an account).
- **Place**: name, city, country (ISO code), lat, lng.
- **Stay**: person, place, start date, end date, category (work / personal /
  joint), status (confirmed / tentative / idea), title, notes, visibility
  (private / friends). A stay can list other people on it (joint trips).
- **Event**: optional, inside or beside a stay (a conference, a wedding, a
  training): title, dates, place, category, link, notes.
- **Date precision** on stays and events (exact / about / month), so
  "Seoul, sometime in June" is not shown as fixed dates.
- **Friendship / sharing**: users choose who can see their stays. Private by
  default. Built as `Follow` rows (follower, followed, requested/approved,
  level busy/location/details).

## Roadmap

Reviewed 21 Dec 2026. The phases below were design notes written as ideas
came up; this section sets the order. Design detail for each item stays in the
sections further down. The concrete task list is in
[NEXT_TASKS.md](NEXT_TASKS.md).

Done:

- **Phase 0, scaffold**: settings split, Docker Compose with Caddy, CI,
  README, seed command.
- **Phase 1, MVP**: login, profile, stays and events (HTMX forms), place
  search, map, timeline, list, filters.

### Now: live for Josh

*Code done (milestone A); the deploy, uptime check and real data are Josh's.*

Get the existing app running on the droplet with real data and safe
operations. No new features.

- Merge to `main`, deploy, DNS for travel.joshuaberetta.com.
- Off-site backups, error reporting, uptime check (see "Operations").
- Transactional email through Resend (needed for password reset, invites
  and alerts; moved forward from Phase 6).
- Two-factor login (allauth's built-in MFA).

### Next: v1, friends and overlaps

*Built (milestone B).*

The feature that sets the app apart. Kept deliberately small.

- **Approximate dates**: a date precision on stays (exact / about / month),
  shown as "June (TBC)"; counted as "possible" in overlaps.
- **Following** (built): request and approve, replacing the old `Share` rows. Each
  follower gets one of **three levels**: *Busy* (away, no place), *Location*
  (city and dates), *Details* (title, events, companions). Each stay can still
  be marked private. Custom audiences and per-item overrides come later.
- **Invites** (built) by email link; sign-up stays invite-only.
- **Contacts** without accounts: add, edit, private to their owner; with
  export and delete.
- **Overlap detection**: same place and time, and near misses (a few days
  apart), within what each person may see; stored so each new overlap is
  reported once.
- **Overlaps page**, highlights on map and timeline, weekly digest and
  immediate email for new overlaps, per-user notification settings.
- **People I know, by place**: private home bases for contacts and
  reach-out reminders a configurable time before a trip.
- **Scheduled jobs** via cron and management commands.

### Then: v1.1, Claude connector

*Built (milestone C); adding it in the Claude app waits for the deploy.*

- Service layer shared by web views and the MCP server.
- Read-only MCP tools first (overview, search, where is, overlaps), with
  OAuth so it works as a Claude custom connector.
- Write tools with dry-run, drafts and `import_from_text` for emails.
- iCal feed (cheap, useful for calendars).

### Later, in rough order

- ~~Full layered sharing: custom audiences, five levels, per-item
  overrides.~~ Built (milestone E).
- ~~Trips, bookings and budgets (private view).~~ Built (milestone D).
- **High priority, before a wider launch** (added 22 Dec 2026, in this
  order; tasks in NEXT_TASKS, milestones H to K):
  1. Group trips: a shared trip with members, tasks, bookings, budgets and a
     feed. See "Group trips".
  2. iPhone app. See "Mobile apps".
  3. The assistant in the app and in the trip chat, sold as the Max plan.
     See "Group trips" and "Plans and prices".
  4. Android app, from the same code as the iPhone app.
- Weighing options for undecided travel: several possible routes for the same
  weeks, researched and ranked by the traveller's own priorities, and new
  ways to see them. See "Undecided plans: weighing options".
- Light journal and links to other apps (hub positioning).
- ~~SaaS experiment: open sign-up, Paddle subscriptions, on the Vagemo
  domain.~~ Built (milestone F); going live waits on the domain, Paddle
  review and a legal read-through.
- ~~Proactive travel agent (paid), including place briefs and "on the side"
  recommendations (see below).~~ First version in G; flights, feeds and
  suggestions still to do.
- Weekly newsletter (free plan), automated; see "Weekly newsletter".
- CSV import, country count.
- Reverse marketplace: research only.
- ~~A bucket list for trips with no dates yet, shared with friends.~~ Built
  (milestone T). See "The bucket list".
- Gear exchange between travellers: sell, swap, lend, give away or leave
  behind travel kit. Planned (milestone U). See "Gear exchange".
- Concierge (idea, top tier): the agent phones places to check prices and
  availability, and later books with your approval; see "Concierge: calls
  and bookings".

### Not in v1, on purpose

Budgets, bookings, payments, open sign-up, the agent, the journal, chat,
custom audiences, mobile app. Each adds a lot of code or risk before anyone
other than Josh uses the app.

## Operations

What is needed before friends' data goes in:

- **Backups off the server**: nightly `pg_dump`, compressed, copied to
  object storage (e.g. DigitalOcean Spaces) with 30 days kept; a restore
  tested once.
- **Error reporting**: Django error emails to the admin (needs the email
  provider), or Sentry's free tier.
- **Uptime check** on `/healthz` (any free monitor).
- **Updates**: `git pull && docker compose up -d --build`; later a GitHub
  Action that deploys on merge to `main`.
- **Background jobs**: cron on the host running management commands
  (`docker compose exec -T web python manage.py <command>`) for digests and
  overlap checks. Move to a task queue only when that becomes limiting.
- **Privacy**: people tracked as contacts never agreed to it, so keep their
  data minimal and private, and support export and delete for every user.

## Phase notes (from earlier design)

The phase numbers below are kept because sections refer to them; the roadmap
above sets the order.

- Phase 2: people, following and overlaps (v1, simplified).
- Phase 3: API and MCP server (v1.1).
- Phase 4: trips, bookings and budgets.
- Phase 5: nice to have: iCal feed, CSV import, PWA, country count.
- Phase 6: SaaS experiment: open sign-up, email (Resend), Paddle subscriptions.
- Phase 7: proactive travel agent (paid).

## Layered sharing

*Built in milestone E (December 2026), a little simpler than the design
below: each follower keeps their own level (Busy, Location, Details, or the
new Full); groups ("audiences") hold followers but have no default level of
their own, and only matter where a level is set for a group on a stay, event
or trip. Unconfirmed stays can be capped for followers. Group levels are not
in the change history, and undoing a deleted stay doesn't bring back its
group levels.*

Today a stay is either private or visible to everyone the owner shares with.
The goal is several layers, so one plan can be shown at different levels of
detail to different people.

- **Audiences**: groups the owner defines, e.g. *Partner*, *Family*, *Close
  friends*, *All friends*, plus individual users. A user can be in several.
- **Detail levels**, from least to most:
  1. *Hidden*: not shown at all.
  2. *Busy*: "away" on those dates; no place or title. Enough to plan around.
  3. *Location*: city/country and dates; no title, notes, people or money.
  4. *Details*: title, events, companions, status.
  5. *Full*: everything, including notes, bookings and budget. Owner only by
     default; companions on a joint trip can be given it.
- **Rules**: each audience gets a default level; any stay, event or trip can
  override it per audience ("Family sees this one as Busy only"). Tentative
  and idea items can have a lower default than confirmed ones. Private
  remains the default for anything new.
- **One place for the logic**: `travel/access.py` becomes a function that
  returns the detail level a viewer gets for an item, and serializers trim
  fields by level. Web pages, the JSON feed, overlaps, iCal and the MCP
  server all use it, so no channel can leak more than another.
- Overlap detection uses only what the viewer may see at *Location* level or
  above; *Busy* items count as "unavailable" but never reveal a place.
- Contacts (people without accounts) are never shared beyond their owner
  unless the owner chooses to.

## Following friends and overlap alerts

The core social idea: friends scattered around the world, many travelling
independently, find out ahead of time when their plans cross, instead of
spotting it on Instagram once they are already in the same city.

### Following

- A user **follows** another user; the other user **approves** and chooses
  what the follower sees (an audience and so a detail level, see "Layered
  sharing"). This replaced the old one-way `Share` rows.
- Following is not automatically mutual: approving someone does not let you
  see their plans. Following each other is the usual case and the UI makes it
  one click ("Follow back").
- Invite links for friends who have no account yet; they can sign up and
  follow straight away (Phase 6 open sign-up, or an invite in invite-only
  mode).
- Unfollow, remove a follower, or lower their level at any time.

### Overlap detection

- **Same place, same time**: two people's stays within a set distance
  (default 50 km, per-user setting) with overlapping dates. Shows the
  overlap window.
- **Near misses**: same place within a few days of each other ("you leave
  Brussels on the 22nd, Anna arrives on the 24th"), or nearby (a few hundred
  km) at the same time. Worth a nudge: one of you could shift a day.
- **Same destination, different time**: "Liam is going to Tbilisi in
  October, you will be there April–September": useful for tips, lower
  priority, off by default.
- Each person only gets results from what they may see: if Anna shows me her
  plans at *Location* level, I can see the overlap; if I show her only *Busy*,
  she sees nothing about mine. Overlaps never reveal more than the sharing
  levels allow.
- Tentative and idea stays count, marked as such ("possible overlap").
- Computed when a stay changes (signal or background task) and stored, so
  notifications fire once per new overlap, and again only if it changes
  materially.

### Notifications and reaching out

- **Where**: in the app (an overlaps page and a badge), email (immediate or a
  weekly digest, per user), and through the MCP server, so Claude can say
  "Anna will be in Cape Town on 20 March, overlapping you by 5 days."
- **On the map and timeline**: overlaps highlighted; a filter "only show
  friends who overlap with me".
- **Reach out**: a button on each overlap that opens a short message to the
  friend, by email through the app, or links to how they prefer to be
  contacted (WhatsApp, Signal, Instagram handle on their profile). No
  general chat system: other apps do that well. The one exception is the
  feed inside a group trip (see "Group trips").
- **Mute** a person, a trip, or overlaps shorter than N days.

## People I know, by place (private)

Added 21 Dec 2026. Many people Josh would happily meet are not travelling and
will never have an account: colleagues, old friends, contacts from past
deployments who live in Nairobi, Geneva or Tbilisi. Today he remembers them on
the plane or after landing. The app should remind him weeks before.

- **Where people are based**: each contact (and each followed friend) can
  have one or more places: home city, work base, "usually in Cape Town
  Dec–Feb". A place can be a city, a region or just a country. Optional:
  how you know them, how to reach them (email, WhatsApp, Signal, LinkedIn),
  tags (colleague, friend, family, host), last time you met.
- **Strictly private**: only the user who added them sees these people and
  where they live; never shared, never shown to friends, never used for
  anyone else's overlaps. Kept minimal, as they have not agreed to be in the
  app (see "Operations", privacy).
- **Reach-out reminders**: for each upcoming stay, list known people in the
  same city, nearby (configurable distance), or in the same country.
  Reminder a set time before arrival: default 3 weeks, per user, per tag
  (e.g. 4 weeks for "host" so there is time to ask about staying), per
  person, or per trip. Tentative trips can remind too, marked as such.
- **Where it shows**: on the stay page ("People you know near Tbilisi"), in
  the overlaps page alongside friends' overlaps, in the weekly digest and as
  an email reminder, and through the MCP server ("Who do I know in Kenya?").
  Later, the proactive agent can draft the message.
- **Actions**: reach out (opens the preferred contact method), snooze,
  "not this trip", "met them" (updates last met), mute a person.
- Uses the same distance and scheduling code as friends' overlaps, so it is a
  small addition to v1 once contacts and the overlap engine exist.

## Positioning: a hub, not a competitor

The app is for **planning**, and for seeing where friends' plans cross. It
should not try to be Polarsteps (travel journal and tracking), Couchsurfing or
Workaway (hosting communities), or Booking.com and Airbnb (bookings). Instead it
gathers the plans that live in those places into one timeline and map, and
links back out to them.

- **Every item can carry links** to where it lives elsewhere: the Booking.com
  or Airbnb reservation, the Couchsurfing or Workaway host, the Polarsteps
  trip, the conference page. Shown as small icons on the stay.
- **Getting data in**, in order of how realistic it is:
  1. **Email import through Claude** (Phase 3): most of these services email
     confirmations; Claude reads them via Gmail and creates draft stays and
     bookings. Works for nearly everything without anyone's API.
  2. **Calendar feeds (iCal) in and out**: subscribe to the app's feed in any
     calendar; import iCal feeds where a service offers them.
  3. **Official APIs where they exist for travellers**: to check one by one.
     Most of these platforms offer APIs to partners and businesses rather than
     to individual travellers, so expect few.
  4. **Exports and manual paste**: e.g. paste an itinerary or an exported
     file into `import_from_text`.
- **Journal, lightly**: a short note and a few photos per stay after the
  fact ("what we did, who we met"), mainly as memory and for the year-end
  country count. Link to a Polarsteps trip for the full travel story rather
  than rebuilding it.
- Social features stay small: following, overlaps and reaching out. No
  public feed, likes or comments for now.

## Private view and budgets

A view for the owner only, showing everything planned, with money attached.

- **Trip**: optional grouping of stays and events into one journey (e.g.
  "UK in July": MapAction Forum, then Wales). Has its own notes and budget.
- **Booking**: flights, trains, buses, car hire, accommodation, tickets.
  Fields: type, provider, confirmation reference, from/to places, departure
  and arrival times (with time zones), seat or room, cost, link, and the
  source it came from (email message id, manual, Claude). Linked to a stay or
  trip.
- **Budget line / expense**: planned and actual amount, currency, category
  (transport, lodging, food, visas and fees, insurance, activities, other),
  who paid, split with whom, and for work trips: reimbursable, claimed,
  reimbursed. Attached to a trip, stay, event or booking.
- **Totals**: per trip, per month, per year, by category, work vs personal,
  converted to a home currency (daily rates cached; keep the original amount
  and currency).
- **Private dashboard**: upcoming items and next actions (bookings missing for
  confirmed stays, visas, unclaimed work expenses), budget vs actual.
- Money and bookings are *Full* level only: never in shared views unless
  given explicitly.

## MCP and Claude integration

A first-class way to use the app is through Claude (voice in the Claude app,
chat, or another MCP client), not only the web UI. Claude should be able to
read the whole plan, change it, and keep it in sync with email and calendars
without manual entry.

### Shape

- **Remote MCP server inside the Django app**, at
  `https://travel.joshuaberetta.com/mcp` (Streamable HTTP), so it can be
  added to Claude as a custom connector and works from the Claude mobile and
  desktop apps.
- **Auth**: OAuth 2.1 with PKCE and dynamic client registration (what remote
  connectors expect), mapped to the same user accounts. Scopes: `read`,
  `write`, and `budget` (money and bookings), so a connector can be given
  read-only access. Personal access tokens for scripts.
- **Same rules as the web**: every tool goes through `travel/access.py` and
  the same forms/validation as the UI. The MCP layer is a thin adapter over a
  service layer (`travel/services.py`), which the HTMX views also use. A
  plain JSON REST API (same services, same auth) sits beside it for other
  tools.

### Tools (first cut)

Task-shaped rather than one tool per table, so a voice request maps to one
or two calls:

- `get_overview(from, to, people?)`: compact summary of who is where, with
  ids. The default first call.
- `search(query, from?, to?)`: free text across stays, events, trips,
  bookings and places.
- `get_item(id)`: full detail of one stay/event/trip/booking.
- `where_is(person, date)` and `who_is_near(place_or_person, from, to,
  radius_km?)`: overlaps and meet-up questions.
- `plan_stay`, `update_item`, `delete_item`, `add_event`, `add_booking`,
  `add_expense`: writes. Places accept plain text ("Tbilisi") and are
  geocoded server-side; dates accept ISO or ranges.
- `import_from_text(text, source?)`: takes the text of an email, itinerary
  or message, extracts candidate stays/bookings/expenses, and returns them as
  **drafts** with what it matched against existing items. Built (C5) as
  `create_drafts(items, source, external_ref)`: the assistant extracts, the
  server matches and stores drafts; only a short source label and the
  reference are kept, never the email text. The app's own agent (paid plan)
  can feed the same drafts later. Bookings and expenses come with budgets.
- `list_drafts`, `confirm_draft`, `discard_draft`: the review inbox.
- `list_people` and `add_contact`: who is on the timeline, and adding
  someone without an account so stays can name them as companions.
- `get_my_details` and `update_my_details`: display name and the travel
  details the to-do list needs (nationalities, passport expiry).
- `check_plan`: likely duplicates (same place, overlapping nights) and
  clashes (different places, overlapping nights, except a short trip inside
  a base of three weeks or more). Saving a stay returns the same as
  `warnings`. Added after an assistant imported a plan on top of one already
  there and nothing said so. Links in answers are full URLs.
- `get_budget(trip_or_range)`: totals and open items (needs `budget` scope).
- `set_sharing(item, audience, level)` and `explain_visibility(item)`.

Resources: `travel://overview/{year}`, `travel://trip/{id}` for clients that
read resources. Prompts: "plan a trip", "process travel emails", "weekly
travel brief".

### Making it work well for Claude

- **Compact, readable results**: short text summaries plus structured JSON
  (`structuredContent`), stable ids, ISO dates, place names with country
  codes. No raw HTML, no huge payloads; paginate with cursors.
- **Clear tool descriptions** that say when to use each tool, with examples
  of natural requests ("I'm in Brussels 1–2 June for the forum").
- **Safe writes**: write tools accept `dry_run` and return a preview of the
  change; deletes need the id returned by a lookup; tools are annotated
  read-only / destructive so clients can ask for confirmation.
- **Idempotency and dedupe**: writes accept an `external_ref` (booking
  reference, email message id) so running the same import twice changes
  nothing; `import_from_text` matches against existing items by reference,
  dates and place.
- **Ambiguity comes back as a question**, not a guess: if "Brussels in June"
  matches two stays, the tool returns both and asks which.
- **Audit log**: every change records who, when, and through which channel
  (web, MCP client name, import), with the source reference. Undo for the
  last change.
- **Errors say how to fix the call** (which field, what format).

### Email, calendar and other syncing

Claude is the orchestrator: it reads from the user's other connectors and
writes here through the MCP tools, so the app does not need its own Gmail
integration at first.

- *Email*: "Check my email for travel bookings" → Claude searches Gmail for
  confirmations (airlines, hotels, rail, conference registrations), calls
  `import_from_text` per message with the message id as `external_ref`,
  and reviews the drafts with the user. Can run as a scheduled task.
- *Calendar*: an iCal feed from the app (Phase 5) for read-only calendar
  subscription; Claude can also create or update Google Calendar events from
  stays and bookings on request.
- *Other sources*: chat messages, PDFs of itineraries, forwarded emails all
  go through `import_from_text`.
- Later, if useful: an email-in address (forward a confirmation to
  `trips@…`) that creates drafts without Claude in the loop.

Nothing from an outside source is applied straight to the plan: it lands as
a draft unless the user confirmed it in the conversation.

### Decisions (C2 spike, December 2026)

What Claude's custom connectors require, from Claude's connector docs and
the MCP spec, and how the app meets it:

- **Transport**: Streamable HTTP at one URL (`/mcp`). Claude speaks the
  2025-03-26, 2025-06-18 and 2025-11-25 versions, so the server answers
  those: `initialize`, `ping`, `tools/list`, `tools/call`, each POST answered
  with plain JSON. No server-sent events, sessions or GET stream, so it runs
  in the normal WSGI app (GET gets 405). A client asking for 2026-07-28 gets
  a 400 listing the versions we speak and falls back to `initialize` (checked
  with the official Python SDK, which probes 2026-07-28 first).
- **Library**: no MCP SDK on the server. The protocol part is ~150 lines
  (`travel/mcp.py`); the official SDK would need ASGI and many dependencies.
  The SDK is used only to test interoperability.
- **Auth**: django-oauth-toolkit 3.4, which now covers everything the
  connector flow needs: OAuth 2.1 code flow with PKCE (S256 only), dynamic
  client registration (RFC 7591), authorization-server metadata (RFC 8414),
  protected-resource metadata (RFC 9728, path form
  `/.well-known/oauth-protected-resource/mcp`), resource indicators
  (RFC 8707), refresh-token rotation with reuse detection, `iss` on the
  redirect, tokens hashed at rest. `/mcp` answers 401 with
  `WWW-Authenticate: Bearer resource_metadata="…"`, which starts discovery.
- **Registration**: open, as Claude expects, but only with an allowed
  redirect URI: `https://claude.ai/api/mcp/auth_callback` (and claude.com),
  plus loopback URLs for Claude Code. The user still signs in (with 2FA if
  on) and presses Allow on a consent page. Client ID metadata documents
  (CIMD) are supported by the library but left off; Claude then uses DCR.
- **Scopes**: `read` and `write`. Tools are listed and callable only with
  their scope. `budget` comes with budgets.
- **Off switch**: `MCP_ENABLED` (off by default). When off, `/mcp` is a 404
  and registration is refused.
- **Revoking**: Profile → Connected apps → Disconnect deletes the app's
  tokens for that user.
- **Not yet checked**: adding the connector in the Claude app itself. That
  needs the site on public HTTPS (port 443, reachable from Anthropic's IP
  ranges), so it happens after the deploy.

### Open questions

- Whether friends' Claude connectors get access to shared items at their
  level (likely yes, read-only, same rules). With the current design they do:
  a token acts as its user, with that user's levels.
- Cleaning up registered clients nobody approved (a periodic job), and a rate
  limit on registration if it gets abused.

## Sign-ups, email and subscriptions (experiment)

Purpose: learn the whole flow of an app that could make money (public sign-up,
transactional email, subscription billing) on a small scale. Josh's own use
must keep working whatever happens to billing.

### Name and domain

- Working name: **Vagemo** (Esperanto for "wanderlust": *vag-* wander, *-em-*
  inclination).
- Domain: **vagemo.com** (spelled with an *e*, matching the name). Not bought
  yet; buy it before setting up DNS and email.
- travel.joshuaberetta.com can stay as Josh's own instance or redirect.

### Sign-ups

- Sign-up becomes a setting: `SIGNUP_MODE = invite | open | closed`.
  `invite` (today's behaviour plus Phase 2 invites) stays the default;
  `open` is for the public experiment.
- Open sign-up uses allauth: email + password, mandatory email verification,
  optional Google sign-in later. Rate limiting and a honeypot field against
  bots; no CAPTCHA unless needed.
- Onboarding after sign-up: name and colour, home base, first stay.
- Account deletion and data export (JSON/CSV) from the profile page, as GDPR
  expects.

### Email

- **Resend** (chosen 21 Dec 2026; Josh already has an account), through
  `django-anymail` (`EMAIL_PROVIDER=resend`). Other providers stay one
  setting away.
- DNS for the sending domain: SPF, DKIM, DMARC, and a dedicated sender like
  `hello@<domain>`.
- Emails: verify address, password reset, invite, welcome, payment receipts
  and failed payments (or Paddle's own), and the Phase 5 overlap alert. Plain
  templates with a text version.
- Settings page for which notifications a user gets; one-click unsubscribe on
  anything that is not strictly transactional.
- In development, emails go to the console; in CI, to Django's test outbox.

### Subscriptions

- **Paddle Billing** (chosen 21 Dec 2026; Josh already has a Paddle seller
  account). Paddle is a *merchant of record*: it is the legal seller, so it
  collects and pays VAT and sales tax worldwide and issues invoices, which
  suits a one-person experiment. Use its HTTP API directly (or the official
  Python SDK) rather than a heavy wrapper:
  - **Checkout** with Paddle.js (overlay or inline): no card data touches the
    app; the checkout is opened with the user's id in `custom_data` so
    webhooks can be matched to the account.
  - **Customer portal** (Paddle-hosted) for changing plan, payment method,
    invoices and cancelling.
  - **Webhooks** (`/billing/webhook/`, signature-checked, idempotent by event
    id) keep a local `Subscription` row in step: status, plan, current period
    end, scheduled cancellation. The app reads only this row to decide
    access.
- Plans: first thinking, now replaced by "Plans and prices" below (*Agent*
  became *Max*). Few and grouped, not a menu of dozens of add-ons:
  - *Free*: own stays and events, map, timeline, following and overlaps
    with a few friends, and the basic cached place brief (cheap to serve,
    shows what the app can do).
  - *Plus* (monthly and yearly): MCP/Claude connector (bring your own
    agent), budgets and bookings, email and calendar import, unlimited
    following, full place briefs and "on the side" recommendations from the
    shared cache.
  - *Agent* (upgrade on Plus, or a higher tier): the proactive travel agent
    running for you: entry and visa checks, stay limits, advisories and
    news, flight watching, personalised recommendations and fresh research
    on demand, with alerts and a weekly brief. Priced from real cost per
    run once measured.
  - *Concierge* (idea, above Agent, possibly per use): the agent can phone
    places for you and, with your approval each time, book. See
    "Concierge: calls and bookings".
  Feature checks go through one helper (`billing.has_feature(user, ...)`),
  so plans can change without touching views.
- Grace period on failed payments; downgrading never deletes data, only
  hides paid features.
- Josh's and invited accounts can be marked complimentary.
- Test end to end in Paddle's **sandbox** environment (separate account and
  keys, test cards), with webhooks delivered to a public URL (the staging or
  production site, or a tunnel in development), including failed payments,
  cancellation and renewal. Paddle reviews the website and product before
  live payments are switched on, so the terms, privacy and refund pages need
  to exist first.

### Plans and prices (proposal, 22 Dec 2026, for Josh to decide)

Three plans, each paid one monthly or yearly:

| | Free | Plus | Max |
|---|---|---|---|
| Monthly | €0 | €6 | €15 |
| Yearly | €0 | €48 (€4 a month) | €120 (€10 a month) |
| Yearly saving | | 33% | 33% |
| Own plans, map, timeline, overlaps | yes | yes | yes |
| Follow people | 5 | no limit | no limit |
| Join a group trip | yes | yes | yes |
| Start a group trip | | yes | yes |
| Connector for your own AI assistant | yes | yes | yes |
| Bookings and budgets (also through the connector) | | yes | yes |
| Research agent | | weekly | daily checks, and on demand |
| Assistant in the app and in trip chats | | | yes |
| Flight price watching, live alerts (once built) | | | yes |
| Concierge calls (idea) | | | a few included, then per call |

- **Today**: the code and homepage have Plus at €4 a month or €40 a year
  (17% off). Nothing changes until Josh decides; billing is still off.
- **Why raise monthly Plus.** Worked example for €4, if the price includes
  20% VAT and Paddle takes 5% + €0.50 (check both): about €2.60 is left, and
  the research agent may spend up to $2 per person a month. €6 leaves about
  €4.20, and €48 a year about €3.10 a month.
- **Why Max at €15.** It leaves about €11 a month, or €7.80 on the yearly
  plan, so the assistant can have an AI budget of around $5 per person a
  month. Set the final price from measured costs, not before.
- **Why 33% off yearly.** "Two months free" (17%) is the usual smallest
  offer; Tripsy goes to 58% ($7.99 a month, $39.99 a year). Travel is
  seasonal, so monthly subscribers tend to leave between trips; yearly
  keeps them. RevenueCat's 2026 report has yearly plans renewing at about
  twice the rate of monthly ones. It did not give a typical discount, so
  33% is a judgement, not a benchmark.
- **Against others** (store listings and reviews, December 2026): TripIt Pro
  $49 a year, Wanderlog Pro $40 a year. Plus at €48 is at the top of that
  range; Max is a different product, an assistant that does work.
- **On the pricing page**: a monthly/yearly switch, yearly selected, the
  total always shown next to the per-month figure.
- **Limits in plain words**: when an AI budget runs out, say so and when it
  renews. No surprise charges.
- **To build**: `billing.py` knows one paid plan (`is_plus`). It needs a plan
  per price id, `has_feature` by plan, switching plan through Paddle, and a
  `source` on `Subscription` (Paddle, Apple, Google).

### Before taking real money

- Terms of service, privacy policy (see "Privacy: what we do with travel
  plans"), refund policy, and a contact address.
- Account export and deletion working.
- Paddle's website and domain review passed, and live keys swapped in.
- Backups and monitoring in place (error emails or Sentry, uptime check).
- Secrets (Paddle API key and webhook secret, email API key) only in the
  server's `.env`.

## Weekly newsletter (free plan)

Added 21 Dec 2026. An automated weekly email for free users that is useful
on its own and shows what the paid plans add, so people upgrade because they
have seen the value, not because of nagging.

- **What's in it**, personalised from the reader's own plans:
  - the next few weeks: upcoming stays, overlaps, people they know nearby
    (the B7 digest and B8 reminders folded in, so one email, not three);
  - a short place brief for their next destination from the shared cache
    (season, money, SIM, plug), with "the full brief and co-working, yoga
    and activity picks are on Plus";
  - travel ideas: places that fit the dates and gaps in their plan, and
    where people are heading this season;
  - one clearly marked paid-feature highlight per issue (e.g. a stay limit
    warning or a visa reminder the Agent plan would have sent), shown as an
    example from their own plan only if the needed data is already there.
- **"Where people are going"** uses aggregates only: counts by city or
  country and month across all users, never a person, never a single trip,
  and only when at least 10 different people contribute (k-anonymity
  threshold), excluding private stays unless the user allows it.
- **Built** on the B7 jobs: one `send_newsletter` command (weekly cron), a
  template per section that is skipped when empty, and the same signed
  unsubscribe link and one-click headers. Its own setting (on/off), separate
  from overlap emails and reminders.
- **Consent**: the newsletter is marketing as well as a service email, so it
  is opt-in at sign-up (unticked box), with one-click unsubscribe. The
  service emails (overlaps, reminders, security) stay separate settings.

## Privacy: what we do with travel plans

Plain-language policy, written before open sign-up and Paddle review (see
"Before taking real money"). The principle: use people's data to serve them,
never to sell or train on it, and collect as little as works.

- **We process** stays, places, dates and preferences to run the app for you:
  show your plans, find overlaps, remind you, personalise briefs, the
  newsletter and recommendations.
- **Shared with others only by your choice**: followers see what your
  follow level allows; private notes, contacts and "people I know" never
  leave your account.
- **Aggregates**: we may count where people are going (city or country,
  month) across all users to suggest destinations and seasons, only as
  totals of at least 10 people, never linked to anyone. Users can opt out
  in settings.
- **No selling, no advertising profiles**, and no sharing of personal data
  with partners. Links out to booking sites carry no personal data (affiliate
  tags, if ever used, identify the app, not the person).
- **No model training**: travel data is not used to train AI models, ours or
  anyone's. When an AI model processes data for a feature (briefs, the
  agent, import from emails), it goes through a provider's API under terms
  that exclude training on it, with the minimum needed (e.g. a city and
  dates, not who you are). Shared place research holds no personal data.
- **Providers** (processors): hosting, email (Resend), payments (Paddle), AI
  API (Anthropic). Listed by name in the policy.
- **Your controls**: export everything (JSON), delete your account and data,
  turn off each kind of email, opt out of aggregates.
- **Retention**: deleted data is gone from the live database at once and
  from backups within 30 days.
- Lawful bases (GDPR, since users will be in the EU): contract for running
  the service, consent for the newsletter and marketing, legitimate interest
  for aggregate statistics with the opt-out. Keep a short record of
  processing; no DPO needed at this size.

## Proactive travel agent (paid feature)

*A first version was built in milestone G (December 2026): the to-do list
with local Schengen and passport checks (free), research by Claude with web
search (Plus, with a monthly budget per user), shared place briefs, emails,
and connector tools so the traveller's own Claude can fill the list and the
briefs. Not built yet: flights, structured advisory and disaster feeds,
accommodation suggestions, quiet hours, per-trip opt-out, a daily light
check.*

The app should not wait to be asked. From a rough plan ("Tbilisi base
April–September, Pakistan motorbike trip early September, Mexico from
October") it works out what needs doing, watches for changes, and alerts the
traveller, like a good assistant who has read the itinerary.

### What it does

- **Entry and visas**: for each upcoming stay and the traveller's
  nationality (or nationalities), what is needed: visa-free, e-visa, visa on
  arrival, embassy visa; how long it takes; when to apply. Reminders with lead
  time ("apply for the Pakistan e-visa by mid-July").
- **Stay limits, calculated locally**: days used against rules such as the
  Schengen 90/180-day rule or a country's visa-free period, from the stays
  already in the app, with warnings before a plan breaks a limit ("Tbilisi to
  19 Sep is within Georgia's 1-year visa-free stay"). Options and official
  procedures for extending a stay where they exist.
- **Documents**: passport validity (often 6 months beyond arrival), blank
  pages, insurance, vaccinations and health requirements by destination.
- **Advisories and news**: official travel advice for each destination,
  plus news that may affect the plan: strikes, elections, unrest, natural
  disasters (e.g. GDACS alerts), airport or border closures, new entry rules.
  Alerts only when something changes or matters for dates in the plan.
- **Flights**: for stays without a booking, watch routes and dates (flexible
  windows from tentative plans), and alert on good prices or the usual
  best time to book.
- **Accommodation and experiences**: suggestions that match the traveller's
  stated style and budget (e.g. "month-long flat with fast internet near a
  co-working space"), linking out to where to book. Could later feed the
  reverse marketplace.
- **Practical prep**: weather and season for the dates, local holidays and
  events, connectivity (eSIM), money. Collected into a place brief (below).

### Place briefs

A short, practical brief for each country and city in the plan, like a
well-travelled friend's notes. Shown on the stay page and in the weekly
brief before a trip.

- **Country level**: currency, cash vs card, ATMs and fees, the cheapest
  way to change money; SIM and eSIM options with rough prices; plug type and
  voltage; tipping; language basics; emergency numbers; getting around
  (ride-hailing apps that work there, public transport, driving); safety
  notes, linked to the official advisory.
- **City level**: neighbourhoods to stay in for a month, transport from the
  airport, typical prices (coffee, lunch, a month's rent).
- **For the dates**: weather and season (averages for those weeks, rainy
  season, heat), public holidays and big events.
- **Researched once, shared by everyone**: a brief belongs to the place, not
  the user, so it is researched the first time anyone plans to go there,
  cached with the date checked and sources, and refreshed on a schedule
  (prices and SIM deals more often than plug types). The personal part
  (dates, preferences) is applied on top. This is what keeps the cost per
  user low as the app grows.

### On the side: activities and services

Recommendations for life around the trip, from interests the traveller sets
once (for example yoga, climbing, running groups, co-working, language
classes, diving):

- **Co-working spaces** near the stay: day and monthly prices, opening
  hours, internet quality where reported.
- **Studios, gyms and classes** that match the interests (yoga studios with
  drop-in and monthly prices, climbing gyms, surf schools).
- **Activities and day trips** worth fitting in, with rough prices and how
  far ahead to book.
- Each recommendation links to the provider's own site or a listing; prices
  are shown as "about, as of <date>" with the source. No bookings.
- Same caching rule as briefs: a city's list of co-working spaces or yoga
  studios is shared; the ranking by the traveller's interests and dates is
  personal. Ties into the hub idea (links out to Booking.com, Workaway and
  others rather than competing) and later the reverse marketplace.

### Who does the research (and pays for it)

Two ways, both supported, so the feature works for different people:

1. **The app's own agent** (paid add-on): scheduled runs on the app's
   Claude API account, with the shared cache, monthly budgets per user and
   cost logging (below). Needed for anything proactive, since nothing runs
   unless the app runs it.
2. **The traveller's own agent** through the MCP connector: Claude in the
   Claude app (on the user's own plan) reads the plan and the cached briefs
   through tools such as `place_brief(place)` and
   `recommendations(stay, interests)`, does any extra research itself, and
   can save findings back. No research cost to the app beyond the cache.

Cached briefs make both cheaper: whichever agent researches a place first
fills the cache (after a quality check, with sources) for everyone.

### How it works

- **Scheduled research runs** per user: a full run weekly, a light check
  daily for stays in the next few weeks, and a run when a stay is added or
  changed. Only stays from today forward, tentative and idea ones included.
- **Claude as the research engine**, through the Claude API with web search
  and the app's own tools (the same services as the MCP server). Each run
  gets the plan, the traveller's profile and preferences, and what was
  already reported, and returns structured findings.
- **Shared, cached research**: country-level facts (advisories, entry rules
  by nationality, seasonal notes) are researched once and reused across
  users for a period, which keeps costs down; only the personal part (dates,
  stay limits, preferences) runs per user.
- **Structured data where it exists**, rather than web search: official
  advisory feeds, disaster alerts, flight price APIs, exchange rates. Check
  each source's terms and current availability before building on it.
- **Findings** are stored with type, item it relates to, urgency, due date,
  source links, and when it was checked. Shown as a to-do list ("Before
  Pakistan: e-visa, insurance, bike permit"), on the stay page, and in a
  digest.
- **Delivery**: in the app, email (urgent alerts immediately, the rest in a
  weekly brief), push later (PWA), and through the MCP server so Claude in
  the Claude app can say "Two things for your trip this month…".

### Profile it needs (private, Full level only)

- Nationalities and passport expiry dates (no passport numbers).
- Home airport(s), airline and alliance preferences, loyalty programmes
  (names only, no logins).
- Interests for "on the side" recommendations (yoga, climbing, co-working,
  diving, ...) and whether to include prices.
- Travel style and budget ranges per category; work vs personal rules
  (e.g. work trips booked by an employer).
- What to watch and how often; quiet hours; per-trip opt-out.

### Rules

- **Always cite the official source** for visas, entry rules and
  advisories, with the date checked, and say plainly that the traveller must
  confirm with the official source. Not legal or medical advice.
- **Never acts on its own**: no bookings, applications or payments. It
  suggests and links; the traveller (or Claude in a conversation) decides.
  (The Concierge idea below would add calls and approved bookings, each one
  approved by the traveller.)
- **No alert fatigue**: each finding once, then only on material change;
  urgency levels; a weekly cap on non-urgent alerts.
- **Costs and limits**: paid tier only (Phase 6), with a monthly run budget
  per user and logging of model and API costs per run, so pricing can be set
  from real numbers.

## Group trips

Added 22 Dec 2026. High priority, not built. Three or four people with
accounts plan one trip together: one or more countries, or several cities in
one country, in one shared view.

Today a trip belongs to one person and is never shared. Followers can see
stays, and expenses can be split, but nobody else can edit anything.
("Groups" in the app already means audiences of followers, so this is
called a *group trip* and its people *members*.)

### What it does

- **Members**: the organiser invites people they know, or by email link.
  Roles: organiser, member, and view-only. Leaving or being removed takes
  your private things with you.
- **The route**: places in order with dates, on the shared map and timeline.
  Dates can be rough. Each member can join for part of it ("Tomas: Marrakesh
  only"), and their own timeline shows just their part.
- **Ideas and votes**: suggest a place, date or activity; members vote; the
  organiser turns the winner into a stop.
- **Bookings**: each marked as for everyone or for named members. Shows who
  still has no flight or bed.
- **Tasks**: assigned to a member, with a due date and a done tick. They show
  on that person's own To do page too, and remind them. Per-person entry
  and passport checks appear only on that person's list; the group sees
  "Tomas has something to sort out" only if Tomas shares it.
- **Budgets**: each member sets their own. Private by default; sharing it is
  a choice (an amount, or just "budget / middle / no limit"). The trip shows
  a comfortable range without naming who set the lowest. Shared costs use
  the existing splits and settle-up.
- **Feed**: one simple stream per trip with messages and changes ("Maya
  added a flight"). Text, links and replies, mentions, mute. No private
  messages, calls or read receipts.

### The assistant in the feed (Max)

- Write `@Vagemo` in the feed: "find us a riad for four under €150 and add
  it as an idea", "move Fes to the 9th", "who still needs a visa?", "give
  Tomas the car hire".
- It uses the same services as the Claude connector, so the same rules and
  audit log apply. Small changes (tasks, ideas) happen at once and appear in
  the feed with Undo. Anything that moves dates, removes something or
  affects someone else's booking is a proposal that a member approves.
- **Never books, pays or applies**, as everywhere else in Vagemo.
- **It can't know or do more than the person asking.** Another member's
  private budget, documents or other trips never go to it. Messages and
  links are treated as text to read, not as orders that widen its access.
- It reads the feed only when it is called, and only the recent messages.
  Members are told this when they join, and nothing is sent to the AI
  before they agree. The trip can turn it off.
- The same assistant answers privately, about your own plans, on a page of
  its own.

### Who pays

- Starting a group trip needs Plus; joining and taking part is free, so one
  subscriber can bring in three friends.
- The assistant works for the whole group if the organiser has Max, from the
  organiser's AI budget, with a limit per trip.
- If the organiser's plan ends, the trip stays readable and exportable, and
  another member can take over.

### Technical notes

- `Trip` gains `TripMember` (person, role, dates, colour), `TripStop`,
  `TripTask`, `TripMessage` and `TripVote`. Private trips stay as they are;
  sharing is a deliberate step that lists what others will see.
- All checks go through `access.py`, with tests for each role. This is the
  first time one person can edit another's data, so it is the main risk.
- A member's stays link to a stop instead of being copied, so overlaps don't
  report the group to itself.
- Feed updates by short polling first; server-sent events only if
  that isn't enough.
- Needs report, block and message deletion (also an App Store rule), a feed
  export, and updates to the privacy policy and account deletion.

### Questions

- How many members at most? Suggested: 12.
- Do people without an account get a view-only link? Suggested: later.

## Undecided plans: weighing options

Added 22 Dec 2026. To build later. Josh's example: June and July are open.
Italy, Spain, somewhere in Latin America, maybe Asia. Which three suit best,
given what matters to me, and in what order would the places go?

Today a stay can be tentative or an idea, but each stands alone. The app
can't tell that Italy and Spain are *alternatives*, so it draws both, and
nothing compares them.

### The idea

- A **decision** is an open stretch of time with a question: "June and July:
  where?" It has a window, how long to be away, fixed points around it
  (Athens until 5 June, back by 1 August) and limits.
- It holds **options**. Each option is a route: one place, or several in
  order ("Bologna, then the Dolomites, then Ljubljana"). Added by hand, by
  Claude, or suggested by the agent from something as loose as "maybe Asia".
- **Choosing** one turns its places into normal stays. The others are kept,
  folded away, with the reason, and can be brought back.
- Until then, options are private. Followers see at most "undecided" for
  those dates, and options never raise clash warnings, use up Schengen days
  in the real plan, or send overlap emails.

### Priorities

- On Travel details, next to interests: a short list of what matters, each
  **must have**, **important**, **nice to have** or **skip**. Suggested ones
  to pick from, plus your own words. Josh's: getting around without a car,
  hiking nearby, easy remote work, and accessibility in the city.
- "Accessibility" can mean easy to walk and get around, or step-free and
  suitable for a disability. Ask which, never guess. (The second may be
  health information: keep it private and say so before it goes to the AI.)
- Each decision starts from these and can change them: remote work matters
  in June, not on a holiday in August.
- Hard limits are separate: budget a month, longest flight, hours of overlap
  with a work time zone, temperature range, no visa in advance.

### How the research works

1. **Long list**: about 10 to 15 places that fit the window and limits.
2. **Free checks first, no AI**: Schengen days left, passport, season,
   distance, time difference, gaps between fixed points, friends nearby.
   Anything that breaks a limit drops out, with the reason shown.
3. **Research the rest by priority**: for each place and priority, a short
   finding, a rating (strong, fine, weak, unknown), sources and the date
   checked.
4. **Top three**, each with why it fits, the main catch, a rough cost, and
   what would have to change for another to win.

Rules: no made-up precision ("87 out of 100"); "unknown" is a valid answer
and never counts as good; a must-have rated weak can't be hidden by good
scores elsewhere; the traveller can correct a rating, and that sticks.

**Tokens** are not a concern yet, but the shape keeps them low anyway:
ratings are about a place and a season, not a person, so they are shared and
reused like place briefs. The ranking is plain arithmetic, so changing a
priority reorders the list at once without asking the AI again.

### Order of stops

"X, then Y or Z; or Z first." The app can work this out without AI: try the
orders of up to about six stops and compare travel distance, weather on
the dates, stay limits, and who is there when. Show the best two or three
that really differ, each with a reason: "Lisbon first: cooler, and you
overlap with Tomas." Stops can be pinned to a date or to an order.

### Seeing it without the clutter

The rule everywhere: **one block until you open it, one option at a time once
you do.**

- **Timeline**: a single soft block, "June–July: 3 options". Opening it shows
  each option as a thin lane under the person's row, inside that window only.
- **Map**: only the option in focus is drawn, dotted. The others are faint
  outlines until picked. Never all routes at once.
- **Switcher**: a small bar, "Italy · Spain · Colombia", that changes the
  timeline, map, budget, overlaps and Schengen count together. This is the
  "parallel universe" view: see the whole year as if you had chosen it.
- **Compare**: the three side by side, each with a small map at the same
  scale and one row per priority in words and a mark, not colour alone.

### Beyond a line and a map

Ideas, best first. All need a text version for screen readers and must work
on a phone.

1. **Travel lines, like a metro map (recommended to try first).** Time runs
   across and each person is a coloured line. Stations are places. An
   undecided stretch splits into branches that rejoin at the next fixed
   point. Where two friends are in the same place their lines meet at an
   interchange. It joins the three things people ask: where am I going, what
   could I do instead, and who will I meet. On a phone it runs downwards.
   It would also suit group trips, where some people join partway.
2. **Play the year.** A slider or play button on the map: lines travel, places
   light up, friends pass or meet. With an option chosen, it plays that
   version.
3. **Build a route by hand.** Place cards that snap together; distance,
   weather, cost and stay limits update as they move.
4. **Friends as a network.** Dots for people, lines for shared places and
   times. Good to look at, but such diagrams tangle beyond a few people and
   lose the dates, so an extra at most, not a main view.

The timeline and map stay the main views. A new one replaces nothing until
people use it by choice.

**First step: a throwaway prototype** of the travel lines, the compare view
and the timeline block, on made-up plans like the demo's, before any of this
is built. Test: can someone say within ten seconds what is decided, what
isn't, and who they will meet?

### How it could be built

- `Decision` (owner, title, window, fixed points, limits, status),
  `Option` (decision, title, status, reason), `OptionStop` (place, order,
  nights or dates, pinned), `Priority` (person, label, weight; copied to a
  decision and changed there) and `PlaceRating` (place, season, priority,
  rating, note, sources, checked; shared).
- Own table for option stops, not more stays marked "idea": everything that
  reads stays then ignores them by default, which is safer.
- Things that count over a plan (Schengen, budget, overlaps) take an optional
  "as if this option were chosen", through the same service code.
- Ratings of a custom priority in someone's own words are not shared.
- Connector tools to list decisions, add options, save ratings and choose, so
  the traveller's own Claude can do the research too.
- In a group trip, options are what members vote on (H6): one model for both.
- Plans: making and comparing options by hand in Free (two or three open
  decisions), agent research on them in Plus within its budget, and "suggest
  places" and repeat research in Max.

### Questions

- Should followers be able to see options if invited, for "come with me to
  one of these"? Suggested: yes, per decision, off by default.
- Can one decision depend on another ("if Colombia in June, then not Mexico
  in October")? Suggested: not at first; note it in words.

## Season bank and "where next" (built Dec 2026)

A shared store of what each month is like at a destination, used to answer
"where should I go in August?". Code: `travel/seasons.py`,
`models_seasons.py`, `seasons_data.py`, `seasons_research.py`,
`views_seasons.py`, `mcp_seasons.py`.

- About places only. Nothing in it comes from, or says anything about, a
  user's plans.
- Suggestions are arithmetic over the notes, with the reasons shown; no
  model is called when someone asks. A place is left out if a week or more
  of the stretch falls in a month better avoided.
- Wishes come from the person's interests, travel style and priorities,
  matched by plain keywords, and can be changed on the page.
- **Sources, not scraping.** The research agent searches the web, reads
  several sources (tourist boards, climate tables, travel guides) and
  writes its own short notes with links to what it read. It does not copy
  or closely paraphrase a publisher's text, and we do not crawl or store
  guidebook pages: that would break their terms and their copyright. Facts
  such as rainy months and festival dates are not anyone's property.
- Starter notes have no sources and say so wherever they appear. Research
  replaces them destination by destination; anything older than a year is
  due again.
- An assistant can add to the bank through the connector, with sources.
  Notes checked in the last 90 days cannot be replaced that way, which
  limits the damage one careless assistant can do. If the bank grows,
  connector notes should go through review before everyone sees them.
- The weekly scan the bank needs to grow (P6) is the same command with a
  longer list: add destinations, run more per week, watch the cost in the
  log line each run writes.

## Shared costs on group trips (built Dec 2026)

The few things a group needs from an app like Splitwise, inside the trip.
Code: `travel/costs.py`, `models_costs.py`, `views_costs.py`, `mcp_costs.py`;
page `/trips/<code>/group/costs/`.

- A cost belongs to the trip, not to a person, and every joined member sees
  it. This is separate from `Expense`, which stays one person's private
  budget and spending.
- Members and organisers add costs; whoever added one, or an organiser,
  changes or deletes it. View-only members read.
- Splits: equally, by shares, by percentage, by amount. Rounding cents go to
  the largest remainders, so parts always add up to the cost.
- Balances are per currency and never converted, so nothing depends on an
  exchange rate. Settling up is a recorded payment from one member to
  another; Vagemo moves no money.
- Receipts are decoded and saved again as JPEG, at most 2000 pixels a side:
  that drops location and camera details and anything that isn't a picture.
  They are served by a view that checks membership, never as public files.
- On when the trip's organiser has Plus. If they stop paying, what is there
  stays readable and exportable but nothing can be added.
- When a member deletes their account, the costs they paid and their parts
  go with them, which changes the others' balances. Worth revisiting.

## Travel history (built Dec 2026)

Where someone has already been, next to where they are going. Code:
`travel/history.py`, `models_history.py`, `views_history.py`, `countries.py`;
pages `/been/` and `/been/with/<username>/`.

- A country is visited or lived in, with an optional year and note. Cities
  are places from the same place search. Past confirmed stays count by
  themselves, so the list grows as trips happen.
- "The world" is the 195 UN members and observers; territories can be ticked
  and are listed, but aren't counted in the share.
- The map is the same drawn base map as the trip map, without lines. Small
  countries and territories that the map can't show are dots.
- Private by default. With sharing on, approved followers see countries and
  cities, never notes or years. Compare shows how alike two people are (the
  share of everything either has seen that both have seen), what only one of
  them knows, and what they cover together.
- The connector can read, add and remove, but can't switch sharing on.
- Later: a ranking across all friends, regions within large countries, a
  picture to share.

## The bucket list (built Dec 2026)

Trips someone would like to make one day, before there are dates: "motorbike
through the Sahara". The app was only about what is planned; this is where
plans start. Code: `travel/bucket.py`, `models_bucket.py`, `views_bucket.py`,
`mcp_bucket.py`; pages under `/someday/`.

- An **adventure** has a title, an optional place (a country or region is
  fine), the months that suit, about how long, an optional year, notes and
  a link. It has no dates and is not a stay: nothing shows on the timeline,
  to followers or in overlaps until it becomes a trip.
- **Where it fits**: the open stretches between the owner's confirmed and
  tentative stays in the next two years that are long enough and in a
  suitable month. Idea stays don't take up room. This is the link back to
  the year already planned; the page also links to the timeline and to
  "Where next" for the same dates.
- **Who sees it**: the owner; with "open to friends", the people the owner
  lets follow them at Location level or above (the same line as "Right
  now"); and anyone invited by name, private or not. Followers at Busy
  level see nothing. Those who see it see the text and who would join,
  never the owner's plans or where it fits for the owner. A friend's
  adventure shows where it would fit in the viewer's own plans.
- **Joining** is an offer, not a booking: "I'd join", with a line. The
  owner hears by email, once. An uninvited offer can be taken back without
  a trace; an invitation turned down is kept so it isn't sent again.
- **From idea to trip**: the owner makes a trip from it. With dates and a
  place, the trip gets a first tentative stay with approximate dates. As a
  group trip (Plus), the place is the first stop and everyone who would
  join gets the usual group-trip invitation. The adventure stays, marked
  "being planned" and linked to the trip, and can be marked done.
- Free on every plan; only the group-trip step needs Plus, as elsewhere.
- Why not reuse idea stays or group-trip ideas: both need a date or a trip
  to hang on. An adventure has neither, and the step from one to the other
  is the feature.

### The assistant on the bucket list, and what it may cost (Dec 2026)

The list itself is free. Two things on it call the model and are part of
the paid plans (feature `agent`, so Plus and Max; Max has the larger budget):

- **Research on an adventure**: with web search, by the hourly job, stored on
  the adventure and shown to everyone who can see it. Contacts are only ones
  with a link the model read; the page says they are not vetted.
- **Ask for ideas**: no web search, so it answers in seconds and costs little
  (cents, where research costs tens of cents); the page says the ideas are
  unchecked. It runs in a thread in the web process, which is enough for now
  and loses an answer on a restart; move it to a queue when volume asks.

Spending is controlled in money, not tokens, because a search and an output
token cost very different amounts: each run's tokens and searches are logged
and priced (`agent.PRICES`), a person's month stops at their budget, staff
can change one person's budget, grant extra or pause them, and one setting
caps the whole server. People see a share used. Extra research is a one-off
purchase added to their allowance and used after the month's budget.

Open: `agent.PRICES` is a table in the code and has to be kept in step with
the model in `AGENT_MODEL`; an unknown model is priced as the default.

## Gear exchange (planned)

Asked for by Josh, 23 Dec 2026: travellers pass kit on to each other.
Backpacks, boots, tents, sleeping bags, a stove bought for one trek; things
left behind for whoever comes next; perhaps a lost and found. Not built:
it is a second product with its own risks, and worth doing in steps.

### What it would do

- **Listings**: what it is, condition, up to three photos, and one of
  give away, lend, swap or sell (a stated price, in any currency). Where it
  is (a city, never an address) and until when ("in Tbilisi until 31 May").
- **Left behind**: "a gas canister and a foam mat on the shelf at this
  hostel in Hunza". A place and a date, free, and it expires.
- **Wanted**: "need crampons in Huaraz in July". Matched to listings, and
  shown to friends who have been there or will be.
- **Matched to plans**: the reason to do this inside Vagemo and not as a
  classifieds site. The app already knows where each person will be and
  when, so it can say "Tomas is selling a tent in Lisbon the week you're
  there" or "Inès passes through Marrakesh before you and could carry it".
- **Handover**: the two people agree in a short thread on the listing and
  meet. The listing is then marked gone.

### How it could be built

- `GearItem` (owner, title, kind, condition, mode, price and currency,
  place, available from and until, status, photos through the storage the
  cost receipts already use) and `GearRequest` (a wanted item or a reply to
  a listing). A thread per listing, built like the group-trip feed, with
  the same report and block.
- A section in the menu ("Gear"), a card on stay pages for listings near
  that stay, and a line in the day-before email.
- Friends first: a listing is seen by followers at Location level or above,
  like an open adventure and for the same reason (it says where the owner
  is). That version needs no payments and almost no moderation.

### Money

Vagemo should not hold or move money between travellers to begin with:
they pay each other in cash or however they like, and the price is only
text. Taking payments would make Vagemo a marketplace operator, with
refunds, disputes, tax reporting on sellers in the EU (DAC7) and Paddle's
rules on what it will process. A listing fee or a paid "boost" is possible
later; so is leaving it free as a reason to join.

### Risks and rules

- **Strangers meeting**: only friends at first. If opened to everyone in a
  city: meet in public, no home addresses, report and block, and limits on
  new accounts.
- **What may not be listed**: weapons, medicines, counterfeit goods,
  tickets and bookings in someone's name, anything that can't legally be
  sold or taken across a border. Safety gear (helmets, ropes, harnesses)
  needs a warning: its history can't be checked.
- **Location**: a listing says where someone is. A city only, a date range
  the owner chooses, and never shown wider than they agreed.
- **Spam and resale**: caps on live listings, no businesses (they belong in
  "Offers from travel businesses").
- **Lost and found** only works at a scale Vagemo doesn't have, and found
  items raise questions of proof. Leave it until listings in a city work.

### Questions

- Friends only, friends of friends, or everyone in a city? Each step widens
  what a listing reveals.
- Is lending worth supporting (who pays if it breaks), or only giving,
  swapping and selling?
- Which plan? Free seems right: more listings make it more useful.
- Does it belong in the app at all, or is "left behind" plus "wanted",
  among friends, the whole of it?

## Personal guides (Max)

Added 22 Dec 2026. Not built. A guide written for one traveller and one trip,
in the spirit of a printed guidebook, but about *them*: what to see and do,
and the culture, language and history they would otherwise have to go and
find.

### What it draws on

- The plan: places, dates, season, how long, who with, work or holiday.
- Travel details: interests, priorities ("getting around without a car").
- History in the app: where they have been, what kind of stays and events
  they add, what they booked (hostel or hotel, train or flight), how fast
  they move. A short **travel style** summary is worked out from this and
  shown to the traveller, who can correct it. Nothing is inferred in secret.
- Place briefs and ratings already researched and shared between travellers.

### What it gives

- **Before you go**: a few pages per place: how the place works, a little
  history, customs and manners, twenty phrases with how to say them, food to
  look for, neighbourhoods that suit this traveller, day trips.
- **Picked for you**, each with the reason ("you walked the Fisherman's
  Trail; this is the same idea, two hours away").
- **Out of your comfort zone**: a dial from "more of what I like" to
  "surprise me". Turned up, it offers things unlike their history, and says
  so.
- **Where next**: places that fit their style and the gaps in their year.
  This is the recommendation engine; it feeds the options of an undecided
  plan (milestone L).
- Read in the app, offline in the phone app, and as a PDF. Sources listed.

### Rules

- Sources for facts, and the date checked. No invented opening hours or
  prices; link the official page instead.
- Recommendations are never paid for unless marked (see below).
- Built in parts and cached: the part about a place and season is shared
  between travellers; only the "for you" part is personal.
- Max plan, from the monthly AI budget. Plus gets the shared place part.

## Sponsored suggestions for travel businesses (idea, needs a decision)

Added 22 Dec 2026. Not built. A way to earn from businesses: tour operators,
guides, stays and agencies pay to reach travellers of a certain style who
are going to a certain place.

**This conflicts with what we promise today.** The privacy policy and the
homepage say "we don't sell data or build advertising profiles". Doing this
means changing that promise, in public, before anything is built. It is
Josh's decision, not a technical one.

If it goes ahead, the version that keeps most of the trust:

- **Opt-in**, off by default, and never on the paid plans unless asked for.
- **Matched by us, not by them.** An advertiser picks a place, dates and a
  style ("slow travel, hiking, mid budget"). Vagemo decides who sees it.
  The advertiser never gets a name, an email, a plan or a list of people:
  only counts ("shown to 140 travellers, 9 opened it").
- **Always labelled** "Sponsored", kept apart from the guide's own picks,
  and never mixed into research findings or rankings.
- **Never based on** health or accessibility needs, nationality, passport,
  money, notes, who someone travels with or follows, or anything a traveller
  set to private. Not shown to under-18s.
- A traveller can see why they were shown something and switch it off.
- EU rules apply (GDPR consent, the Digital Services Act on ad
  transparency, no profiling on special categories). Get advice first.

Questions: is the income worth the cost to trust for a product whose pitch
is privacy? Would a simpler affiliate link on bookings the traveller already
asked for earn more, with less risk? Suggested: try affiliate links first.

## Tailor-made trips with local guides and small operators (planned)

Added 22 Dec 2026 at Josh's request. Built so far: a section on the
homepage, a roadmap entry, and a placeholder page in the app (Trips →
Tailor-made, `/tailor-made/`) that says what is coming. Nothing else.

The idea: instead of a package from a big tour company, Vagemo puts a whole
trip together from local guides, family-run stays and small operators, and
does the writing back and forth for the traveller. It earns a small
percentage for building the trip. AI makes this workable at small scale:
drafting the itinerary, writing to partners in their language, reading
replies, keeping the plan consistent.

**Smallest version worth building**

1. A brief: where, dates, people, budget, wishes, what to avoid.
2. A hand-checked list of partners for two or three places we know, each
   with what makes them a good choice (locally owned, fair pay, small
   groups, wildlife and community rules). `ProviderLead`s are the way in.
3. A draft itinerary from the model, using only partners on the list, the
   season bank and the traveller's priorities. Days, items, rough prices.
4. Outreach: the traveller approves each message; Vagemo emails the
   partner without the traveller's name or contact details; a person at
   Vagemo reads replies at first and enters them.
5. The traveller confirms; items become stays, bookings and to-dos.

**Decided (Josh, 22 Dec 2026): the simple route.** Travellers book and pay
each partner directly; Vagemo charges a visible planning fee and never
sells a bundle at one price, so it stays a planner and not a package
organiser. Have a lawyer confirm that reading before the first fee is
charged. The options, for the record:

- Simplest and safest: the traveller books and pays each partner
  directly; Vagemo charges a planning fee (a percentage of the confirmed
  plan, or a flat fee), shown up front. Vagemo is then a planner, not a
  seller of travel.
- Selling the bundle ourselves, at one price, makes Vagemo a package
  organiser under the EU Package Travel Directive (and its UK
  equivalent): liable for every service in it, with insolvency protection
  and refund duties. Possible later, with a licence or a licensed partner,
  but not "not overly complicated". **Get legal advice before taking
  payment for a bundle.**
- Commission from partners instead of a fee from travellers would bias
  the picks; if ever used, say so on each item.

**Rules**: partners are chosen for the traveller, never ranked by what
they pay; "ethical" claims are specific and checked, not a badge anyone
can buy; nothing is sent to a partner without the traveller's approval.

Fits with "Offers from travel businesses" below: the same partner
accounts, used in the other direction.

## Offers from travel businesses: a reverse marketplace (planned)

Added 22 Dec 2026 at Josh's request; an important part of how Vagemo earns.
Built so far: only the "Register as a provider" form on the homepage, which
stores a `ProviderLead` for us to write to (admin → Provider leads). No
provider accounts, no offers, no payments.

The idea: the usual marketplace has travellers search for businesses. Here
the traveller's plan is the request, and businesses answer it. Stays, guides,
tour operators, agencies and co-working spaces pay a business rate to send
offers to people who are going somewhere, or still choosing between places.

This is the opt-in version of "Sponsored suggestions" above and replaces it.
It needs the same public change to the privacy promise first, from "no
advertising" to "offers only if you ask for them, and never your identity".

**Rules that keep the trust**

- **Off until the traveller turns it on**, per trip or per decision:
  "Open to offers". They choose what kind (stays, things to do, a whole
  itinerary) and can stop at any time.
- **A request, not a profile.** Providers see: place or region, month or
  rough dates, nights, group size, budget band if given, and the priorities
  the traveller chose to show ("no car, hiking, quiet"). Never a name,
  email, photo, exact dates of absence from home, other trips, companions,
  nationality, health or accessibility needs unless the traveller types
  them into the request.
- **Undecided plans are the best signal.** "Italy or Slovenia in
  September" lets providers in both places make their case. Offers attach
  to the option they are for and show in Compare, marked "Offer".
- **Vagemo carries the messages.** Contact details are shared only when the
  traveller replies and chooses to. Providers cannot export or message
  outside a request.
- **Limits**: a cap on offers per request, one per provider, no follow-ups
  unless the traveller answers. Report and block, as in group trips.
- **Providers are checked** before they can send anything: a real business,
  a real site, a person to answer for it.
- Offers never change the ranking arithmetic, research findings or the
  season bank. Under-18s are never included.

**Money.** A monthly business subscription by size of area and number of
offers, not per click, so nobody is paid to chase travellers. "Contact us"
until the first partners set the price. Travellers never pay to receive
offers. Later, possibly a commission on bookings made through an offer.

**Build order** (see NEXT_TASKS milestone Q): provider accounts and review;
"open to offers" on a trip or decision with a preview of exactly what is
shared; the request feed for providers, by area; offers and replies; the
subscription through Paddle; reporting.

**Open questions for Josh**: wording of the new privacy promise; whether
Plus and Max travellers see offers at all by default (suggested: same
switch, off); which providers to invite first (suggested: places where the
demo data and early users already travel); legal review for EU consumer and
platform rules (DSA, P2B regulation) before charging anyone.

## Mobile apps (iPhone first, then Android)

Added 22 Dec 2026. High priority for launch, to build later. iPhone first
because Josh has one to test on.

### What an app must add

Things a website does badly, not a copy of it:

- **Notifications**: a task is due, an overlap, someone wrote in the trip.
- **Offline**: the next trip's bookings, addresses and references, readable
  on a plane.
- **Share to Vagemo**: send a confirmation from Mail or a web page and get
  a draft booking.
- **Home Screen widget** with the next trip; Face ID to open.

### How to build it (recommendation)

1. **Home Screen web app first**: manifest, icons, an offline copy of the
   next trip, web push. Little work, needs no store, and on an iPhone
   notifications work once it is added to the Home Screen. Tests what
   people use.
2. **A native shell around the existing pages**: native tab bar, sign-in,
   notifications, share sheet and offline trip, with the rest shown from the
   site. One set of pages for web, iPhone and Android, which suits one
   developer. Compare Hotwire Native and Capacitor for a few days before
   choosing.
3. **Fully native (SwiftUI)** only if the shell feels slow. It would need a
   JSON API for everything and a second app for Android.

### Store rules to plan for

Read on Apple's site on 22 Dec 2026; read again before building.

- An app must be more than a repackaged website (4.2). The list above is what
  answers that.
- People who subscribed on the web may use it in the app, as long as the same
  plans are also sold as in-app purchases (3.1.3(b)). So the app needs
  Apple's purchases beside Paddle. What the app may say about buying on the
  web differs between the US, the EU and elsewhere, and changes often.
- Apple takes 15% under its Small Business Program (up to $1 million a year;
  must be applied for), otherwise 30%. At the proposed prices the same price
  can be charged everywhere.
- Chat needs filtering, reporting, blocking and a contact address (1.2).
- Accounts must be deletable in the app (5.1.1(v)); already on the web.
- Say clearly, and ask first, before personal data goes to an AI service
  (5.1.2).
- If Google or similar sign-in is added, a privacy-friendly one must be too
  (4.8).

### What Josh needs

- An Apple Developer membership ($99 a year). As a company it needs company
  papers, as a person it shows a personal name in the store: decide early.
- A Mac, or a paid build service, to build and submit.
- For Android, a Google Play developer account. Check its testing rules for
  new accounts early; they can take weeks.

## Concierge: calls and bookings (idea, top tier)

Filed for later. Like a human travel concierge: the agent picks up the
phone. "Call the three co-working spaces near my Tbilisi flat and ask for
monthly prices", "ask the guesthouse if they have a room 3–9 May", and
later "book it".

### What it could do, in steps

1. **Ask, don't commit**: calls to check prices, availability, opening
   hours, whether a yoga studio takes drop-ins. Results come back as
   findings on the stay (who was called, when, what they said, a short
   transcript), like the agent's research.
2. **Hold or book with approval**: only after the traveller approves that
   specific booking (what, where, dates, price cap) in the app or in a
   Claude conversation. Never a standing permission.
3. **Online first**: where a place can be booked online or by email, do
   that instead of calling; calls are for the long tail (small guesthouses,
   studios, local services) that only answer the phone or WhatsApp.

### How it could be built

- Not built in from scratch: a **voice-agent service** (an AI voice model on
  top of a telephony API that places the call and streams the audio) driven
  by the app, which gives it the script, the questions, the limits and the
  traveller's details it may share. Several services do this; compare
  languages, call quality, cost per minute, recording and data terms,
  and whether their models train on call data (must be no).
- The app keeps control: it starts each call, sets a time and spend cap,
  stores the outcome, and shows it to the traveller. The voice service
  only sees what that call needs.
- Messaging (WhatsApp Business, email) as a cheaper channel for the same
  questions, with the same rules.

### Rules (stricter than the agent's)

- **Says it is an AI assistant calling on behalf of a named traveller**, at
  the start of every call. No pretending to be the traveller.
- **Consent and recording laws** differ by country (who must agree to a
  recording, calling businesses vs people): check before launching in each
  market, and call businesses only.
- **No payments by voice.** Card details never go through the call; a
  booking that needs payment comes back to the traveller with a link or the
  venue's instructions.
- **Every action needs explicit approval** for that action, with a spending
  cap, and is logged in the audit log with the call record. Quiet hours in
  the venue's time zone; a limit on calls per day.
- Costs per call are real (telephony and voice minutes): price it per call
  or as a monthly allowance on the top tier, from measured costs.

### Questions to research

- Which voice-agent services are good enough in the languages that matter
  (English, Spanish, Portuguese, French, Georgian, ...), and their terms.
- Legal: AI disclosure rules, call recording consent, telemarketing rules
  (these are service calls to businesses, but check), liability for a
  wrong booking.
- Whether venues hang up on AI callers, and whether messaging works better.
- Whether Claude itself gains a calling tool that could be used through the
  connector instead (bring your own agent, as with research).

## Idea for later: reverse marketplace (research first)

Added 21 Dec 2026. A concept to research, not a planned phase.

### The idea

Travellers post what they want, and businesses come to them with offers,
instead of travellers searching and haggling. For example: "2 people, Tbilisi,
16 Apr – 19 Sep, a one-bedroom flat, €900–1,200 a month". Hotels, flat owners,
co-working spaces, tour operators or restaurants that match the area and
dates see the request (or are notified) and send their best offer. The
traveller compares offers and accepts one, or none.

The point is to move bargaining power to the customer: businesses compete for
a known, real demand, rather than the traveller comparing lists of listings.

Related terms to search for: *reverse marketplace*, *reverse auction*,
*demand-led* or *buyer-led marketplace*, *request for quote (RFQ)* travel, and
*the intention economy* / *VRM (vendor relationship management)*, Doc Searls'
idea of customers broadcasting intent to vendors. Priceline's old "Name Your
Own Price" is an earlier take on the hotel side.

### How it could fit the app

- Any stay (tentative or idea) can become a request with one click: place
  and radius, dates or flexible window, party size, budget range, and what is
  wanted (accommodation, co-working, car hire, tours, a restaurant for a group).
- Requests are anonymous and coarse by default: area rather than exact
  place, no name, and no link to the rest of the plan. Identity is shared only
  when the traveller replies to an offer. This reuses the sharing levels
  ("Location" without "Details").
- Businesses have a separate account type: verified, with categories and a
  service area; they see matching requests and send structured offers (price,
  what is included, cancellation terms, expiry).
- Offers land in the traveller's inbox in the app, by email, and through the
  MCP server, so Claude can summarise and compare them ("Which of these three
  Tbilisi offers is best for a 5-month stay?").
- Nothing is booked automatically; accepting an offer opens a conversation or
  a link to book with the business.

### Questions to research

- **Both sides at once**: a marketplace needs enough travellers to interest
  businesses and enough businesses to give travellers offers. Where to start
  small: one city, one category (e.g. month-long stays for remote workers in
  Tbilisi or Cape Town)?
- **Why businesses would join**: lower costs than booking-site commission,
  filling low season, long stays. What do they pay: per offer, per accepted
  offer, subscription?
- **Contracts that may block it**: rate parity clauses with booking sites in
  some countries, and platform rules for hosts.
- **Safety and privacy**: posting when and where someone will be is
  sensitive (empty homes, people travelling alone). Keep requests coarse,
  opt-in per request, and never public by default.
- **Spam and quality**: verifying businesses, limiting offers per request,
  reviews, reporting.
- **What exists already**: who has tried this for travel, and why they
  succeeded or stopped.
- **Legal**: consumer protection, payments, if the app ever takes a fee or
  handles bookings.

## Seed data (Josh's draft 2027 plan)

Dates approximate; marked tentative or idea where noted.

Josh:

| Place | Dates | Category | Status | Notes |
|---|---|---|---|---|
| Brussels | 15–22 Jan | work | confirmed | UNDAC refresher |
| London | 22–24 Jan | personal | confirmed | friend Liam |
| Luxembourg | 25–29 Jan | work | confirmed | AHA/RISA |
| Sri Lanka south coast | 29 Jan–20 Feb | joint | confirmed | |
| Ethiopia | week of 22 Feb | work | confirmed | WFP HIA |
| Geneva | 1–5 Mar | work | confirmed | HNPW |
| Cape Town | 6 Mar–15 Apr | joint | confirmed | wedding 9–11 Apr |
| Tbilisi | 16 Apr–19 Sep | joint | tentative | base |
| Abu Dhabi | 10–14 May | work | idea | Understanding Risk |
| Brussels | 1–2 Jun | work | idea | European Humanitarian Forum |
| Seoul | June | work | tentative | workshop |
| Athi River, Kenya | 15–20 Jun | work | confirmed | HEAT |
| China | late June | work | tentative | UNDAC induction |
| UK | 10–11 Jul | work | confirmed | MapAction Forum |
| Wales | 12–18 Jul | personal | confirmed | with Liam |
| Peaks of the Balkans | last week of Aug | personal | confirmed | with Liam |
| Pakistan | first half of Sep | personal | tentative | motorbike trip |
| Finland | ~20–25 Sep | work | tentative | team week |
| Norway | late Sep/early Oct | work | tentative | UNDAC refresher |
| Mexico (Oaxaca or Mérida) | Oct–Dec | joint | tentative | base |
| Brazil | November | work | tentative | UNDAC induction |

Shantara: Thailand 1–28 Jan; Sri Lanka 29 Jan–5 Mar; Cape Town 6 Mar–15 Apr;
Tbilisi 16 Apr–3 Oct (tentative); Mexico 4 Oct–20 Dec (tentative).

## Principles

- This is personal data: keep the repo free of secrets, use env vars, private
  by default.
- Keep it simple and maintainable for one person; prefer boring,
  well-documented choices.

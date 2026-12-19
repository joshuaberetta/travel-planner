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
- Server-rendered templates + HTMX + Alpine.js. No SPA.
- Map: MapLibre GL JS with a free, keyless vector style (OpenFreeMap). Pins
  per stay, lines between consecutive stays, colour by category, one colour
  per person.
- Timeline: vis-timeline, one row (group) per person, items coloured by
  category, tentative items hatched or faded.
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
- **Friendship / sharing**: users choose who can see their stays. Private by
  default.

## Overlaps

A query and a page: for a person, list other people whose stays share a city
(or lie within a set distance, default 50 km) on overlapping dates, with the
overlap window. Highlight overlaps on the timeline and the map. Show only stays
the viewer may see.

## Phases

0. **Scaffold**: Django project, settings split (dev/prod via env vars),
   Dockerfile, docker-compose with Caddy, CI, README with local run and deploy
   steps. Seed command.
1. **MVP**: login, profile, CRUD for stays and events (HTMX forms), place
   search with geocoding, map page, timeline page, filters (person, category,
   status, date range), list view.
2. **People**: contacts without accounts, invites for friends, sharing
   settings, overlaps page and highlights.
3. **Nice to have**: iCal feed of stays, CSV import, email when a new overlap
   appears, mobile-friendly PWA, country count (new countries per year).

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

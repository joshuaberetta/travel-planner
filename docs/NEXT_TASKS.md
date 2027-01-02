# Next build tasks

Ordered. Each task is small enough for one session and ends with tests
passing and CI green. See the roadmap in [BUILD_PLAN.md](BUILD_PLAN.md).

## Milestone A: live for the owner

Mostly setup; little new code.

- [x] **A1. Merge to `main`.** Open a pull request from
  `claude/great-brahmagupta-9y9wns`, review, merge.
- [ ] **A2. Deploy** (The owner, or Claude through Remote Control): droplet, DNS
  `A` record for app.vagemo.com, firewall, Docker, `.env`,
  `docker compose up -d --build`, `createsuperuser`. Steps in the README.
- [x] **A3. Email provider** (code done; Resend chosen: The owner adds the domain, DNS records and API key). Pick one (Postmark, Amazon SES or Resend), add
  `django-anymail`, SPF/DKIM/DMARC records for the sending domain, settings
  from env. Test: password reset email arrives. Set `ADMINS` so server errors
  are emailed.
- [x] **A4. Off-site backups** (scripts done and restore tested; the owner creates the bucket and cron entry). `deploy/backup.sh`: `pg_dump` → gzip →
  upload to object storage (e.g. DigitalOcean Spaces), keep 30 days; cron
  entry in the README; restore tested once into a local database.
- [x] **A5. Two-factor login.** Enable `allauth.mfa` (TOTP and recovery
  codes); link from the profile page.
- [ ] **A6. Uptime check** on `/healthz` (any free monitor) and real data
  in: the owner's plans entered or seeded, seed passwords changed.

## Milestone B: v1, friends and overlaps

- [x] **B1. Date precision.** `date_precision` on Stay and Event (exact /
  about / month); form field; display ("June 2027 (TBC)", "~22 Feb");
  timeline shows approximate items faded at the edges; seed updated (Seoul,
  China, Brazil, Ethiopia, Finland, Norway).
- [x] **B2. Following.** `Follow` model (follower, followed, status
  requested/approved, level busy/location/details). Request, approve, follow
  back, remove; data migration from `Share`. `travel/access.py` returns a
  level per viewer, and serializers (list, detail, JSON feed) trim fields by
  level. Tests for every level on every view.
- [x] **B3. People page.** Followers, following, requests, and contacts
  (add/edit/delete people without accounts) on one page.
- [x] **B4. Invites.** Invite by email: a signed link that lets one person
  sign up while sign-up is otherwise closed, then sends a follow request.
  `SIGNUP_MODE` setting (invite/closed).
- [x] **B5. Overlap engine.** `find_overlaps(viewer)`: same place
  (haversine ≤ radius, default 50 km) and overlapping dates; near misses
  (≤ 3 days apart); only what the viewer may see at Location level or above.
  Stored `Overlap` rows keyed by the two stays so each is new once. Thorough
  unit tests, including the seed (two seeded people overlap in several places).
- [x] **B6. Overlaps page and highlights.** List grouped by friend and month,
  with the window and a "Reach out" link (email, or the friend's preferred
  contact from their profile). Overlaps highlighted on the timeline and map;
  filter "friends who overlap with me".
- [x] **B7. Notifications.** Management commands `check_overlaps` and
  `send_digests`, run by cron; email on a new overlap (immediate or weekly,
  per user), notification settings on the profile, unsubscribe link.

- [x] **B8. People I know, by place.** Places (city, region or country) on
  contacts, with tags, how to reach them and last met; strictly private to
  the owner. For each upcoming stay, list known people in the same city,
  within a distance, or in the country. Reminder email a configurable time
  before arrival (default 3 weeks; per tag, person or trip), plus snooze,
  "not this trip" and "met them". Shown on the stay page, overlaps page and
  digest. Reuses the B5 distance code and B7 jobs.

## Later (filed, not scheduled)

- Weekly newsletter (free plan) and the privacy policy that goes with it:
  see BUILD_PLAN "Weekly newsletter" and "Privacy: what we do with travel
  plans". Needs open sign-up and the place-brief cache first.
- Reach-out lead time per tag and per trip (B8 has per user and per person).

## Milestone C: v1.1, Claude connector

- [x] **C1. Service layer.** `travel/services.py` for create/update/delete
  and queries, used by the views; no behaviour change.
- [x] **C2. MCP auth spike.** Check what Claude custom connectors currently
  require (OAuth flow, dynamic client registration), choose the library, and
  get a hello-world tool working from the Claude app. Done: OAuth with
  django-oauth-toolkit, a small `/mcp` endpoint with `get_overview`, consent
  page and Connected apps. Checked end to end with the official MCP SDK
  client; adding it in the Claude app waits for the deploy (see BUILD_PLAN,
  "Decisions (C2 spike)").
- [x] **C3. Read-only tools.** `get_overview`, `search`, `get_item`,
  `where_is`, `who_is_near`, `list_overlaps`, all through `access.py`. Also
  `who_do_i_know` (the private people-I-know list, by place or country).
  Distances to Location-level stays are rounded to 10 km so repeated
  questions can't pin anyone down past their city.
- [x] **C4. Write tools.** `plan_stay`, `update_item`, `delete_item`,
  `add_event` with `dry_run`, `external_ref` and an audit log. Also
  `list_changes` and `undo_last_change`; web edits are logged too, and the
  profile shows recent changes.
- [x] **C5. Drafts and `import_from_text`**, so Claude can turn booking
  emails into draft stays for review. Built as `create_drafts`: Claude does
  the reading and extracting (no model cost to the app), the server geocodes,
  validates and matches each item (same reference, or same dates and place)
  and keeps it as a draft. `list_drafts`, `confirm_draft` (update the match
  or save as new, with overrides), `discard_draft`, and a Drafts inbox on
  the web with a badge in the menu. The email text itself is not stored.
- [x] **C6. iCal feed** per user (private URL with a token). Off until
  turned on in the profile; your stays and events, never notes; people you
  follow only if you choose, at their level (Busy never shows). Reset or
  turn off breaks the old link.

## Milestone D: trips, bookings and budgets (private view)

Owner-only: none of this shows to followers. See BUILD_PLAN "Private view
and budgets".

- [x] **D1. Trips.** Group stays into a trip ("UK in July": the forum, then
  Wales) with its own private notes. Trips page (upcoming and past, dates
  and places from its stays), trip page with the stays in order and the
  gaps between them, pick a trip on the stay form. Owner-only; linking a
  stay is logged like any edit. Events without a stay can join a trip too
  ("Events on their own" on the trip page).
- [x] **D2. Bookings.** Flights, trains, buses, car hire, lodging, tickets:
  provider, reference, from/to, times with time zones, seat or room, link,
  source, cost. On a trip or stay; deduplicated by reference. Owner-only,
  in the audit log with undo; same reference at the same time is refused
  (a return leg on the same reference is fine). Kept out of the connector
  until D5. Bookings can go in your calendar feed (opt-in on the profile:
  flights and trains as timed events, lodging as check-in and check-out).
  Undoing a stay's deletion re-links its bookings and expenses.
- [x] **D3. Budgets and expenses.** Planned and actual amounts in any
  currency, category, who paid, split, work reimbursement (reimbursable,
  claimed, reimbursed). Home currency on the profile, daily rates cached,
  originals kept. Totals per trip, month and year, by category, work vs
  personal. Booking costs count as spending unless an expense is linked to
  the booking. Rates: ECB via Frankfurter; with no rate an item is left out
  and flagged, never guessed. Settle up: who owes whom from splits, settled
  per person ("Settled with" on the expense, or one click on the money page).
- [x] **D4. Private dashboard.** Next actions (confirmed stays with no
  lodging booked, unclaimed work expenses, trips over budget) and budget vs
  actual. Also: tentative stays starting within 30 days, claims unpaid after
  30 days, bookings in the next 30 days. Stays near your home base, with
  rough dates or marked "No lodging to book" don't ask for lodging. Also
  people who owe you money.
- [x] **D5. Connector.** Trip, booking and expense tools, a `budget` OAuth
  scope for money, and drafts for bookings from emails. Trips: list_trips,
  get_trip, save_trip (read/write). Money: list_bookings, add_booking (same
  reference and start updates), add_expense, get_budget, and bookings and
  expenses in get_item, delete_item, list_changes, undo and drafts, all
  only with `budget`, which the user ticks on the consent page (off by
  default).

## Milestone E: layered sharing

See BUILD_PLAN "Layered sharing". One place for the rules (`access.py`), so
web pages, the JSON feed, overlaps, the calendar feed and the connector all
show the same.

- [x] **E1. Full level.** A fifth follower level above Details: also notes
  and bookings (times, references, never costs), for a partner or travel
  companion. On the stay page and in the connector.
- [x] **E2. Groups.** Groups of your followers ("Family", "Close friends")
  on a new Sharing page; only your own followers can be in them, and
  unfollowing takes someone out.
- [x] **E3. Levels per item.** On a stay, event or trip form, a level per
  group (Hidden to Full) that replaces the member's own for that item, up
  or down, even on a private stay. A stay's own beats its trip's; the
  highest group wins; events never show above their stay. The connector's
  saves leave them alone.
- [x] **E4. Unconfirmed stays and preview.** Cap tentative stays and ideas at
  Busy or Location for followers; "See it as a follower" lists your
  upcoming stays as one follower sees them.

## Milestone F: Vagemo trial (sign-up and subscriptions)

See BUILD_PLAN "Sign-ups, email and subscriptions". The owner's own use keeps
working whatever happens to billing: everything is off until set in `.env`.

- [x] **F1. Name and settings.** `SITE_NAME` (Travel or Vagemo) in titles,
  nav and emails; `SIGNUP_MODE=open` with allauth sign-up, required email
  verification and a honeypot; a short welcome (name, colour, home base).
  Accounts made before this count as confirmed, so turning it on locks
  nobody out.
- [x] **F2. Your data.** Export everything as JSON from the profile;
  delete the account (with a typed confirmation).
- [x] **F3. Plans.** `billing.has_feature(user, feature)` as the one check;
  Free and Plus; complimentary accounts; with billing off everyone has
  everything. Plus: the Claude connector, bookings and money, and more
  than a few people followed (`FREE_FOLLOW_LIMIT`, 5). Accounts made before
  billing, and staff, have Plus for free.
- [x] **F4. Paddle** (code done; the owner sets up the sandbox, then live: DEPLOY.md step 9). Pricing page, checkout with Paddle.js, a signed and
  idempotent webhook keeping a local `Subscription` in step, the Paddle
  customer portal, sandbox first. The owner adds the keys once deployed.
- [x] **F5. Pages Paddle reviews.** Terms, privacy, refunds, contact, linked
  from every page. Terms and privacy are live. Refunds and contact are drafts until
  the owner sets `LEGAL_REVIEWED`.

## Milestone G: proactive travel agent (to-do list)

See BUILD_PLAN "Proactive travel agent". A first version: the to-do list,
the local checks, research by Claude with web search, shared place briefs,
emails, and the connector tools. Not yet: flight watching, advisory and
disaster feeds (GDACS), accommodation suggestions, quiet hours and per-trip
opt-out.

- [x] **G1. Travel details and local checks.** Nationalities, passport
  expiry (no numbers), home airports, interests and style, on a new **To
  do** page; private. Free for everyone, no AI: the Schengen 90/180-day rule
  from your stays (skipped for EU/EEA/Swiss citizens) and passport validity
  (6 months beyond the stay, outside your own countries).
- [x] **G2. Findings.** One to-do item per (user, key) with kind, urgency,
  due date, sources and when checked; done, "not relevant", back on the
  list; a material change reopens it. On the To do page, on the stay page
  ("Before you go"), and a nav badge for urgent ones.
- [x] **G3. Place briefs.** Shared notes on a country or city (money, SIM,
  plugs, getting around, safety; neighbourhoods and prices for cities) plus
  "on the side" (co-working, studios, classes), with sources and the date
  checked; on the stay and To do pages. Connector tools `list_todo`,
  `save_finding`, `place_brief` and `save_place_brief`, so your own Claude
  can do the research; a fresh brief isn't overwritten.
- [x] **G4. Research agent** (Plus; the owner sets `AGENT_ENABLED` and
  `ANTHROPIC_API_KEY`: DEPLOY.md step 10). Claude with web search, weekly,
  within the hour after a stay changes, or on "Research now"; answers through
  one strict tool; every entry, advisory and health finding needs an official
  source or is dropped. Sends nationalities, passport expiry month and
  places and dates only. Each run's tokens, searches and cost are logged; a
  monthly budget per user (`AGENT_MONTHLY_BUDGET_USD`, $2).
- [x] **G5. Emails.** Urgent findings straight away (hourly `run_agent`),
  the rest in the Monday digest (at most 10 a week), each once and again only
  on a material change; one-click unsubscribe.

Everything after this is not built. Milestones H to K are high priority
before a wider launch, in this order; the rest is on the roadmap's "Later"
list.

## Milestone H: group trips

See BUILD_PLAN "Group trips". Useful without any AI.

- [x] **H1. Members and access.** Turn a trip into a group trip after showing
  what others will see; invite by follower or email link; organiser, member
  and view-only; leave, remove, hand over. All rules in `access.py`, tested
  per role.
- [x] **H2. Route.** Places in order with exact or rough dates, on a shared
  map and timeline; members join for all or part; members' own stays link to
  a stop.
- [x] **H3. Tasks** (built, except reminder emails for group tasks)**.** Assign, due date, done; on the assignee's To do page and
  in their reminders.
- [x] **H4. Bookings and money.** Bookings for everyone or named members, who
  is missing one, a personal budget (private unless shared), shared costs
  through the existing splits.
- [x] **H5. Feed** (built; shows the latest 80 entries, with no paging yet)**.** Messages and changes in one stream; replies, mentions,
  mute, delete, report and block; email for mentions.
- [x] **H6. Ideas and votes.** Suggest, vote, turn into a stop. Same model as
  options in milestone L; whichever is built first sets it.
- [x] **H7. Connector and data.** Group trips in the connector at the user's
  own role; export, account deletion and privacy policy updated.

## Milestone I: iPhone app

See BUILD_PLAN "Mobile apps".

- [x] **I1. Home Screen web app.** Manifest, icons, offline next trip, web
  push with settings per kind (`travel/views_pwa.py`, `travel/push.py`).
  Not yet tried on a real iPhone or Android phone.
- [ ] **I2. Choose the shell.** The same three screens in Hotwire Native and
  Capacitor on a real iPhone; pick one and write down why.
- [ ] **I3. The app.** Native tab bar, sign-in, notifications, share to
  Vagemo, offline trip, Face ID.
- [ ] **I4. Apple purchases.** Same plans as on the web; `source` on
  `Subscription`; no double subscriptions; Small Business Program.
- [ ] **I5. TestFlight, then the App Store.** the owner: Apple Developer
  membership, person or company.

## Milestone J: assistant and the Max plan

See BUILD_PLAN "Plans and prices" and "Group trips".

- [x] **J1. Plans.** the owner decides the prices. More than one paid plan in
  `billing.py`; Plus and Max, monthly and yearly; a switch on the pricing
  page; change plan through Paddle; homepage prices updated. Can be done
  earlier for Plus alone.
- [x] **J2. Assistant.** Chat about your own plans, using the connector's
  services: its own page with many conversations, a dock on every page,
  stays and trips attached as context; undo; an AI budget per person with costs logged
  (`travel/assistant.py`). Not yet run against the real API: do that on the
  server before telling anyone about it.
- [x] **J3. Assistant in the feed.** `@Vee`, proposals to approve, consent
  when joining, limits per trip; tests that it can't reach other members'
  private data (`travel/group_assistant.py`). The organiser's budget pays.
  Not yet run against the real API. The assistant is on Plus too, with a
  lower cost per question and shorter conversations than Max.
- [ ] **J4. Set the Max price** from a month of measured costs, then sell it.

## Milestone K: Android app

- [ ] **K1.** The same shell for Android, Google Play purchases, store
  listing and testing period.

## Milestone L: undecided plans and options

See BUILD_PLAN "Undecided plans: weighing options". Not placed in the order
above yet: L1 can be done any time, and L2 to L4 don't need H to K.

- [x] **L1. Prototype** (skipped: built straight into the app at the owner's request)**.** Travel lines (metro style), compare view and the
  collapsed timeline block, on made-up plans; phone and desktop. The owner picks
  what to build.
- [x] **L2. Priorities.** What matters, from must have to skip, and hard
  limits, on Travel details; sent to the AI only as the privacy page says.
- [x] **L3. Decisions and options.** Add, edit, choose, bring back; private;
  left out of overlaps, clashes, stay limits, feeds and followers' views.
- [x] **L4. Seeing them.** One block on the timeline, one option at a time on
  the map, a switcher that recounts budget, stay limits and overlaps, and a
  compare page.
- [x] **L5. Research and top three** (the built-in agent rates the open options on the priorities the traveller ticks, `travel/decide_research.py`; not yet run against the real API; ratings are per decision, not yet shared and reused between travellers)**.** Local checks, then ratings with sources
  by place, season and priority, shared and reused; ranking without AI.
- [x] **L6. Order of stops.** Compare orders without AI; pin dates or stops.
- [x] **L7. Travel lines** as a view, if the prototype works; then play the
  year on the map.
- [x] **L8. Connector.** Decisions, options and ratings for the traveller's
  own Claude.

## Milestone N: travel history

Built in December 2026 at the owner's request.

- [x] **N1. Countries and cities.** Visited or lived, with a year and a note;
  tick on the map, paste a list, add cities; past confirmed stays count by
  themselves. 195 countries counted, territories listed separately.
- [x] **N2. Map and numbers.** The same base map without trip lines; share of
  the world and per continent.
- [x] **N3. Compare with friends.** Private by default; once shared, people
  you let follow you can compare: how alike, in common, only one of you, and
  together.
- [x] **N4. Connector and data.** `get_travel_history`,
  `compare_travel_history`, `add_visited`, `remove_visited`; in the export
  and account deletion. Sharing can only be switched on in the app.
- [ ] **N5. Later.** A ranking across all friends at once ("who completes the
  most of the world with you"), regions within large countries, a shareable
  picture of your map.

## Milestone O: shared costs on group trips

Built in December 2026 at the owner's request. See BUILD_PLAN "Shared costs".

- [x] **O1. Costs and splits.** Description, amount, currency, date, who
  paid; split equally, by shares, by percentage or by amount, always adding
  up to the cent.
- [x] **O2. Balances and settling up.** Per currency, never converted; the
  fewest payments to square it; "Mark as paid" records a payment.
- [x] **O3. Receipts.** Up to three photos a cost, re-encoded as JPEG (no
  location data), served only to the trip's members. Stored in `MEDIA_ROOT`
  (a volume in docker compose; in the nightly backup, **not yet run on the
  server**).
- [x] **O4. Export** to CSV and Excel.
- [x] **O5. Plan and connector.** On when the organiser has Plus
  (`group_costs`); tools `get_group_costs`, `save_group_cost`,
  `delete_group_cost`, `record_group_payment` (budget scope). Receipts are
  added in the app only.
- [ ] **O6. Later.** One settling currency with that day's rates, a reminder
  to people who owe, costs from a shared booking, receipts read by AI.

## Milestone P: the season bank and "where next"

Built in December 2026 at the owner's request. See BUILD_PLAN "Season bank".

- [x] **P1. The bank.** `Destination` and twelve `SeasonNote`s each: rating,
  crowds, prices, weather, a highlight. 35 starter destinations written from
  general knowledge, marked "not yet checked".
- [x] **P2. Where next** (`/ideas/`, a tab under Plans). Dates in, places
  out, with reasons; reads interests and priorities; open stretches between
  stays are offered as dates. Picks become options in an undecided plan.
- [x] **P3. Research.** `manage.py research_seasons` has Claude check a few
  destinations a week against sources, in its own words, with links.
  **Never run against the live API**: try `--limit 1` first and read the
  result before putting it in cron.
- [x] **P4. Newsletter.** `manage.py send_newsletter` (weekly): three places
  at their best about six weeks ahead, to confirmed waiting-list addresses,
  with an unsubscribe link. **Not yet in cron.**
- [x] **P5. Connector.** `suggest_places`, `get_season_notes`,
  `weigh_places`, `save_season_notes`.
- [ ] **P6. Later.** The wide scan (a few hundred destinations, then cities
  within them); the newsletter for signed-up users, with a setting; an HTML
  version with pictures; distance and flight time from home in the score;
  suggestions on the timeline itself when a gap appears; region-level
  seasons for big countries.

## Milestone S: travelling with friends

Built in December 2026 at the owner's request. Three tabs beside "Been there".

- [x] **S1. Together** (`/been/together/`). Places been with other people,
  on the map and by person. Not stored: worked out from group-trip stops
  and the companions on stays, once started (`travel/together.py`).
- [x] **S2. Friends** (`/been/friends/`). The countries of everyone who
  shares their history on one map; tap one for who has been and their
  cities there.
- [x] **S3. Tips and questions** (`travel/tips.py`). Ask a friend about a
  country on their shared list (email to them, answer emailed back); tips
  are kept in parts (country, city, kind, name, why, link). Seen by those
  who may see the author's history, and by whoever asked.
- [x] **S4. Into "where next".** A place friends have been scores +0.4,
  tips from friends +0.3, each with its reason shown.
- [x] **S5. Right now** (`/been/now/`, `travel/now.py`). Off by default.
  "Follow my plans" (today's confirmed stay, per follower's level; home
  base between stays) or a city set for 1 to 30 days. A device's position
  is rounded to about 10 km in the browser and only the city is kept.
  Seen by followers at Location or above.
- [x] **S6. Connector.** `get_travelled_together`, `get_tips`,
  `ask_for_tips`, `save_tip`, `remove_tip`, `close_tip_request`,
  `friends_now`, `set_current_city`.
- [x] **S8. Travel days** (`travel/notes.py`, on `/been/now/`). People the
  traveller names (a name and an email, no account, at most ten) are asked
  once by email and get nothing more until they say yes at `/notes/<token>/`;
  the same link stops it. "Setting off" goes by itself when a booked
  flight, train or bus is due to leave (booked times only: nothing follows
  the journey, and the note says so; never the reference, seat or cost).
  "Arrived" only when the traveller says so. And an email to the traveller
  the day before a confirmed stay starts away from home: bookings around
  that day, open to-dos, the place's notes. `send_travel_notes` every ten
  minutes from cron. Connector: `get_travel_notes`, `save_travel_notes`,
  `say_arrived`.
- [ ] **S7. Later.** Notes by text message; a one-tap "arrived" link in the day-before
  email; a note when a stay starts with no journey booked. A past trip with someone without adding a stay; tips
  on the stay page and in place briefs; tips matched to a city, not only a
  country, in suggestions; reporting a tip; "only show me to people who show
  me theirs"; an email setting for questions; sharing travel history on or
  off from the connector (still a web-app choice).

## Milestone T: the bucket list

Built in December 2026 at the owner's request. A section of its own in the menu
(`/someday/`). See BUILD_PLAN "The bucket list".

- [x] **T1. Adventures** (`travel/models_bucket.py`, `bucket.py`). A title,
  an optional place, the months that suit, about how many days, a year to
  aim for, notes and a link. No dates. Someday, being planned or done.
- [x] **T2. Where it fits.** Open stretches between the owner's confirmed
  and tentative stays over the next two years that are long enough and in a
  month that suits (`bucket.fits`), on each card and on the adventure's page.
- [x] **T3. With friends.** Private by default. "Open to friends" shows it
  to followers at Location level or above; an invitation shows it to one
  person even while private (email). A friend says they'd join, with a
  line if they like (email to the owner), or turns it down. Everyone who
  sees an adventure sees who would join. Blocks are respected both ways.
- [x] **T4. From idea to trip.** "Make it a trip" creates the owner's trip;
  with dates and a place, a first tentative stay; as a group trip, the
  place becomes the first stop and everyone who would join is invited.
- [x] **T5. Connector.** `list_bucket_list`, `save_adventure`,
  `delete_adventure`, `invite_to_adventure`, `answer_adventure`,
  `plan_adventure`.
- [x] **T6. Homepage** section with three screenshots; export and admin.
- [x] **T6b. Map** tab (`/someday/map/`): adventures with a place as pins, their countries filled in, yours and friends'; the ones without a place listed under it.
- [x] **T8. The assistant on the bucket list (paid plans).** Research on one
  adventure (`bucket_research.py`: best months, length, cost range, who to
  write to, paperwork, risks, sources), asked for on its page or when one is
  added by someone with research on, done by the hourly `run_agent`. "Ask for
  ideas" (`/someday/ask/`): a sentence in, three to five options out, without
  web search, answered in a background thread while the page polls; adding an
  option asks for research. Connector: `research_adventure` asks, or stores
  what the user's own assistant found (no cost to us).
- [x] **T9. Limits on research spending.** `AgentRun.purpose`;
  `AgentAllowance` in the admin (a person's monthly budget, extra, paused);
  `AGENT_GLOBAL_MONTHLY_BUDGET_USD`; extra research sold as a one-off Paddle
  price (`transaction.completed` → `billing._apply_credits`). Not yet: a
  usage page for the person beyond the share used, an email when the month
  is used up, a queue instead of the thread for ideas if volume grows.
- [ ] **T7. Later.** A route of several places on one adventure; a rough
  cost; photos; friends' fit ("you're both free in October") on the owner's
  page; adventures on the timeline as dashed suggestions; send one to
  Decide as an option; a public link to an adventure; an email setting for
  these two emails; comments before it becomes a trip.

## Milestone U: gear exchange between travellers

Planned, not built; see BUILD_PLAN "Gear exchange". Small steps, the free
and friends-only ones first, because they need no payments and little
moderation.

- [ ] **U0. Decide** the open questions in the plan (who sees listings,
  whether money ever passes through Vagemo, what may not be listed).
- [ ] **U1. Listings among friends**: an item (what, condition, photos),
  give away / lend / swap / sell at a stated price, where it is and until
  when. Seen by followers, like an open adventure.
- [ ] **U2. "Left behind"**: an item left somewhere for whoever wants it
  (a hostel shelf, a friend's flat), tied to a city, with an end date.
- [ ] **U3. Wanted**: "need a tent in Tbilisi in May", matched to listings
  and to friends' stays and travel history.
- [ ] **U4. Matching to plans**: listings near your upcoming stays, on the
  stay page and in the day-before email.
- [ ] **U5. Beyond friends**: listings open to everyone in a city, with
  report, block, limits and review by hand. Needs the legal read first.
- [ ] **U6. Lost and found** for a place, if U5 works.
- [ ] **U7. Connector tools.**

## Milestone R: tailor-made trips with local partners

Planned; see BUILD_PLAN "Tailor-made trips". Only the homepage section and
the placeholder page (`/tailor-made/`) exist.

- [x] **R0. Show the direction**: homepage section, roadmap, app page.
- [x] **R1. Money model decided**: a planning fee; travellers pay partners
  directly; no bundles sold by Vagemo. Still to do: have a lawyer confirm
  this keeps us outside package-travel rules.
- [ ] **R2. Partner list** for two or three places, checked by hand.
- [ ] **R3. Brief and AI draft itinerary** from listed partners only.
- [ ] **R4. Outreach** approved by the traveller, replies entered by us.
- [ ] **R5. Confirm**: items become stays, bookings and to-dos; the fee.
- [ ] **R6. Connector tools.**

## Milestone Q: offers from travel businesses (reverse marketplace)

Planned; see BUILD_PLAN "Offers from travel businesses". The owner: an important
part of the business. Decide the privacy wording before Q2.

- [x] **Q1. Register interest.** Form on the homepage → `ProviderLead` in
  the admin, with an alert email to the owner. Nothing else exists yet.
- [ ] **Q2. Privacy promise and consent wording**, published, with legal
  advice on EU platform rules.
- [ ] **Q3. Provider accounts**, reviewed by hand before they can act.
- [ ] **Q4. "Open to offers"** on a trip or a decision, with a preview of
  exactly what a provider will see.
- [ ] **Q5. Requests for providers**, by area and month, without identities.
- [ ] **Q6. Offers and replies**, shown on the option they are for; caps,
  report and block.
- [ ] **Q7. Business subscription** through Paddle; "contact us" until then.
- [ ] **Q8. Connector**: tools to switch offers on, read them and reply.

## Milestone V: Vagemo for teams

A plan for remote teams and people who organise trips for others. The rule
for everything here: **a team is not a way to watch people.** A member sees
and shares what they choose; an admin sees no more than a member.

- [x] **V1. Team plan on the homepage, with an interest form.** Team sits
  beside the personal plans, per person, marked "Coming soon, expected
  price": €6 per person a month billed yearly (€72 a year), €8 monthly, from
  5 people, more than 50 "talk to us". No checkout: the button opens the
  form. Entries are `TeamLead` rows in the admin, apart from provider leads,
  with an alert email to the owner and counts by kind and size on
  /business/.
- [ ] **V2. Team space.** People join by a link and can leave at once, with
  nothing of theirs left behind for the team. A shared place for the team's
  trips. Admins manage seats and the link; they see no more than members.
- [ ] **V3. "Who's where".** One page with each member's city and dates
  only: never notes, bookings, costs or the rest of their plans. Each person
  chooses what the team sees, and it is off until they switch it on.
- [ ] **V4. The plan, switched on by hand.** A setting, off by default:
  while it is off every team address answers 404. Seats (5 or more) and
  "paid until" are set in the back office; each member gets everything in
  Plus. No online checkout until the first teams have used it.

Not now: checkout and invoices for teams, admin reports on members, approval
of trips, expense policies, and anything that shows a manager more than a
colleague sees.

Later, on request (nothing is built; only single sign-on is on the homepage,
under "Ideas"):

- **Single sign-on.**
- **A separate copy for one company**, run by us, in the region they choose.
  Looked at first, since updates stay with us.
- **Self-hosting by the company.** Only when a company of 50 or more asks for
  it on a yearly contract. Needs a licence for it, a supported way to install
  and update, and someone to answer for support. Single sign-on would probably
  come before it.

## Also built in December 2026

- [x] Front end rebuilt in React, TypeScript and Vite (`frontend/`), the
  homepage included (`frontend/src/site`, prerendered into `site/`).
- [x] Group-trip invitations as a way in: an invitation by email or link lets
  someone make an account even while sign-up is invite-only.
- [x] Connector tools for group trips, undecided plans and travel history.
- [x] Homepage: the map playing through a year, and sections for travel
  lines, group trips and travel history.
- [x] Languages: English, French, Spanish and Arabic, for the app, its emails
  and the homepage (see frontend/README.md).
- [ ] A native speaker's read of each translation, the legal pages first.

## Milestone M: personal guides (Max)

See BUILD_PLAN "Personal guides". Needs the research agent (F).

- [x] **M1. Travel style.** A short summary worked out from past stays,
  events and bookings, shown to the traveller and editable. Counted, not
  inferred by a model, and not stored; their own words (Travel details) come
  first (`travel/guides.py`, `/guides/`).
- [x] **M2. Place guide.** The shared part per place and season: how it
  works, history, customs, phrases, food, neighbourhoods; with sources.
  Written on request from the asker's budget, then shared; a traveller's own
  assistant can read and contribute them (`get_place_guide`,
  `save_place_guide`). Not yet run against the real API.
- [ ] **M3. For you.** Picks with reasons, the comfort-zone dial, and "where
  next" feeding undecided plans.
- [ ] **M4. Reading it.** In the app, offline in the phone app, PDF.

## Idea: sponsored suggestions for travel businesses

See BUILD_PLAN. **Decision needed first**: it changes the promise not to
build advertising profiles. Nothing to build until the owner decides.


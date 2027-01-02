# Running Vagemo with agents

How the business side is meant to run with one owner and scheduled AI agents.
The plan and the revenue model live outside the repo; this file is what an
agent needs to do its job, and what the owner keeps.

## The rule

An agent drafts, and acts on what can be undone. The owner approves anything
that spends money, emails someone who has not asked to hear from us, or
changes a customer's account. Every agent writes what it did, and what waits
for approval, to one place the owner reads (one email thread or one channel).

No agent is given names, emails or locations it does not need. The weekly
figures are counts only for that reason.

## How an agent reaches the app

Through the app's own connector (the MCP server travellers use), with the
extra `office` scope. The scope only works for people who run the site:
superusers, and staff given "Can change proposal" in the admin. Connect the
orchestrator (Claude or similar) to the connector signed in as such a person,
and on the page that asks whether to allow it tick **Run the site**. The box is
there for those people only, and starts unticked. The scope isn't in the public
list, and an app that asks for it by name gets it only through that box. An app
that is connected already has to be disconnected (profile, connected apps) and
connected again to get it.

| Tool | What it does |
| --- | --- |
| `office_figures` | The week's counts and the weeks before |
| `office_demand` | Where travellers are heading: totals by country, month and city, small groups left out |
| `office_reports` | Reported events, meetups and community adventures still open |
| `office_account` | An account's plan and subscription state, by email or username |
| `office_team_signups` | Companies that asked to hear about the Team plan, newest first |
| `office_waitlist`, `office_partners` | Superusers only: the waiting list, and businesses that want to be a partner |
| `office_set_lead_status` | Superusers only: set someone on the list aside or put them back; mark a business new, contacted or closed. Emails nobody |
| `office_proposals` | The approval queue: waiting, approved and to do, recently decided |
| `office_propose` | Put an action in front of a person. Changes nothing |
| `office_mark_done` | Record that approved work was carried out |
| `office_free_access` | Superusers only, at their word: give or end free access for one account, named in full. `dry_run` first |
| `office_test_ai` | Superusers only, at their word: AI for the test accounts, on for a day or off |

`office_set_lead_status` and the last two act at once, because each is undone by the same tool; every use is
logged with who and through which app. No other tool removes content, changes an
account, sends anything or spends anything. Those are proposals. A person decides them at `/office/` (linked
as "Back office" in the menu for those allowed), and their name stays on the
decision. The app then does these itself: taking an event off, keeping it,
featuring it; blocking or keeping a community adventure; suspending or
restoring an account (`suspend_account`, `restore_account`); cancelling a
subscription or refunding its last payment in Paddle (`cancel_plan`,
`refund_payment`, which need `PADDLE_API_KEY`; Paddle approves most refunds
itself, so a refund is a request); and sending a written newsletter to every
confirmed address (`newsletter`, with a "Send me a test" button first).
Replies, outreach, spending and anything else are approved as a go-ahead and
marked done by whoever carries them out. If Paddle refuses, the proposal
stays waiting and says why. The owner is emailed when something new is
waiting.

The same page has **Accounts**: find one by username, email or name, see its
plan and sign-in dates, suspend or restore it, and give or end free access.
A suspended account is signed out and can't sign in; its connector and
calendar feed stop; nothing is deleted and a subscription keeps billing
until cancelled.

## What exists in the app

| For | Where |
| --- | --- |
| The week's figures | `/business/` (people who run the site), `python manage.py business_report` (emails the owner, keeps one row a week), `--json` for an agent |
| History of the figures | Admin, Business weeks |
| Sender | `DEFAULT_FROM_EMAIL` (`notifications@`); replies go to `EMAIL_REPLY_TO`, by default `CONTACT_EMAIL` |
| New accounts and waiting-list entries | Emailed to the owner as they happen (`SIGNUP_ALERTS_TO`). New entries on the list and partner enquiries also reach superusers in the app, as a message from Vee and a push, without saying who |
| Waiting list and partners | `/office/joining/`, superusers only: invite one person from the list, or anyone by typing their address (asks first; a second invitation is a separate button), set aside (their invitation stops working until they are put back; they keep the newsletter), mark a business contacted or closed |
| What brought a signup | `Profile.joined_via` (invite, follow link, adventure link) and `Profile.source` / `campaign` from a tagged link (`?utm_source=instagram&utm_campaign=lisbon-reel`, on the homepage or the app). `/business/` has signups, first plans, follows and paying per source |
| Organisers | `/provider/`: a business lists its events, sees shown and opened counts, pays to feature (`PADDLE_PRICE_FEATURE`, `PRICE_FEATURE`, `FEATURE_DAYS`). Admin: Providers, Feature purchases. A claim on a researched event arrives in the back office |
| Where travellers are heading | `/business/demand/` and its CSV; one row a week kept by `business_report` for the four-week change. Groups under `INSIGHTS_MIN_GROUP` are left out |
| Subscriptions | Admin, Subscriptions; kept in step by Paddle's webhooks |
| Research spend | Admin, Agent runs; budgets per plan in settings |
| Reports to act on | Admin: Happening reports, Adventure reports |
| Events from organisers, featured events | Admin, Happenings: `organiser`, `featured_until` |
| Provider leads | `/office/joining/`, or Admin, Provider leads |
| Partner (affiliate) links | `AFFILIATE_<KIND>_NAME` and `AFFILIATE_<KIND>_URL` for lodging, activities and insurance; clicks in Admin, Affiliate clicks, and on `/business/` |

Cron, on the server, Monday 07:10:

    10 7 * * 1  root cd /opt/travel && docker compose exec -T web python manage.py business_report >> /var/log/travel-jobs.log 2>&1

## The agents

Each is one scheduled task. The brief is what to paste as its instructions.

### 1. Weekly report (start now)

Runs Monday after the cron line above. Needs: the output of
`business_report --json`.

> Read this week's figures and the history. In under 200 words say what
> changed against the last four weeks, which one number most needs
> attention, and one thing to try this week. Flag research cost per paying
> account above a third of the Plus price. Do not guess at causes you cannot
> see in the figures.

### 2. Support and billing (from the first users)

Needs: read access to the support inbox, read access to Paddle, drafts only.

> For each new message: if it is a how-to question, draft an answer from the
> help pages. If it is about a payment, look up the subscription and draft a
> reply saying what you found. Never issue a refund, cancel or change a
> subscription: draft it and mark it "needs approval". Anything about safety,
> harassment or a meetup goes straight to the owner, undrafted.

### 3. Onboarding emails (from the first users)

The app sends these itself (`travel/onboarding.py`, with the ten-minute
`send_travel_notes` cron): up to three in an account's first thirty days,
each only while it is still true. Day 2, nothing added: add a first stay.
Day 5, plans but nobody followed: the follow link. Day 9, a stay coming up:
what's on there. One link stops all of them. The agent's part is monthly:

> Compare activation and signups by link with last month. Propose at most
> one wording change to one of the three emails, as an `other` proposal with
> the old and new text.

### 4. Moderation (from the first users)

Needs: admin read access to the two report lists.

> List open reports with the reported text and how many people reported it.
> Recommend keep or remove with one reason each. Do not remove anything.

### 5. Content and social (after a niche is chosen)

Needs: the season bank and public What's on events (places only), the app's
share pictures, a social scheduler in draft mode.

> Draft one week of posts for the chosen audience. Use only places, seasons
> and events; never a user's plans. Each post names its source. Leave them as
> drafts.

### 6. Provider outreach (after ten calls by hand)

Needs: web search, a mail account in draft mode, the provider leads list.

> For the region named, find operators who run small-group or tailor-made
> trips. Draft one personal email each, saying how we found them and what we
> offer. Drafts only. Log each in the leads list with the date.

Pick the region from `office_demand` (where most travellers are heading in
the next months), and say in each draft how many travellers that is, as a
round figure. What we offer: a free listing under their own name at
`/provider/`, with counts of how often it was shown, and featuring for a fee.

### 7. Ads (after retention holds)

Needs: read access to the ad account.

> Report spend, signups and cost per activated account by campaign. Propose
> budget moves within the cap. Change nothing.

## What stays with the owner

Company, tax and contracts; privacy and data requests; refunds; removals and
bans; any safety incident; the first twenty provider conversations; merging
and deploying.

## Not built yet

- Bookings and commission earned through partner links: the app counts clicks
  only; what was booked is in each partner's own reports.
- Selling demand totals: the page exists for the owner, but the privacy policy
  says data isn't sold. Changing that is the owner's decision and needs the
  policy rewritten and people told first.
- Featuring for more than one length or price, and refunds of featuring from
  inside the app (refund in Paddle; clear `featured_until` in the admin).

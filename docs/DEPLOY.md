# Deploy and connect Claude: step by step

This guide takes you from an empty droplet to Claude.ai using your trips. It
takes about 30 minutes. The README's "Deploy" section has the same steps in
short, plus email, backups and the background jobs.

**Sharing a droplet with other sites?** If it already runs its own Caddy, use
`deploy/setup-shared-droplet.sh` instead of steps 1 to 5 and 8. It puts the app
on `app.vagemo.com` and the static homepage (`site/`) on `vagemo.com`; point
DNS for both, and `www`, at the droplet first. Homepage changes go live with
`git pull`. People who join the waiting list are in the admin under
**Newsletter subscribers**.

You need:

- a DigitalOcean droplet: Ubuntu, 1 GB RAM;
- the DNS for the domain;
- a Claude.ai account that can add custom connectors.

## 1. Point the domain at the droplet

1. In your DNS provider, add an `A` record: `travel` →
   the droplet's IPv4 address. If the droplet has IPv6, add an `AAAA` record too.
2. Wait until it resolves. Check from your own computer:

   ```sh
   dig +short app.vagemo.com
   ```

   This should print the droplet's IP. Caddy can't get an HTTPS certificate
   until it does, and the connector only works over HTTPS.

## 2. Prepare the droplet

SSH in (`ssh root@<droplet-ip>`), then:

```sh
# Firewall: SSH, HTTP, HTTPS
ufw allow OpenSSH && ufw allow 80,443/tcp && ufw --force enable

# Docker
curl -fsSL https://get.docker.com | sh
```

If you use a DigitalOcean cloud firewall instead, open ports 22, 80 and 443
there.

## 3. Get the code

```sh
git clone https://github.com/joshuaberetta/travel-planner.git /opt/travel
cd /opt/travel
```

If the repository is private, the server reads it with a key of its own.
As root:

1. Make the key and show its public half:

   ```sh
   ssh-keygen -t ed25519 -N "" -f /root/.ssh/travel_repo -C travel-repo-read
   cat /root/.ssh/travel_repo.pub
   ```
2. On GitHub, add that line under repo → Settings → Deploy keys. Leave
   "Allow write access" unticked.
3. Clone with it, and have later fetches (each deploy) use it:

   ```sh
   ssh-keyscan -t ed25519 github.com >> /root/.ssh/known_hosts
   KEY="ssh -i /root/.ssh/travel_repo -o IdentitiesOnly=yes -o UserKnownHostsFile=/root/.ssh/known_hosts"
   GIT_SSH_COMMAND="$KEY" git clone git@github.com:joshuaberetta/travel-planner.git /opt/travel
   git -C /opt/travel config core.sshCommand "$KEY"
   ```

`deploy/setup-shared-droplet.sh` does step 3 by itself when the key exists.

### Making a public repository private

A server already running from the public address must be given the key
first, or every deploy after the switch fails at "couldn't fetch from
GitHub" (the site keeps running the version it has). Do steps 1 and 2
above, then:

```sh
ssh-keyscan -t ed25519 github.com >> /root/.ssh/known_hosts
KEY="ssh -i /root/.ssh/travel_repo -o IdentitiesOnly=yes -o UserKnownHostsFile=/root/.ssh/known_hosts"
cd /opt/travel
git remote set-url origin git@github.com:joshuaberetta/travel-planner.git
git config core.sshCommand "$KEY"
git fetch origin main && echo "the key works"
```

Only when that prints "the key works": GitHub → repo → Settings → General →
Danger Zone → Change visibility. Then merge any small change and see the
deploy job pass. To go back, make the repository public again; the key keeps
working either way.

A private repository on a free personal plan has 2,000 minutes of checks a
month and does not enforce branch rules.

## 4. Configure

```sh
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(50))"   # run twice
nano .env
```

Set at least these values:

```ini
DOMAIN=app.vagemo.com
DJANGO_SECRET_KEY=<first random value>
POSTGRES_PASSWORD=<second random value>
SIGNUP_MODE=invite
MCP_ENABLED=true
```

`.env` holds your secrets. It stays on the droplet and is never committed.
Email (Resend), backups and error emails can be added later; the README covers
each one. Notifications on phones need nothing here: their key is made from
`DJANGO_SECRET_KEY`.

## 5. Start it

```sh
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

The first build takes a few minutes. Migrations run by themselves on start.

Check that it works:

```sh
curl https://app.vagemo.com/healthz          # → ok
```

Then open the site in a browser and sign in.

Turn on two-factor login from your profile now. Claude will reach your data
through this same login.

If the healthcheck fails, see what went wrong with
`docker compose logs -f caddy web`. The usual cause is DNS not resolving yet,
which makes Caddy keep retrying the certificate.

## 6. Check the connector is on

These two checks need no login:

```sh
curl https://app.vagemo.com/.well-known/oauth-protected-resource
# JSON naming the authorization server and the scopes read, write, budget

curl -i -X POST https://app.vagemo.com/mcp
# HTTP 401 with a WWW-Authenticate header: that's correct, it wants a login
```

A 404 on `/mcp` means `MCP_ENABLED=true` isn't set. Fix `.env`, then run
`docker compose up -d`.

## 7. Add it to Claude.ai

1. In Claude.ai, go to **Settings → Connectors → Add custom connector**.
2. Name it `Travel` and paste the URL
   `https://app.vagemo.com/mcp`. Leave the OAuth client ID and secret
   empty: Claude registers itself.
3. Click **Connect**. Claude opens your travel site.
4. Sign in, with two-factor if it's on. The consent page lists what Claude may
   do: read and change your stays and events.
5. Optionally tick **"Also: see and change your bookings, budgets and
   spending"**. Leave it off unless you want Claude to work with money and
   bookings. You can reconnect later to change this.
6. Click **Allow**. You're sent back to Claude, and the connector shows as
   connected.

To try it, enable the connector in a chat (the tools menu under the message
box) and ask:

- "What's on my travel calendar in the next two months?"
- "Add a tentative stay in Lisbon from 3 to 7 March."
- "Undo that."

Every change Claude makes shows in your change history, and can be undone
there or by asking Claude.

**Other AI apps** that support remote MCP connectors with OAuth (Claude
Desktop and Claude Code among them) use the same URL and the same sign-in.
For Claude Code, run `claude mcp add --transport http travel https://app.vagemo.com/mcp`,
then `/mcp` to sign in.

**To disconnect**, open your profile → **Connected apps** → Disconnect. This
revokes the app's tokens straight away.

## 8. Nightly jobs

Run `crontab -e` on the droplet and add:

```sh
5 * * * *  cd /opt/travel && docker compose exec -T web python manage.py check_overlaps >> /var/log/travel-overlaps.log 2>&1
25 * * * * cd /opt/travel && docker compose exec -T web python manage.py run_agent >> /var/log/travel-agent.log 2>&1
40 7 * * 1 cd /opt/travel && docker compose exec -T web python manage.py send_digests >> /var/log/travel-overlaps.log 2>&1
15 3 * * * cd /opt/travel && deploy/backup.sh >> /var/log/travel-backup.log 2>&1
# Weekly: check a few season-bank destinations (needs the research agent on), then the newsletter.
20 4 * * 1 cd /opt/travel && docker compose exec -T web python manage.py research_seasons --limit 3 >> /var/log/travel-jobs.log 2>&1
40 9 * * 4 cd /opt/travel && docker compose exec -T web python manage.py send_newsletter >> /var/log/travel-jobs.log 2>&1
# Travel-day notes ("setting off") and the day-before email. Often, so a note goes close to the departure.
*/10 * * * * cd /opt/travel && docker compose exec -T web python manage.py send_travel_notes >> /var/log/travel-jobs.log 2>&1
20 3 * * * cd /opt/travel && docker compose exec -T web python manage.py cleartokens >> /var/log/travel-overlaps.log 2>&1
```

What each job does:

- `check_overlaps` (hourly) finds new overlaps and sends "straight away" emails.
- `run_agent` (hourly) updates everyone's to-do list (Schengen days,
  passport validity), runs research where it's due if the agent is on
  (step 10), and emails urgent findings.
- `send_digests` (Mondays) sends the weekly overlap digest and the to-do
  list's weekly email.
- `cleartokens` removes expired connector tokens.
- Receipt photos from group trips live in the `media` volume, outside the
  database. `backup.sh` adds them to each backup as `travel-media-*.tar.gz`
  (written but not yet run on a server: check the first night's log).
- `backup.sh` keeps 7 days of backups on the droplet. To copy them off the
  droplet as well, set the `BACKUP_S3_*` values; the README explains them.

Also set up an uptime check on `https://app.vagemo.com/healthz`,
for example with UptimeRobot (free).

## 9. Open sign-up and Paddle (the Vagemo trial)

Do this only once email works: open sign-up asks every new user to confirm
their address. Accounts that existed before this version keep Plus for free
and count as confirmed.

1. **Name and pages.** In `.env`:

   ```ini
   SITE_NAME=Vagemo
   CONTACT_EMAIL=hello@vagemo.com
   LEGAL_OPERATOR=<your full name or company>
   ```

   Then read `/terms/`, `/privacy/`, `/refunds/` and `/contact/` and change
   anything that isn't true for you. They live in `templates/legal/`. Once
   you're happy with them, set `LEGAL_REVIEWED=true` to remove the draft note from
   the last two. The terms and the privacy policy have none.
2. **Paddle sandbox.** At sandbox-vendors.paddle.com:
   - **Catalog → Products:** add "Plus" and "Max", each with a monthly and a
     yearly price. Note the four price ids (`pri_…`).
   - **Developer tools → Authentication:** make a client-side token and an API
     key.
   - **Developer tools → Notifications:** add a destination
     `https://<your domain>/billing/webhook/` for the `subscription.*` events,
     and copy its secret key.
   - **Checkout → Website approval / default payment link:** set it to your
     domain's `/pricing/`.
3. **`.env`:**

   ```ini
   BILLING_ENABLED=true
   PADDLE_ENV=sandbox
   PADDLE_CLIENT_TOKEN=test_...
   PADDLE_API_KEY=...
   PADDLE_WEBHOOK_SECRET=...
   PADDLE_PRICE_PLUS_MONTHLY=pri_...
   PADDLE_PRICE_PLUS_YEARLY=pri_...
   PADDLE_PRICE_MAX_MONTHLY=pri_...
   PADDLE_PRICE_MAX_YEARLY=pri_...
   ```

   The pricing page shows €6 a month or €48 a year for Plus and €15 or
   €120 for Max; change `PRICE_PLUS_MONTHLY` and the like (see
   `.env.example`) if the Paddle prices differ. A plan without price ids
   shows as "not on sale yet". The old `PADDLE_PRICE_MONTHLY` and
   `PADDLE_PRICE_YEARLY` still work as the Plus prices.

   Run `docker compose up -d`.
4. **Test end to end** with a new account (not yours: yours is
   complimentary):
   1. Sign up and confirm the email.
   2. Go to Pricing → Get Plus, and pay with Paddle's test card
      `4242 4242 4242 4242`, any future date, CVC `100`.
   3. **Your plan** should show Plus within a minute.
   4. Try **Manage subscription → cancel**: Plus should stay on until the
      period ends.

   Paddle's dashboard can also simulate a failed renewal or a cancellation.
5. **Go live** once Paddle has approved the site:
   1. Repeat step 2 in the live dashboard.
   2. Swap the keys, ids and secret in `.env` and set `PADDLE_ENV=live`.
   3. Set `SIGNUP_MODE=open`.

To give someone Plus for free, tick **Plus for free** on their profile in
`/admin/` (Profiles).

## 10. The research agent (optional, costs money)

The to-do list's own checks need nothing. The research agent (entry rules,
advisories and place briefs, looked up with web search) uses the Claude API
on your Anthropic account, billed per use.

1. Create an API key in the Claude Console (platform.claude.com → API keys),
   and set a monthly spend limit there too, as a backstop.
2. Add to `.env`, then `docker compose up -d`:

   ```sh
   AGENT_ENABLED=true
   ANTHROPIC_API_KEY=sk-ant-...        # secret: only in .env
   # AGENT_MONTHLY_BUDGET_USD=2.00     # per user per month
   # AGENT_RUN_MAX_USD=0.75            # the most one piece of research may cost
   # AGENT_EFFORT=high                 # medium is cheaper
   # AGENT_GLOBAL_MONTHLY_BUDGET_USD=50  # stop everyone's research at this; 0 = no ceiling
   ```

   **Limits on what research costs.** Every call to the model is logged with
   its tokens and cost (Admin → Agent runs, by person and by purpose: upcoming
   trips, a bucket list adventure, ideas). A person's research stops for the
   month when their runs reach the plan's budget (`AGENT_MONTHLY_BUDGET_USD`,
   `AGENT_MAX_MONTHLY_BUDGET_USD` on Max). To give one person a different
   budget, grant extra, or pause them, add a row in Admin → Agent allowances.
   `AGENT_GLOBAL_MONTHLY_BUDGET_USD` is a ceiling for the whole server. The
   app's own searches (events, season notes) count towards it and stop at it too. People
   see a share used, never dollars.

   **The test accounts** can use AI only while it is switched on for them in
   the back office, which lasts a day at a time. Together they may cost
   `AGENT_TEST_MONTHLY_BUDGET_USD` a month (default 3.00; 0 means no AI for
   them), inside the server's ceiling. Resetting them doesn't reset the count.
   Their runs are marked in Admin → Agent runs, and what they have written
   about a place is never shown to real people.

   **Selling extra research.** Create a one-off (not recurring) price in
   Paddle and set `PADDLE_PRICE_CREDITS=pri_...`, `PRICE_CREDITS` (what the
   page shows) and `AGENT_CREDIT_PACK_USD` (the model cost one pack adds;
   keep it below what you charge after Paddle's fee and tax). Add
   `transaction.completed` to the events of the webhook. The pack shows on
   the pricing page for people whose plan includes research, is used only
   once their month is spent, and doesn't expire. Try one purchase in the
   sandbox before selling it.

3. In the app, open **To do**, add your nationality and passport expiry,
   and tick **Research my upcoming trips**.
4. Try one run now instead of waiting for cron:

   ```sh
   docker compose exec web python manage.py run_agent --user <username> --force
   ```

   It prints what it cost; each run is also in the admin under **Agent
   runs**, with tokens and searches, and shared briefs under **Place briefs**
   (fix or delete a bad one there).

A run is due weekly, within the hour after a stay changes, or when someone
presses **Research now**; never above their monthly budget. With billing on,
it's a Plus feature. People can also skip it and ask Claude, through the
connector, to research a trip and save the findings (`save_finding`,
`save_place_brief`).

## Updating later

**With the shared-droplet install, pushes to `main` deploy themselves** once CI
passes (the `deploy` job in `.github/workflows/ci.yml`). It connects as
`travel-deploy`, whose key can only run `deploy/travel-deploy.sh`: back up,
move to the tested commit, rebuild, check health. Details of each run are in
`/var/log/travel-deploy.log` on the droplet (Actions logs are public). To pause
deploys, delete the repo's `DEPLOY_HOST` variable. After changing
`travel-deploy.sh` itself, run `setup-shared-droplet.sh` again to install it.

### Updates without downtime

Between the host's Caddy and the app sits a small second Caddy, the gate
(`deploy/gate/Caddyfile`, about 15 MB of memory). An update goes like this:

1. The new version is built while the running one answers.
2. It starts next to the running one and migrates the database. The gate
   sends each visit to a copy that answers, and tries the other when one
   refuses.
3. Once the new one answers `/healthz`, the old one finishes what it is doing
   and stops.

Two cases stop the old version first. The gate then holds visits, forms
included, for up to 30 seconds, which is normally enough, and shows a "back in
a minute" page after that:

- a migration the running code can't work beside: something removed, renamed
  or altered, or a new column that must be filled and has no `db_default`.
  `python manage.py migration_safety` says which, and the deploy asks it. A
  change that only adds (a table, a column that may be empty or has a
  `db_default`, an index) never needs it;
- less than 400 MB of free memory, since two copies run for a few seconds
  (one takes about 300 MB).

If the new version doesn't come up, the previous one keeps answering (or is
started again), its image gets its name back and the checkout returns to its
commit, so the next push starts clean. The deploy job fails and the log says
why. Migrations that already ran stay: the ones that run beside the old code
are harmless to it, and for the others the backup taken at the start of the
deploy is in `BACKUP_DIR`. The previous image is also kept as
`travel-web:previous` until the next deploy.

One thing can still slip through: a form sent in the very instant the old
copy shuts down, while both its workers are busy, gets the waiting page.

**Switching an existing droplet to this, once.** Until then updates work as
before, with the pause. Run the setup script again; it rewrites
`docker-compose.override.yml`, starts the gate and installs the new deploy
script. The app is down for about a minute, for the last time:

```sh
scp deploy/setup-shared-droplet.sh <user>@<ip>:
ssh -t <user>@<ip> sudo bash setup-shared-droplet.sh
```

To go back: put the old override back (the app on the port, no gate) and
`docker compose up -d`; the deploy script works with or without a gate.

```sh
cd /opt/travel
sudo tee docker-compose.override.yml > /dev/null <<'EOF'
services:
  web:
    ports:
      - "127.0.0.1:8001:8000"
  caddy:
    profiles: ["bundled-caddy"]
EOF
sudo docker compose up -d --remove-orphans
```

By hand:

```sh
cd /opt/travel && git pull && docker compose up -d --build
```

Connected apps stay connected across updates.

## What the checks cost

The checks run once on a pull request and once more on `main`, where the
deploy follows: about 19 billed minutes for a change to the code, and about
8 for a change to only `*.md`, `docs/` or `LICENSE`, which skips the slow
work but still deploys. A newer push to a pull request stops its older run.
A branch with no pull request is not checked. A public repository's minutes
are free; a private one on a free personal plan has 2,000 a month.

## If something goes wrong

| Symptom | Likely cause |
|---|---|
| Browser shows a certificate error | DNS not pointing at the droplet yet, or port 80 closed |
| Claude says it couldn't connect | `MCP_ENABLED` not set (step 6), or the site isn't reachable over HTTPS |
| Sign-in loops back to the login page | Wrong `DOMAIN` in `.env` (it must match the address exactly) |
| Claude can't see bookings or budgets | You didn't tick the budget box: disconnect, then connect again and tick it |
| `docker compose up` stops with "set POSTGRES_PASSWORD" | `.env` is missing or isn't in `/opt/travel` |
| Paid, but the plan still shows Free | Webhook not arriving: check the notification destination's URL and secret, and `docker compose logs web \| grep Paddle` |

## Letting other AI assistants connect

The connector is standard MCP with OAuth, so any assistant that supports
MCP can use it. For safety, an assistant can only register if the address
it sends people back to after they approve is on a list; that stops a
look-alike app from collecting approvals.

Allowed out of the box:

| Assistant | Address |
|---|---|
| Claude (web, desktop, mobile) | `https://claude.ai/api/mcp/auth_callback`, `https://claude.com/api/mcp/auth_callback` |
| ChatGPT | `https://chatgpt.com/connector_platform_oauth_redirect`, and `https://chatgpt.com/connector/oauth/<id>` |
| VS Code (GitHub Copilot) | `https://vscode.dev/redirect`, plus a loopback address |
| Apps on the person's own computer (Claude Code and other command-line agents) | any `http://localhost` or `127.0.0.1` address |

Only Claude has been tried against a running server. The ChatGPT and VS
Code addresses are from their documentation (December 2026) and have not
been tested end to end.

Not included, and why: **Cursor** registers three addresses at once, one of
them a `cursor://` link and one we could not confirm, and registration
here needs every address to be allowed; **Le Chat** and **Gemini** publish
no fixed address we could find; **Microsoft Copilot Studio** makes a
different address for every connector.

To add one, put its callback address (from its documentation, or shown in
its "add connector" screen) in `MCP_REDIRECT_URIS` in `.env`,
comma-separated and **including the defaults above**, since setting the
variable replaces them. `MCP_REDIRECT_PREFIXES` does the same for addresses
that end in an id. Add its site to `MCP_ALLOWED_ORIGINS` if it calls from a
browser. Then `docker compose up -d`. Only add addresses you have checked
belong to the assistant's maker.

## Wallet cards

A booking's or an event's page can offer "Add to Apple Wallet" and "Add to
Google Wallet". Each button stays hidden until its keys are in `.env`. The
card is Vagemo's own note of the plan, not a boarding pass or a ticket.
Never commit these files or paste them in a chat.

### Apple

Needs a paid Apple Developer membership and a Mac.

1. At developer.apple.com, open **Account**. Under **Membership details**,
   copy the **Team ID** to `APPLE_WALLET_TEAM_ID`.
2. **Certificates, Identifiers & Profiles > Identifiers > +**, choose **Pass
   Type IDs**, and register one, such as `pass.com.vagemo.plan`. Put it in
   `APPLE_WALLET_PASS_TYPE_ID`.
3. On the Mac, open **Keychain Access > Certificate Assistant > Request a
   Certificate From a Certificate Authority**, and save the request to disk.
4. **Certificates > +**, choose **Pass Type ID Certificate**, pick the
   identifier, upload the request, and download the certificate. Open it, so
   it goes into Keychain Access.
5. In Keychain Access, under **My Certificates**, export that certificate
   (with the key under it) as a `.p12` file. Give it a password of letters and
   digits, and put that in `APPLE_WALLET_P12_PASSWORD`.
6. `base64 -i pass.p12 | tr -d '\n' | pbcopy` copies the file as text. Paste it
   in `APPLE_WALLET_P12`.
7. From apple.com/certificateauthority, download **Worldwide Developer
   Relations - G4**. Do the same with it for `APPLE_WALLET_WWDR`.

The certificate runs out after about a year. The button then hides itself;
make a new one with steps 3 to 6. `wallet_check` shows the date.

### Google

1. At pay.google.com/business/console, sign up for the **Google Wallet API**
   and copy the **Issuer ID** to `GOOGLE_WALLET_ISSUER_ID`.
2. At console.cloud.google.com, make a project, enable the **Google Wallet
   API**, add a **service account**, and create a **JSON key** for it.
3. `base64 -i key.json | tr -d '\n' | pbcopy`, and paste it in
   `GOOGLE_WALLET_KEY`.
4. Back in the Wallet console, under **Users**, invite the service account's
   email address as a **Developer**.
5. Until Google approves the issuer (**Request publishing access**), only test
   accounts named in the console can add a card.

Tapping the Google button sends that card's text to Google. Say so in the
privacy policy before turning it on.

### Then

```
docker compose up -d
docker compose exec web python manage.py wallet_check
```

## Net worth (off until you switch it on)

A private page for the people you invite, kept in a folder of its own
(`freedom/`). It needs two things: a key on the server, and an invitation. Until
both are there it doesn't exist for anyone: its addresses answer "not found", and
no menu, search, connected app or public list mentions it.

### Switch it on

This makes the key on the server and puts it in `.env` without showing it. It
stops if there is one already:

```sh
cd /opt/travel
sudo sh -c '
  if grep -q "^PRIVATE_MONEY_KEY=." .env; then echo "There is a key already. Nothing changed."; exit 1; fi
  key=$(docker compose exec -T web python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
  if [ ${#key} -ne 44 ]; then echo "No key was made. Nothing changed."; exit 1; fi
  printf "\nPRIVATE_MONEY_KEY=%s\n" "$key" >> .env && echo "Key added."
'
sudo docker compose up -d web
sudo docker compose exec web python manage.py shell -c "from freedom import seal; print('on' if seal.key_fits() else 'off')"
```

The last line should say `on`. Then open the back office, find the account and
tick "Net worth and freedom goal". Only that page can: a connected app can't.

An app that is connected already doesn't get to the page. To let one, connect it
again and tick the box for it.

### The key

- Names, notes and amounts are sealed with it, so a backup alone shows none of
  them. Dates, currencies and kinds of account are not sealed.
- **Lose the key and they are gone.** No one can bring them back. Keep a copy
  where you keep passwords, and not beside the backups, which it would open.
  To read it once for that: `sudo grep ^PRIVATE_MONEY_KEY /opt/travel/.env`.
  Don't paste it into a chat.
- Don't change it. With another key the page says that it can't open the figures,
  and saves nothing. Put the first one back and everything is there again.
- Restoring a backup on a new server needs the same key in its `.env`.

The list of vaccinations is sealed with the same key ("Vaccinations", below), so
all of the above holds for that too.

### Switch it off, or take it out

Taking the tick away in the back office closes the page at once and keeps what
is stored. So does removing the key, but that closes the vaccinations as well.

To take it out for good, for instance before handing the app to someone else:

1. Each person downloads what they want to keep (profile, "Download everything").
2. Drop its tables, on the server, while its code is still there:
   `sudo docker compose exec web python manage.py migrate freedom zero`
3. In the code, delete `freedom/`, `frontend/src/freedom/` and the `"freedom"`
   line of `INSTALLED_APPS`, and deploy. Nothing else names it; the setting
   `PRIVATE_MONEY_KEY` in `config/settings/base.py` stays: vaccinations use it.
4. If vaccinations are off as well, delete the `PRIVATE_MONEY_KEY` line from
   `.env`, and your copy of the key.
   Older backups still hold the sealed rows, which nothing opens any more.
   Delete those backups as well if they are part of what is handed over.

## Vaccinations

Each traveller's own list of vaccinations, and what their coming trips ask for.
It needs the key made under "Net worth", and `VACCINATIONS_ENABLED` not to be 0.
Until then it doesn't exist for anyone: no page, no menu item, no
connected app's tool, and the research agent isn't asked about it. Nothing is
ever stored unsealed instead.

- The whole record is sealed, down to which vaccine it is. With another key the
  page says that the list can't be opened, and nothing is shown or saved.
- `VACCINATIONS_ENABLED=0` in `.env`, then `sudo docker compose up -d web`,
  switches it off and keeps what is stored. People's downloads still have it.
- What each country asks for is looked up during the normal research runs, for up
  to `AGENT_VACCINES_PER_RUN` countries at a time (4), again after
  `AGENT_VACCINES_DAYS` (60).

## Visas

The visas each traveller holds, for themself and their contacts, and the days
they have left. It needs the same key as vaccinations, and `VISAS_ENABLED` not to
be 0. Until then it doesn't exist for anyone. The visas are sealed with that key.
`VISAS_ENABLED=0` in `.env`, then `sudo docker compose up -d web`, switches it off and keeps
what is stored; people's downloads still have it. The privacy page says that
visas are kept.

Whether a coming trip needs a visa stands on a rule for each destination and
passport country, looked up during the normal research runs: up to
`AGENT_VISAS_PER_RUN` at a time (4), again after `AGENT_VISAS_DAYS` (30). The
agent gets the two countries, never whose trip it is or which visas are held.

The to-do list says when to apply. Where a visa held or a contact is involved,
the stored to-do, the emails and the notifications only say that a travel
document needs a look; the owner's own pages add the rest.

Never in it: passport, visa and application numbers, or files.

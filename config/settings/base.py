"""Settings shared by every environment.

Everything that differs between machines comes from environment variables, so
no secret lives in the repository. See `.env.example` for the full list.
"""

import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

from config import sentry

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
DEBUG = env_bool("DJANGO_DEBUG")
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")
# Absolute links in emails sent from cron jobs, where there is no request.
SITE_URL = os.environ.get("SITE_URL", "http://localhost:8000").rstrip("/")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "allauth",
    "allauth.account",
    "allauth.mfa",
    "anymail",
    "oauth2_provider",
    "travel",
    "freedom",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "travel.middleware.Headers",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "travel.wall.Wall",
    "travel.language.Language",
    "travel.campaign.Campaign",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "travel.middleware.SentryUser",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "travel.context_processors.site",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# DATABASE_URL, e.g. postgres://travel:pw@db:5432/travel. Defaults to SQLite.
DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=600,
    )
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

LANGUAGE_CODE = "en-gb"
# Everything is written in English and translated into the rest. Each name is in
# its own language. To add one, see "Languages" in frontend/README.md.
LANGUAGES = [("en-gb", "English"), ("fr", "Français"), ("es", "Español"), ("ar", "العربية")]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = os.environ.get("DJANGO_TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
# The React app, built by Vite (frontend/): see travel/assets.py. In development,
# set VITE_DEV_SERVER=http://localhost:5173 and run `npm run dev` in frontend/.
FRONTEND_DIST = BASE_DIR / "frontend" / "dist" / "app"
VITE_DEV_SERVER = os.environ.get("VITE_DEV_SERVER", "").rstrip("/")
STATICFILES_DIRS = [BASE_DIR / "static"]
if FRONTEND_DIST.is_dir():
    STATICFILES_DIRS.append(("app", FRONTEND_DIST))
STATIC_ROOT = BASE_DIR / "staticfiles"

# Uploaded files (receipts on group trips). Never served directly: the view
# that sends one checks the reader is on the trip. Keep this folder on a
# volume and in the backups.
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT") or BASE_DIR / "media")
DATA_UPLOAD_MAX_MEMORY_SIZE = 32 * 1024 * 1024  # three receipts of 10 MB each


DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# The app's name in page titles, the nav and email subjects: "Travel" for a
# personal instance, "Vagemo" for the public trial.
SITE_NAME = os.environ.get("SITE_NAME", "Travel").strip() or "Travel"
# The public homepage (site/), when there is one, e.g. https://vagemo.com. Its
# waiting-list form posts to /newsletter/, which is off without this.
HOME_URL = os.environ.get("HOME_URL", "").strip().rstrip("/")
# Where people can write to (shown on the contact and legal pages). Vagemo's own
# address, and the name below, only where the site is Vagemo itself, not on another copy of it.
VAGEMO = SITE_URL == "https://app.vagemo.com" or HOME_URL == "https://vagemo.com"
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "").strip() or (
    "hello@vagemo.com" if VAGEMO else ""
)
# Who runs the site, as named on the contact page, in the terms and the privacy policy.
LEGAL_OPERATOR = os.environ.get("LEGAL_OPERATOR", "").strip() or (
    "Joshua Beretta" if VAGEMO else ""
)

# --- Auth (django-allauth): see travel.adapters ---
LOGIN_URL = "account_login"
LOGIN_REDIRECT_URL = "travel:timeline"
ACCOUNT_LOGOUT_REDIRECT_URL = "account_login"
ACCOUNT_ADAPTER = "travel.adapters.InviteOnlyAccountAdapter"
ACCOUNT_LOGIN_METHODS = {"username", "email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "username*", "password1*"]
ACCOUNT_LOGOUT_ON_GET = False
ACCOUNT_FORMS = {"signup": "travel.forms_account.SignupForm"}
ACCOUNT_SIGNUP_REDIRECT_URL = "travel:welcome"

# "invite": people can join only through an invite link from an existing
# user. "closed": no invites either; accounts are made in the admin.
# "open": anyone can sign up, and must confirm their email address first
# (invite links still work and skip that step).
SIGNUP_MODE = os.environ.get("SIGNUP_MODE", "invite").strip().lower()
if SIGNUP_MODE not in {"invite", "closed", "open"}:
    raise ImproperlyConfigured("SIGNUP_MODE must be 'invite', 'closed' or 'open'.")
# With open sign-up, everyone must confirm their address before signing in,
# including existing accounts the first time (so set up email first).
ACCOUNT_EMAIL_VERIFICATION = "mandatory" if SIGNUP_MODE == "open" else "none"
INVITE_DAYS = 14
INVITE_MAX_PENDING = 20

# --- Two-factor login (allauth.mfa) ---
MFA_SUPPORTED_TYPES = ["totp", "recovery_codes"]
MFA_TOTP_ISSUER = os.environ.get("MFA_TOTP_ISSUER", SITE_NAME)

# --- Email ---
# EMAIL_PROVIDER picks the backend:
#   console (default): print emails to the log, for development
#   smtp: EMAIL_HOST, EMAIL_PORT, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD
#   postmark | resend | sendgrid | mailgun | brevo: an API provider via
#     django-anymail, with its key in EMAIL_API_KEY
EMAIL_PROVIDER = os.environ.get("EMAIL_PROVIDER", "console").strip().lower()
_ANYMAIL_BACKENDS = {
    "postmark": ("anymail.backends.postmark.EmailBackend", "POSTMARK_SERVER_TOKEN"),
    "resend": ("anymail.backends.resend.EmailBackend", "RESEND_API_KEY"),
    "sendgrid": ("anymail.backends.sendgrid.EmailBackend", "SENDGRID_API_KEY"),
    "mailgun": ("anymail.backends.mailgun.EmailBackend", "MAILGUN_API_KEY"),
    "brevo": ("anymail.backends.brevo.EmailBackend", "BREVO_API_KEY"),
}
ANYMAIL = {}
if EMAIL_PROVIDER in _ANYMAIL_BACKENDS:
    EMAIL_BACKEND, _key_setting = _ANYMAIL_BACKENDS[EMAIL_PROVIDER]
    ANYMAIL[_key_setting] = os.environ.get("EMAIL_API_KEY", "")
    if EMAIL_PROVIDER == "mailgun":
        ANYMAIL["MAILGUN_SENDER_DOMAIN"] = os.environ.get("MAILGUN_SENDER_DOMAIN", "")
elif EMAIL_PROVIDER == "smtp":
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
elif EMAIL_PROVIDER == "console":
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
else:
    raise ValueError(f"Unknown EMAIL_PROVIDER {EMAIL_PROVIDER!r}")
# All mail passes the wall around made-up test accounts first (travel/wall.py).
WALLED_EMAIL_BACKEND = EMAIL_BACKEND
EMAIL_BACKEND = "travel.wall.Mail"
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "").strip() or (
    "Vagemo <notifications@vagemo.com>" if VAGEMO else "Travel <travel@localhost>"
)
# Where a reply to that mail goes (travel/mail.py): people, not the sending address.
EMAIL_REPLY_TO = os.environ.get("EMAIL_REPLY_TO", "").strip() or CONTACT_EMAIL
SERVER_EMAIL = os.environ.get("SERVER_EMAIL", DEFAULT_FROM_EMAIL)
EMAIL_SUBJECT_PREFIX = f"[{SITE_NAME}] "
ACCOUNT_EMAIL_SUBJECT_PREFIX = f"[{SITE_NAME}] "
# Server errors (HTTP 500) are emailed here: "Name <a@b.c>, Other <d@e.f>"
ADMINS = [
    (addr.split("<")[0].strip() or addr, addr.split("<")[-1].rstrip(">").strip())
    for addr in env_list("DJANGO_ADMINS")
]
# Who hears about new waiting-list entries and new accounts: "a@b.c, d@e.f".
# Defaults to the DJANGO_ADMINS addresses; with neither, the superusers hear
# at the address on their account (travel/notify.py).
# Claim documents are encrypted where they are kept (travel/vault.py). A Fernet
# key of its own; without one the key is derived from the secret key, and
# changing either makes the stored files unreadable.
CLAIMS_FILE_KEY = os.environ.get("CLAIMS_FILE_KEY", "")
# Net worth and the freedom goal (freedom/) are off without a Fernet key of
# their own: names and amounts are sealed with it, and losing it loses them.
PRIVATE_MONEY_KEY = os.environ.get("PRIVATE_MONEY_KEY", "").strip()
# Travel vaccinations (travel/vaccines.py): this can switch them off, and they
# need the key above too, since they are sealed with it. Never kept unsealed.
VACCINATIONS_ENABLED = env_bool("VACCINATIONS_ENABLED", True)
# The visas a traveller holds (travel/held_visas.py): the same. This can switch
# them off, and they are sealed with that key.
VISAS_ENABLED = env_bool("VISAS_ENABLED", True)
# Web push (travel/push.py) makes its own key pair from the secret key. To use
# another, set the private one (`python manage.py push_keys` prints a pair); the
# public one is worked out from it. The subject is how a push service reaches
# us: a mailto: or https: address, by default the address mail is sent from.
VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")
VAPID_SUBJECT = os.environ.get("VAPID_SUBJECT", "")
SIGNUP_ALERTS_TO = env_list("SIGNUP_ALERTS_TO") or [addr for _, addr in ADMINS]

# --- Claude connector: MCP server with OAuth (django-oauth-toolkit) ---
# Off unless MCP_ENABLED is set. When off, /mcp and client registration 404,
# so nobody can connect an assistant to the site.
MCP_ENABLED = env_bool("MCP_ENABLED")
# Where an OAuth client may send people back to after they approve access.
# Only these are accepted at registration, so a look-alike app can't collect
# approvals: the published callbacks of Claude, ChatGPT and VS Code (GitHub
# Copilot), plus loopback callbacks for apps on the person's own computer
# (Claude Code, VS Code, command-line agents) when MCP_ALLOW_LOOPBACK is on.
# To add another assistant, see "Letting other AI assistants connect" in
# docs/DEPLOY.md.
MCP_REDIRECT_URIS = env_list(
    "MCP_REDIRECT_URIS",
    "https://claude.ai/api/mcp/auth_callback,https://claude.com/api/mcp/auth_callback,"
    "https://chatgpt.com/connector_platform_oauth_redirect,"
    "https://vscode.dev/redirect",
)
# Callbacks that end in an id of the assistant's own making: the address must
# start with one of these and continue with one path segment of letters,
# digits, "-" or "_". ChatGPT gives each connector its own.
MCP_REDIRECT_PREFIXES = env_list("MCP_REDIRECT_PREFIXES", "https://chatgpt.com/connector/oauth/")
MCP_ALLOW_LOOPBACK = env_bool("MCP_ALLOW_LOOPBACK", True)
# The most connector requests one account may make in an hour; 0 for no limit.
MCP_CALLS_AN_HOUR = int(os.environ.get("MCP_CALLS_AN_HOUR", "1200"))
# Browsers that may call /mcp directly (DNS-rebinding check). Server-to-server
# calls, like Claude's, send no Origin header and are not affected.
MCP_ALLOWED_ORIGINS = env_list(
    "MCP_ALLOWED_ORIGINS", "https://claude.ai,https://claude.com,https://chatgpt.com"
)

OAUTH2_PROVIDER = {
    "SCOPES": {
        "read": "See your trips and what people you follow share with you",
        "write": "Add and change your own trips",
        "budget": "See and change your bookings, budgets and spending",
        # "office", for people who run the site, is in travel/scopes.py: not listed here.
    },
    "DEFAULT_SCOPES": ["read"],
    "SCOPES_BACKEND_CLASS": "travel.scopes.Scopes",
    "PKCE_REQUIRED": True,
    "ACCESS_TOKEN_EXPIRE_SECONDS": 3600,
    "REFRESH_TOKEN_EXPIRE_SECONDS": 60 * 60 * 24 * 60,
    "ROTATE_REFRESH_TOKEN": True,
    "REFRESH_TOKEN_REUSE_PROTECTION": True,
    "AUTHORIZATION_CODE_EXPIRE_SECONDS": 120,
    # Only the authorization-code flow, for public clients with PKCE.
    "OAUTH2_RESPONSE_TYPES_SUPPORTED": ["code"],
    "OAUTH2_GRANT_TYPES_SUPPORTED": ["authorization_code", "refresh_token"],
    "OAUTH2_TOKEN_ENDPOINT_AUTH_METHODS_SUPPORTED": [
        "none",
        "client_secret_post",
        "client_secret_basic",
    ],
    # The safer behaviour that becomes the default in django-oauth-toolkit 4:
    # S256 only, no tokens in URLs, `iss` on redirects, tokens hashed at rest.
    "COMPLIANT_BCP_RFC9700_IMPLICIT_GRANT": True,
    "COMPLIANT_BCP_RFC9700_PASSWORD_GRANT": True,
    "COMPLIANT_BCP_RFC9700_PKCE_METHOD": True,
    "COMPLIANT_BCP_RFC9700_ACCESS_TOKEN_TRANSPORT": True,
    "COMPLIANT_BCP_RFC9700_AUTHZ_RESPONSE_ISS": True,
    "COMPLIANT_BCP_RFC9700_TOKEN_STORAGE": True,
    # Dynamic client registration (RFC 7591), which is how Claude signs up.
    # Anyone may register a client, but only with an allowed redirect URI,
    # and a client can do nothing until a signed-in user approves it.
    "DCR_ENABLED": MCP_ENABLED,
    "DCR_REGISTRATION_PERMISSION_CLASSES": ("travel.mcp_auth.AllowedRedirectsDCRPermission",),
    "OAUTH2_PROTECTED_RESOURCE_NAME": "Vagemo",
}

# --- Geocoding ---
# Photon (komoot) is free and keyless. Their fair-use policy asks for a
# descriptive User-Agent; set GEOCODER_USER_AGENT to include a contact URL.
GEOCODER_URL = os.environ.get("GEOCODER_URL", "https://photon.komoot.io/api/")
# Position to city, for "use my approximate location" (travel.now.locate).
GEOCODER_REVERSE_URL = os.environ.get("GEOCODER_REVERSE_URL", "https://photon.komoot.io/reverse")
GEOCODER_USER_AGENT = os.environ.get(
    "GEOCODER_USER_AGENT", "travel-planner/0.1 (self-hosted; https://github.com/)"
)
# With a Geoapify key the place lookup uses Geoapify instead (free plan: 3,000
# credits a day, one per request). The limit below stops short of that.
GEOAPIFY_API_KEY = os.environ.get("GEOAPIFY_API_KEY", "").strip()
GEOAPIFY_DAILY_LIMIT = int(os.environ.get("GEOAPIFY_DAILY_LIMIT", "2800"))
GEOCODER_TIMEOUT = float(os.environ.get("GEOCODER_TIMEOUT", "6"))
# Seconds before the one second try when the geocoder times out or errs.
GEOCODER_RETRY_PAUSE = float(os.environ.get("GEOCODER_RETRY_PAUSE", "1"))

# Cards for Apple Wallet and Google Wallet (travel/wallet.py). Each is off until
# its keys are set. The files are given as base64 text, so they fit in .env.
APPLE_WALLET_PASS_TYPE_ID = os.environ.get("APPLE_WALLET_PASS_TYPE_ID", "").strip()
APPLE_WALLET_TEAM_ID = os.environ.get("APPLE_WALLET_TEAM_ID", "").strip()
APPLE_WALLET_P12 = os.environ.get("APPLE_WALLET_P12", "").strip()
APPLE_WALLET_P12_PASSWORD = os.environ.get("APPLE_WALLET_P12_PASSWORD", "")
APPLE_WALLET_WWDR = os.environ.get("APPLE_WALLET_WWDR", "").strip()
GOOGLE_WALLET_ISSUER_ID = os.environ.get("GOOGLE_WALLET_ISSUER_ID", "").strip()
GOOGLE_WALLET_KEY = os.environ.get("GOOGLE_WALLET_KEY", "").strip()

# Exchange rates for budget totals: daily ECB reference rates via
# Frankfurter (free, no key). Each day is fetched once and kept.
FX_RATES_URL = os.environ.get("FX_RATES_URL", "https://api.frankfurter.dev/v1")
FX_TIMEOUT = float(os.environ.get("FX_TIMEOUT", "6"))
# A second source of daily rates, for the currencies the first doesn't publish
# (the ECB lists about thirty). Off when empty. A URL with {date} (YYYY-MM-DD)
# in it that answers {"eur": {"usd": 1.07, "gel": 2.75, ...}}, per euro.
FX_SECOND_URL = os.environ.get("FX_SECOND_URL", "")

# One line per record on stdout (docker compose logs web). App events are
# logged by "travel.*" loggers as "what happened key=value ...", with ids,
# never names, emails or places.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "line": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "line"}},
    "root": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")},
    "loggers": {
        # Every 4xx is already in the access log.
        "django.request": {"level": "ERROR"},
    },
}

# --- Billing (Paddle), for the public trial. Off unless BILLING_ENABLED is
# set: then every account has every feature, as before. See travel.billing.
BILLING_ENABLED = env_bool("BILLING_ENABLED")
PADDLE_ENV = os.environ.get("PADDLE_ENV", "sandbox").strip().lower()
if PADDLE_ENV not in {"sandbox", "live"}:
    raise ImproperlyConfigured("PADDLE_ENV must be 'sandbox' or 'live'.")
PADDLE_CLIENT_TOKEN = os.environ.get("PADDLE_CLIENT_TOKEN", "")  # public, for Paddle.js
PADDLE_API_KEY = os.environ.get("PADDLE_API_KEY", "")
PADDLE_WEBHOOK_SECRET = os.environ.get("PADDLE_WEBHOOK_SECRET", "")
# Paddle price ids for each plan and period. A price that isn't set isn't on
# sale. PADDLE_PRICE_MONTHLY and _YEARLY are the old names for Plus.
PADDLE_PRICES = {
    "plus": {
        "monthly": os.environ.get("PADDLE_PRICE_PLUS_MONTHLY", "")
        or os.environ.get("PADDLE_PRICE_MONTHLY", ""),
        "yearly": os.environ.get("PADDLE_PRICE_PLUS_YEARLY", "")
        or os.environ.get("PADDLE_PRICE_YEARLY", ""),
    },
    "max": {
        "monthly": os.environ.get("PADDLE_PRICE_MAX_MONTHLY", ""),
        "yearly": os.environ.get("PADDLE_PRICE_MAX_YEARLY", ""),
    },
}
# What the pricing page says each plan costs. Keep in step with Paddle.
PRICE_CURRENCY = os.environ.get("PRICE_CURRENCY", "EUR").strip().upper()
PLAN_PRICES = {
    "plus": {
        "monthly": float(os.environ.get("PRICE_PLUS_MONTHLY", "6")),
        "yearly": float(os.environ.get("PRICE_PLUS_YEARLY", "48")),
    },
    "max": {
        "monthly": float(os.environ.get("PRICE_MAX_MONTHLY", "15")),
        "yearly": float(os.environ.get("PRICE_MAX_YEARLY", "120")),
    },
}
FREE_FOLLOW_LIMIT = int(os.environ.get("FREE_FOLLOW_LIMIT", "5"))

# Research agent (milestone G; travel/agent.py). Off unless AGENT_ENABLED=1
# and ANTHROPIC_API_KEY is set (read by the anthropic SDK from the
# environment; never put it in a file in the repo). The local checks (Schengen,
# passport) need neither and are on for everyone.
AGENT_ENABLED = env_bool("AGENT_ENABLED")
AGENT_MODEL = os.environ.get("AGENT_MODEL", "claude-sonnet-5-6")
AGENT_EFFORT = os.environ.get("AGENT_EFFORT", "high")  # low, medium, high, xhigh
# On Free only the assistant spends, and only this much.
# The most one piece of research may cost: past it no further call is made, and
# while one runs this much of the month counts as taken.
AGENT_RUN_MAX_USD = float(os.environ.get("AGENT_RUN_MAX_USD", "0.75"))
# Of that, what is kept for the call that writes the to-do list and the briefs,
# after the visa and vaccination rules were looked up; and what one look-up of
# rules is reckoned at before any has shown what it costs.
AGENT_MAIN_RESERVE_USD = float(os.environ.get("AGENT_MAIN_RESERVE_USD", "0.30"))
AGENT_RULE_CALL_USD = float(os.environ.get("AGENT_RULE_CALL_USD", "0.12"))
AGENT_RULE_EFFORT = os.environ.get("AGENT_RULE_EFFORT", "medium")
AGENT_FREE_MONTHLY_BUDGET_USD = float(os.environ.get("AGENT_FREE_MONTHLY_BUDGET_USD", "0.25"))
AGENT_MONTHLY_BUDGET_USD = float(os.environ.get("AGENT_MONTHLY_BUDGET_USD", "2.00"))
# On the Max plan: checked daily, with more to spend.
AGENT_MAX_MONTHLY_BUDGET_USD = float(os.environ.get("AGENT_MAX_MONTHLY_BUDGET_USD", "5.00"))
# A ceiling on what everyone's research may cost in a calendar month, in USD.
# 0 is no ceiling. When it is reached, research stops for everyone until the 1st.
AGENT_GLOBAL_MONTHLY_BUDGET_USD = float(os.environ.get("AGENT_GLOBAL_MONTHLY_BUDGET_USD", "0"))
# What all the made-up test accounts together may cost in a month, inside the
# ceiling above, while AI is switched on for them in the back office. 0 = none.
AGENT_TEST_MONTHLY_BUDGET_USD = float(os.environ.get("AGENT_TEST_MONTHLY_BUDGET_USD", "3.00"))
# Extra research, bought once (a Paddle one-off price): what a pack adds to the
# buyer's allowance in USD of model cost, and the price shown for it.
AGENT_CREDIT_PACK_USD = float(os.environ.get("AGENT_CREDIT_PACK_USD", "3.00"))
PADDLE_PRICE_CREDITS = os.environ.get("PADDLE_PRICE_CREDITS", "")
PRICE_CREDITS = float(os.environ.get("PRICE_CREDITS", "5"))
# Featuring an event, for providers (travel.providers): a one-off Paddle price
# that buys FEATURE_DAYS days. PRICE_FEATURE is only what the page shows.
PADDLE_PRICE_FEATURE = os.environ.get("PADDLE_PRICE_FEATURE", "")
PRICE_FEATURE = float(os.environ.get("PRICE_FEATURE", "29"))
FEATURE_DAYS = int(os.environ.get("FEATURE_DAYS", "30"))
# Demand totals (travel.insights) leave out any group smaller than this.
INSIGHTS_MIN_GROUP = int(os.environ.get("INSIGHTS_MIN_GROUP", "5"))
# Ideas for the bucket list are quick and use no web search.
AGENT_IDEAS_EFFORT = os.environ.get("AGENT_IDEAS_EFFORT", "medium")
AGENT_MAX_SEARCHES = int(os.environ.get("AGENT_MAX_SEARCHES", "12"))
AGENT_BRIEFS_PER_RUN = int(os.environ.get("AGENT_BRIEFS_PER_RUN", "2"))
# Countries whose vaccination rules one run looks up, and refresh after.
AGENT_VACCINES_PER_RUN = int(os.environ.get("AGENT_VACCINES_PER_RUN", "4"))
AGENT_VACCINES_DAYS = int(os.environ.get("AGENT_VACCINES_DAYS", "60"))
# The same for visa rules, one for each destination and passport.
AGENT_VISAS_PER_RUN = int(os.environ.get("AGENT_VISAS_PER_RUN", "4"))
AGENT_VISAS_DAYS = int(os.environ.get("AGENT_VISAS_DAYS", "30"))
# The rules are looked up apart from the rest, a few at a time: how many searches
# one such call may make, and how long a try that found nothing stands.
AGENT_RULE_SEARCHES = int(os.environ.get("AGENT_RULE_SEARCHES", "6"))
AGENT_RULES_RETRY_DAYS = int(os.environ.get("AGENT_RULES_RETRY_DAYS", "7"))
AGENT_BRIEF_DAYS = int(os.environ.get("AGENT_BRIEF_DAYS", "90"))  # refresh after
AGENT_RUN_DAYS = int(os.environ.get("AGENT_RUN_DAYS", "7"))  # full run at most this often
# What's on: how far ahead events are looked for, how many city-months one
# hourly run researches, and the most in a calendar month.
# Partner links (travel/affiliate.py): a name and an https address template
# per kind, with {city}, {country}, {checkin} and {checkout}. A kind with
# either left empty is not offered.
AFFILIATE_LINKS = {
    kind: (
        os.environ.get(f"AFFILIATE_{kind.upper()}_NAME", "").strip(),
        os.environ.get(f"AFFILIATE_{kind.upper()}_URL", "").strip(),
    )
    for kind in ("lodging", "activities", "insurance")
}
EVENTS_HORIZON_DAYS = int(os.environ.get("EVENTS_HORIZON_DAYS", "120"))
EVENTS_PER_RUN = int(os.environ.get("EVENTS_PER_RUN", "1"))
EVENTS_PER_MONTH = int(os.environ.get("EVENTS_PER_MONTH", "150"))
# The assistant page (travel/assistant.py). Uses the research agent's switch,
# key and budgets; these are its own model and limits.
ASSISTANT_MODEL = os.environ.get("ASSISTANT_MODEL", AGENT_MODEL)
ASSISTANT_EFFORT = os.environ.get("ASSISTANT_EFFORT", "medium")
# What reads a photo or document sent to it (travel/file_reader.py): a small
# model, and the assistant's own only when that one makes nothing of a file.
FILE_READER_MODEL = os.environ.get("FILE_READER_MODEL", "claude-haiku-5-5")
ASSISTANT_MAX_STEPS = int(os.environ.get("ASSISTANT_MAX_STEPS", "8"))  # model calls a question
ASSISTANT_TURN_USD = float(os.environ.get("ASSISTANT_TURN_USD", "0.50"))  # most one may cost
# On Plus the limits are lower (Max, staff and everyone while billing is off
# get the ones above). The month's budget is the research agent's, per plan.
ASSISTANT_PLUS_TURN_USD = float(os.environ.get("ASSISTANT_PLUS_TURN_USD", "0.20"))
ASSISTANT_PLUS_CONTEXT_TOKENS = int(os.environ.get("ASSISTANT_PLUS_CONTEXT_TOKENS", "40000"))
# And on Free lower again.
ASSISTANT_FREE_TURN_USD = float(os.environ.get("ASSISTANT_FREE_TURN_USD", "0.05"))
ASSISTANT_FREE_CONTEXT_TOKENS = int(os.environ.get("ASSISTANT_FREE_CONTEXT_TOKENS", "20000"))
# A conversation this large must be started over (tokens in its last request).
ASSISTANT_CONTEXT_TOKENS = int(os.environ.get("ASSISTANT_CONTEXT_TOKENS", "120000"))
# Pasting a booking confirmation (travel/paste.py). Off unless PASTE_ENABLED is
# set; uses the research agent's switch, key, model and budgets.
PASTE_ENABLED = env_bool("PASTE_ENABLED")
# What the assistant is called: in a group trip's feed (@Vee), on its
# button, and at the foot of every email.
ASSISTANT_NAME = "Vee"
# Place guides (travel/guides.py): refreshed after this many days.
GUIDE_DAYS = int(os.environ.get("GUIDE_DAYS", "365"))
# In a group trip the organiser's budget pays; this is the most one trip may
# use of it in a month.
ASSISTANT_TRIP_MONTHLY_USD = float(os.environ.get("ASSISTANT_TRIP_MONTHLY_USD", "1.00"))
AGENT_HORIZON_DAYS = int(os.environ.get("AGENT_HORIZON_DAYS", "270"))  # stays this far ahead

# --- Error reporting (Sentry). Off unless SENTRY_DSN is set; see config/sentry.py.
# What pages may load, told to the browser (travel.middleware.Headers).
CSP_MODE = os.environ.get("CSP_MODE", "enforce").strip().lower()
if CSP_MODE not in {"enforce", "report", "off"}:
    raise ImproperlyConfigured("CSP_MODE must be 'enforce', 'report' or 'off'.")

sentry.init()

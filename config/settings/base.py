"""Settings shared by every environment.

Everything that differs between machines comes from environment variables, so
no secret lives in the repository. See `.env.example` for the full list.
"""

import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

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
    "travel",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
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
                "travel.context_processors.follow_requests",
                "travel.context_processors.overlap_badge",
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
TIME_ZONE = os.environ.get("DJANGO_TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Auth (django-allauth), invite-only: see travel.adapters ---
LOGIN_URL = "account_login"
LOGIN_REDIRECT_URL = "travel:timeline"
ACCOUNT_LOGOUT_REDIRECT_URL = "account_login"
ACCOUNT_ADAPTER = "travel.adapters.InviteOnlyAccountAdapter"
ACCOUNT_LOGIN_METHODS = {"username", "email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "username*", "password1*", "password2*"]
ACCOUNT_EMAIL_VERIFICATION = "none"
ACCOUNT_LOGOUT_ON_GET = False

# "invite": people can join only through an invite link from an existing
# user. "closed": no invites either; accounts are made in the admin.
SIGNUP_MODE = os.environ.get("SIGNUP_MODE", "invite").strip().lower()
if SIGNUP_MODE not in {"invite", "closed"}:
    raise ImproperlyConfigured("SIGNUP_MODE must be 'invite' or 'closed'.")
INVITE_DAYS = 14
INVITE_MAX_PENDING = 20

# --- Two-factor login (allauth.mfa) ---
MFA_SUPPORTED_TYPES = ["totp", "recovery_codes"]
MFA_TOTP_ISSUER = os.environ.get("MFA_TOTP_ISSUER", "Travel planner")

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
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "Travel <travel@localhost>")
SERVER_EMAIL = os.environ.get("SERVER_EMAIL", DEFAULT_FROM_EMAIL)
EMAIL_SUBJECT_PREFIX = "[Travel] "
ACCOUNT_EMAIL_SUBJECT_PREFIX = "[Travel] "
# Server errors (HTTP 500) are emailed here: "Name <a@b.c>, Other <d@e.f>"
ADMINS = [
    (addr.split("<")[0].strip() or addr, addr.split("<")[-1].rstrip(">").strip())
    for addr in env_list("DJANGO_ADMINS")
]

# --- Geocoding ---
# Photon (komoot) is free and keyless. Their fair-use policy asks for a
# descriptive User-Agent; set GEOCODER_USER_AGENT to include a contact URL.
GEOCODER_URL = os.environ.get("GEOCODER_URL", "https://photon.komoot.io/api/")
GEOCODER_USER_AGENT = os.environ.get(
    "GEOCODER_USER_AGENT", "travel-planner/0.1 (self-hosted; https://github.com/)"
)
GEOCODER_TIMEOUT = float(os.environ.get("GEOCODER_TIMEOUT", "6"))

# --- Map ---
MAP_STYLE_URL = os.environ.get("MAP_STYLE_URL", "https://tiles.openfreemap.org/styles/liberty")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")},
}

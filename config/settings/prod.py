"""Production: behind Caddy, which terminates TLS. All config from env vars."""

import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import EMAIL_PROVIDER, SECRET_KEY, env_bool

DEBUG = False

if not SECRET_KEY:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set in production.")

if EMAIL_PROVIDER not in {"console", "smtp"} and not os.environ.get("EMAIL_API_KEY"):
    raise ImproperlyConfigured(f"EMAIL_PROVIDER={EMAIL_PROVIDER} needs EMAIL_API_KEY.")

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
# Caddy talks to the container over plain HTTP on the internal network.
SECURE_REDIRECT_EXEMPT = [r"^healthz$"]
# Sign-in limits count by visitor. Without this every visitor had the
# proxy's address, so they shared one allowance: a few wrong passwords from
# anyone held up sign-in for everyone. One proxy (Caddy) stands in front.
ALLAUTH_TRUSTED_PROXY_COUNT = int(os.environ.get("TRUSTED_PROXY_COUNT", "1"))
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
# Thirty days by default; a year (31536000) is the usual end state.
SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "2592000"))
# Covers only subdomains of the app's own host, not the parent domain.
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
# Preloading is a one-way door for a whole domain; not wanted here.
# W008: http redirect URIs are allowed, but only loopback ones for Claude
# Code get past registration (travel.mcp_auth.redirect_allowed).
SILENCED_SYSTEM_CHECKS = ["security.W021", "oauth2_provider.W008"]
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

# One cache for every worker and scheduled job, kept in the database: the
# hourly limits (connector, boards, sign-up form) and the day's count of paid
# place lookups were counted per process before, so each worker and each
# scheduled job had its own allowance, forgotten at every restart.
# deploy/entrypoint.sh makes the table.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "django_cache",
        "OPTIONS": {"MAX_ENTRIES": 20000},
    }
}

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}


def _never_changes(path, url):
    """Files that can be cached for good: Vite's (named by content) and the
    copies Django's manifest storage names by hash."""
    import re

    return "/app/assets/" in url or bool(re.search(r"\.[0-9a-f]{12}\.", url))


WHITENOISE_IMMUTABLE_FILE_TEST = _never_changes

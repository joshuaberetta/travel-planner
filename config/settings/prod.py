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
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "3600"))
# Covers only *.travel.joshuaberetta.com, not the parent domain.
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
# Preloading is a one-way door for a whole domain; not wanted here.
# W008: http redirect URIs are allowed, but only loopback ones for Claude
# Code get past registration (travel.mcp_auth.redirect_allowed).
SILENCED_SYSTEM_CHECKS = ["security.W021", "oauth2_provider.W008"]
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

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

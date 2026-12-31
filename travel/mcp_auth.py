"""OAuth glue for the MCP connector.

django-oauth-toolkit does the OAuth 2.1 work: authorization with PKCE,
tokens, refresh-token rotation, dynamic client registration (RFC 7591) and
the discovery documents (RFC 8414, RFC 9728). This module holds the few
decisions that are ours.
"""

import json
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from oauth2_provider.models import (
    get_access_token_model,
    get_application_model,
    get_grant_model,
    get_refresh_token_model,
)
from oauth2_provider.views import AuthorizationView
from oauth2_provider.www_authenticate import build_bearer_challenge

from . import plug
from .scopes import OFFICE, runs_the_site

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
CALLBACK_ID = re.compile(r"[A-Za-z0-9_-]{1,200}")


class Consent(AuthorizationView):
    """The page that asks whether an app may use the account. What its reader
    has to choose by ticking a box is added here, from the boxes themselves:
    the page has no script."""

    def dispatch(self, request, *args, **kwargs):
        # Running the site is never an app's to ask for: only the box gives it.
        # An app that still names it, from an older list, connects without.
        query = request.GET.copy()
        asked = query.get("scope", "").split()
        if OFFICE in asked:
            query["scope"] = " ".join(s for s in asked if s != OFFICE) or "read"
            request.GET, request.META["QUERY_STRING"] = query, query.urlencode()
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        user = self.request.user
        offered = {"budget", *plug.scopes(user), *([OFFICE] if runs_the_site(user) else [])}
        ticked = set(self.request.POST.getlist("also")) & offered
        asked = [s for s in form.cleaned_data["scope"].split() if s != OFFICE] or ["read"]
        form.cleaned_data["scope"] = " ".join([*asked, *sorted(ticked - set(asked))])
        return super().form_valid(form)


def redirect_allowed(uri: str) -> bool:
    """An assistant's published callback (exact, or a listed prefix followed
    by one id), or a loopback callback for an app on the person's computer."""
    if uri in settings.MCP_REDIRECT_URIS:
        return True
    for prefix in settings.MCP_REDIRECT_PREFIXES:
        if prefix.startswith("https://") and uri.startswith(prefix):
            if CALLBACK_ID.fullmatch(uri[len(prefix) :]):
                return True
    if not settings.MCP_ALLOW_LOOPBACK:
        return False
    parts = urlsplit(uri)
    return parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS and not parts.username


class AllowedRedirectsDCRPermission:
    """Open registration, but only for clients that send people back to an
    allowed redirect URI. That stops a look-alike app from collecting
    approvals with a callback to its own site."""

    def has_permission(self, request) -> bool:
        if not settings.MCP_ENABLED:
            return False
        try:
            data = json.loads(request.body or b"{}")
        except ValueError:
            return True  # let the view answer with invalid_client_metadata
        uris = data.get("redirect_uris") if isinstance(data, dict) else None
        if not isinstance(uris, list) or not uris:
            return False
        return all(isinstance(u, str) and redirect_allowed(u) for u in uris)


def resource_url(request) -> str:
    """The MCP endpoint's address, which is the OAuth resource identifier."""
    return request.build_absolute_uri(reverse("mcp"))


def resource_metadata_url(request) -> str:
    """RFC 9728 path form: /.well-known/oauth-protected-resource/mcp."""
    return request.build_absolute_uri(
        reverse(
            "oauth2_provider:oauth-resource-metadata-path",
            kwargs={"resource_path": reverse("mcp").lstrip("/")},
        )
    )


def challenge(request, oauth2_error=None) -> str:
    return build_bearer_challenge(
        request, oauth2_error=oauth2_error, resource_metadata_url=resource_metadata_url(request)
    )


def connected_apps(user):
    """Apps the user has approved that can still get in: a live access token
    or a refresh token that has not been revoked."""
    now = timezone.now()
    return (
        get_application_model()
        .objects.filter(
            Q(refreshtoken__user=user, refreshtoken__revoked__isnull=True)
            | Q(accesstoken__user=user, accesstoken__expires__gt=now)
        )
        .distinct()
        .order_by("name", "pk")
    )


def disconnect(user, application) -> None:
    """Remove every token and code the user granted this app."""
    get_refresh_token_model().objects.filter(user=user, application=application).delete()
    get_access_token_model().objects.filter(user=user, application=application).delete()
    get_grant_model().objects.filter(user=user, application=application).delete()

"""The /mcp endpoint for the Claude connector. See travel/mcp.py for the
protocol and travel/mcp_auth.py for the OAuth side."""

import json
from urllib.parse import urlsplit

import sentry_sdk
from django.conf import settings
from django.core.cache import cache
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from oauth2_provider.oauth2_backends import get_oauthlib_core

from . import billing, mcp, mcp_auth, office, plug, testset, wall


def _origin_allowed(origin: str) -> bool:
    site = urlsplit(settings.SITE_URL)
    return origin in settings.MCP_ALLOWED_ORIGINS or origin == f"{site.scheme}://{site.netloc}"


def _unauthorized(request, oauthlib_request=None):
    error = getattr(oauthlib_request, "oauth2_error", None)
    response = JsonResponse({"error": (error or {}).get("error", "invalid_token")}, status=401)
    response["WWW-Authenticate"] = mcp_auth.challenge(request, error)
    return response


def _rpc_error(status, code, message, data=None):
    return JsonResponse(mcp._error(None, code, message, data), status=status)


MOST_IN_A_BATCH = 20


def _too_many(user, calls: int = 1) -> bool:
    """A ceiling on calls per account an hour, far above what a conversation makes."""
    most = settings.MCP_CALLS_AN_HOUR
    if not most:
        return False
    key = f"mcp:calls:{user.pk}"
    cache.add(key, 0, 3600)
    if calls < 1:
        return False
    try:
        return cache.incr(key, calls) > most
    except ValueError:
        return False


@csrf_exempt
def endpoint(request):
    if not settings.MCP_ENABLED:
        raise Http404
    origin = request.headers.get("Origin")
    if origin and not _origin_allowed(origin):
        return HttpResponse("Origin not allowed", status=403, content_type="text/plain")

    valid, oauthlib_request = get_oauthlib_core().verify_request(request, scopes=[])
    if not valid:
        return _unauthorized(request, oauthlib_request)
    token = oauthlib_request.access_token
    user, scopes = token.user, set(token.scope.split())
    sentry_sdk.set_user({"id": str(user.pk)})
    if not user.is_active:  # suspended in the back office
        return _rpc_error(403, mcp.INVALID_REQUEST, "This account is suspended.")
    # The connector is on every plan; what a plan adds is decided tool by tool.
    if _too_many(user):
        return _rpc_error(
            429, mcp.INVALID_REQUEST, "Too many requests this hour. Try again in a while."
        )
    if not billing.has_feature(user, "money"):
        scopes.discard("budget")
    if not office.allowed(user):
        scopes.discard("office")
    scopes -= set(plug.all_scopes()) - set(plug.scopes(user))
    if wall.is_test(user) and (user.is_staff or user.is_superuser or not testset.is_on()):
        return _rpc_error(403, mcp.INVALID_REQUEST, "This account is suspended.")
    channel = f"mcp:{token.application.name or 'app'}" if token.application else "mcp"

    if request.method != "POST":
        # No server-to-client stream, and no sessions to end.
        response = HttpResponse(status=405)
        response["Allow"] = "POST"
        return response

    version = request.headers.get("MCP-Protocol-Version")
    if version and version not in mcp.PROTOCOL_VERSIONS:
        return _rpc_error(
            400,
            mcp.INVALID_REQUEST,
            f"Unsupported protocol version: {version}",
            {"supported": list(mcp.PROTOCOL_VERSIONS), "requested": version},
        )

    try:
        body = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return _rpc_error(400, mcp.PARSE_ERROR, "Body is not valid JSON")

    if isinstance(body, list):  # batches, allowed by 2025-03-26 only
        if not body:
            return _rpc_error(400, mcp.INVALID_REQUEST, "Empty batch")
        if len(body) > MOST_IN_A_BATCH:
            return _rpc_error(
                400, mcp.INVALID_REQUEST, f"A batch holds {MOST_IN_A_BATCH} calls at most"
            )
        # Each call in a batch counts towards the hour, not the batch as one.
        if _too_many(user, len(body) - 1):
            return _rpc_error(429, mcp.INVALID_REQUEST, "Too many calls this hour; try again later")
        with wall.acting(user):
            replies = [
                r for r in (mcp.handle(m, user, scopes, channel) for m in body) if r is not None
            ]
        return JsonResponse(replies, safe=False) if replies else HttpResponse(status=202)

    with wall.acting(user):
        reply = mcp.handle(body, user, scopes, channel)
    if reply is None:
        return HttpResponse(status=202)
    return JsonResponse(reply)

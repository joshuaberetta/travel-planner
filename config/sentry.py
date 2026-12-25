"""Error reporting to Sentry. Off unless SENTRY_DSN is set.

Travel plans are personal data, so Sentry gets as little as will still let an
error be triaged: no request bodies, cookies, local variables, SQL values,
prompts to or answers from the research agent, or connector arguments. The
signed-in user is sent as a bare id (travel.middleware.SentryUser), never a
name or email. Log records at ERROR and above become Sentry issues; INFO and
up ride along as breadcrumbs.
"""

import logging
import os


def without_query(crumb, _hint=None):
    """A request the server makes is kept as host and path only: its query
    holds the place someone typed, and the geocoder's key."""
    data = crumb.get("data") if isinstance(crumb, dict) else None
    if isinstance(data, dict):
        for key in ("http.query", "http.fragment"):
            data.pop(key, None)
    return crumb


def spans_without_query(event, _hint=None):
    for span in event.get("spans") or []:
        without_query(span)
    return event


def without_address(event, _hint=None):
    """The address of the request is kept as its route ("/b/{token}/"), never
    as it was typed: links here carry their secret in the path, and a search
    carries what someone looked for in its query."""
    request = event.get("request")
    if isinstance(request, dict):
        request.pop("query_string", None)
        url = str(request.get("url") or "")
        if url:
            host = "/".join(url.split("/", 3)[:3])
            route = str(event.get("transaction") or "")
            request["url"] = host + (route if route.startswith("/") else "/[path not kept]")
        headers = request.get("headers")
        if isinstance(headers, dict):
            for name in list(headers):
                if name.lower() in {"referer", "authorization", "cookie", "x-csrftoken"}:
                    headers.pop(name)
    return event


def transaction_without_address(event, hint=None):
    return without_address(spans_without_query(event, hint), hint)


def init() -> bool:
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        return False
    import sentry_sdk
    from sentry_sdk.integrations.django import DjangoIntegration
    from sentry_sdk.integrations.logging import LoggingIntegration

    sentry_sdk.init(
        dsn=dsn,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "production"),
        release=os.environ.get("APP_RELEASE") or None,
        integrations=[
            DjangoIntegration(),
            LoggingIntegration(level=logging.INFO, event_level=logging.ERROR),
        ],
        traces_sample_rate=float(os.environ.get("SENTRY_TRACES_SAMPLE_RATE", "0.1")),
        max_request_body_size="never",
        before_breadcrumb=without_query,
        before_send=without_address,
        before_send_transaction=transaction_without_address,
        data_collection={
            "user_info": False,
            "cookies": {"mode": "off"},
            "http_bodies": [],
            "gen_ai": {"inputs": False, "outputs": False},
            "mcp": {"inputs": False, "outputs": False},
            "stack_frame_variables": False,
            "database_query_data": False,
        },
    )
    return True

"""Plans and Paddle billing for the public trial (milestone F).

Paddle is the merchant of record: checkout runs in Paddle.js on the pricing
page, so no card details touch this app. Paddle's webhooks keep a local
`Subscription` row in step, and `has_feature` reads only that row.

With BILLING_ENABLED off (the default), everyone has every feature.

Plans:
- Free: your own plans, map, timeline, overlaps, following a few people.
- Plus: also the Claude connector, bookings and money, and following as many
  people as you like. Complimentary accounts and staff get Plus for free.
Downgrading never deletes anything: paid features are only hidden.
"""

import hashlib
import hmac
import logging
import time
from datetime import datetime
from functools import wraps

import requests
from django.conf import settings
from django.contrib import messages
from django.core import signing
from django.db import IntegrityError, transaction
from django.shortcuts import redirect
from django.utils.dateparse import parse_datetime

from .models import BillingEvent, Subscription

log = logging.getLogger(__name__)

FEATURES = {
    "connector": "the Claude connector",
    "money": "bookings, budgets and spending",
    "follows": "following more people",
    "agent": "the research agent",
}
PAID = {Subscription.Status.ACTIVE, Subscription.Status.TRIALING, Subscription.Status.PAST_DUE}
SIGNATURE_TOLERANCE = 300  # seconds
SALT = "travel.billing"


def enabled() -> bool:
    return settings.BILLING_ENABLED


def is_plus(user) -> bool:
    if not user or not user.is_authenticated:
        return False
    if user.is_staff:
        return True
    profile = getattr(user, "profile", None)
    if profile is not None and profile.complimentary:
        return True
    sub = Subscription.objects.filter(user=user).first()
    return sub is not None and sub.status in PAID


def has_feature(user, feature: str) -> bool:
    """The one check for paid features. Everything is on while billing is off."""
    if feature not in FEATURES:
        raise ValueError(f"Unknown feature {feature!r}")
    if not enabled():
        return True
    return is_plus(user)


def can_follow_more(user) -> bool:
    if has_feature(user, "follows"):
        return True
    return user.following.count() < settings.FREE_FOLLOW_LIMIT


def requires(feature: str):
    """View decorator: send people without `feature` to the pricing page.
    Use after login_required."""

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not has_feature(request.user, feature):
                messages.info(request, f"Plus includes {FEATURES[feature]}.")
                return redirect("travel:pricing")
            return view(request, *args, **kwargs)

        return wrapped

    return decorator


# --- Checkout ---------------------------------------------------------------


def checkout_ref(user) -> str:
    """Passed to Paddle.js as custom data and returned on every webhook, so a
    subscription can be matched to the account. Signed, so it can't be
    pointed at someone else's account."""
    return signing.dumps(user.pk, salt=SALT)


def user_id_from_ref(ref) -> int | None:
    try:
        return int(signing.loads(ref, salt=SALT))
    except (signing.BadSignature, TypeError, ValueError):
        return None


def prices() -> list[dict]:
    options = [
        (settings.PADDLE_PRICE_MONTHLY, "Monthly", settings.PLUS_PRICE_MONTHLY),
        (settings.PADDLE_PRICE_YEARLY, "Yearly", settings.PLUS_PRICE_YEARLY),
    ]
    return [{"id": i, "label": label, "shown": shown} for i, label, shown in options if i]


# --- Webhooks ---------------------------------------------------------------


def verify_signature(header: str, body: bytes, secret: str, now: float | None = None) -> bool:
    """Check a `Paddle-Signature` header ("ts=…;h1=…"): an HMAC-SHA256 of
    "ts:body" with the webhook secret, made within the last few minutes."""
    if not header or not secret:
        return False
    parts: dict[str, list[str]] = {}
    for item in header.split(";"):
        key, _, value = item.partition("=")
        parts.setdefault(key.strip(), []).append(value.strip())
    ts = (parts.get("ts") or [""])[0]
    if not ts.isdigit():
        return False
    if abs((now or time.time()) - int(ts)) > SIGNATURE_TOLERANCE:
        return False
    expected = hmac.new(secret.encode(), f"{ts}:".encode() + body, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, h) for h in parts.get("h1", []))


def _when(value) -> datetime | None:
    return parse_datetime(value) if value else None


def handle_event(event: dict) -> str:
    """Apply one verified webhook event. Returns what happened, for the log
    and tests. Each event is applied once; older events than the last one
    applied to a subscription are ignored (Paddle may deliver out of order)."""
    event_id = event.get("event_id") or ""
    event_type = event.get("event_type") or ""
    if not event_id:
        return "no event id"
    try:
        with transaction.atomic():
            BillingEvent.objects.create(event_id=event_id, event_type=event_type)
            if not event_type.startswith("subscription."):
                return "ignored"
            return _apply_subscription(event.get("data") or {}, _when(event.get("occurred_at")))
    except IntegrityError:
        return "duplicate"


def _apply_subscription(data: dict, occurred_at) -> str:
    sub_id = data.get("id") or ""
    status = data.get("status") or ""
    if not sub_id or status not in Subscription.Status.values:
        return "bad data"
    sub = Subscription.objects.select_for_update().filter(paddle_subscription_id=sub_id).first()
    user_id = user_id_from_ref((data.get("custom_data") or {}).get("ref"))
    if sub is None:
        if user_id is None:
            log.warning("Paddle subscription %s has no valid account reference", sub_id)
            return "unknown account"
        sub = Subscription.objects.select_for_update().filter(user_id=user_id).first()
        if sub is not None and sub.status in PAID and status not in PAID:
            # A second, lapsed subscription mustn't end a working one.
            return "ignored: account has another active subscription"
        if sub is None:
            sub = Subscription(user_id=user_id)
        sub.event_at = None  # a different subscription: start its history afresh
    if sub.event_at and occurred_at and occurred_at < sub.event_at:
        return "stale"
    items = data.get("items") or [{}]
    scheduled = data.get("scheduled_change") or {}
    sub.paddle_subscription_id = sub_id
    sub.paddle_customer_id = data.get("customer_id") or sub.paddle_customer_id
    sub.status = status
    sub.price_id = ((items[0] or {}).get("price") or {}).get("id") or sub.price_id
    sub.current_period_end = _when((data.get("current_billing_period") or {}).get("ends_at"))
    sub.cancel_at = (
        _when(scheduled.get("effective_at")) if scheduled.get("action") == "cancel" else None
    )
    sub.event_at = occurred_at or sub.event_at
    sub.save()
    return f"saved {status}"


# --- Customer portal ----------------------------------------------------------


def api_base() -> str:
    if settings.PADDLE_ENV == "live":
        return "https://api.paddle.com"
    return "https://sandbox-api.paddle.com"


class PaddleError(Exception):
    pass


def portal_url(sub: Subscription) -> str:
    """A one-off link to Paddle's customer portal, where people change plan
    or card, see invoices and cancel."""
    if not settings.PADDLE_API_KEY or not sub.paddle_customer_id:
        raise PaddleError("Billing isn't set up.")
    try:
        resp = requests.post(
            f"{api_base()}/customers/{sub.paddle_customer_id}/portal-sessions",
            json={"subscription_ids": [sub.paddle_subscription_id]},
            headers={"Authorization": f"Bearer {settings.PADDLE_API_KEY}"},
            timeout=10,
        )
        resp.raise_for_status()
        return resp.json()["data"]["urls"]["general"]["overview"]
    except (requests.RequestException, KeyError, ValueError) as exc:
        log.warning("Paddle portal session failed: %s", exc)
        raise PaddleError("Couldn't reach Paddle. Try again in a minute.") from exc

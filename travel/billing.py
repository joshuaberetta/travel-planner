"""Plans and Paddle billing for the public trial (milestone F).

Paddle is the merchant of record: checkout runs in Paddle.js on the pricing
page, so no card details touch this app. Paddle's webhooks keep a local
`Subscription` row in step, and `has_feature` reads only that row.

With BILLING_ENABLED off (the default), everyone has every feature.

Plans, each paid monthly or yearly:
- Free: your own plans, map, timeline, overlaps, following a few people,
  joining group trips, and the connector for your own AI assistant (their
  assistant does the work at their cost, and what it researches can be shared).
  Also a small monthly share of the app's own assistant, for looking things up
  in your plans and changing them: no research, guides or ideas.
- Plus: also bookings and money, following as many people as you like,
  starting group trips, the weekly research agent, more of the assistant,
  speaking to it, and the assistant in your group trips.
- Max: also daily checks and research on demand, and more of the assistant
  (a larger monthly budget, dearer questions, longer conversations).
  Complimentary accounts and staff get Max for free.
A subscription's plan comes from its Paddle price (settings.PADDLE_PRICES).
Downgrading never deletes anything: paid features are only hidden.
"""

import hashlib
import hmac
import logging
import time
from datetime import datetime
from decimal import Decimal
from functools import wraps

import requests
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core import signing
from django.db import IntegrityError, transaction
from django.shortcuts import redirect
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import wall
from .language import ENGLISH, current
from .language import amount as show
from .models import BillingEvent, Subscription

log = logging.getLogger(__name__)

FREE, PLUS, MAX = "free", "plus", "max"
RANK = {FREE: 0, PLUS: 1, MAX: 2}
LABELS = {FREE: "Free", PLUS: "Plus", MAX: "Max"}
FEATURES = {
    "connector": _l("the connector for AI assistants"),
    "money": _l("bookings, budgets and spending"),
    "follows": _l("following more people"),
    "agent": _l("the research agent"),
    "group_trips": _l("starting group trips"),
    "group_costs": _l("shared costs on group trips"),
    "agent_daily": _l("daily checks and research on demand"),
    "assistant": _l("the assistant"),
    "trip_assistant": _l("the assistant in group trips"),
    "voice": _l("speaking to the assistant"),
}
# The plan each feature needs; Plus unless listed here.
NEEDS = {"connector": FREE, "assistant": FREE, "agent_daily": MAX}
PAID = {Subscription.Status.ACTIVE, Subscription.Status.TRIALING, Subscription.Status.PAST_DUE}
SIGNATURE_TOLERANCE = 300  # seconds
SALT = "travel.billing"


def enabled() -> bool:
    return settings.BILLING_ENABLED


def plan_of_price(price_id: str) -> str:
    """The plan a Paddle price buys. An unknown price on a paid subscription
    counts as Plus, so a price added in Paddle but not here never locks a
    paying person out."""
    for plan, ids in settings.PADDLE_PRICES.items():
        if price_id and price_id in ids.values():
            return plan
    return PLUS


def plan(user) -> str:
    """The plan the account has now: "free", "plus" or "max"."""
    if not user or not user.is_authenticated:
        return FREE
    if user.is_staff and not wall.is_test(user):
        return MAX
    profile = getattr(user, "profile", None)
    if profile is not None and profile.complimentary:
        return MAX
    sub = Subscription.objects.filter(user=user).first()
    if sub is None or sub.status not in PAID:
        return FREE
    return plan_of_price(sub.price_id)


def needed_plan(feature: str) -> str:
    if feature not in FEATURES:
        raise ValueError(f"Unknown feature {feature!r}")
    return NEEDS.get(feature, PLUS)


def has_feature(user, feature: str) -> bool:
    """The one check for paid features. Everything is on while billing is off."""
    needs = needed_plan(feature)
    if not enabled():
        return True
    return RANK[plan(user)] >= RANK[needs]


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
                label = LABELS[needed_plan(feature)]
                messages.info(
                    request,
                    _("%(plan)s includes %(feature)s.")
                    % {"plan": label, "feature": FEATURES[feature]},
                )
                return redirect("travel:pricing")
            return view(request, *args, **kwargs)

        return wrapped

    return decorator


# --- Checkout ---------------------------------------------------------------


def checkout_ref(user) -> str:
    """Passed to Paddle.js as custom data and returned on every webhook, so a
    subscription can be matched to the account. Signed, so it can't be
    pointed at someone else's account. None for a made-up test account,
    which never pays."""
    return "" if wall.is_test(user) else signing.dumps(user.pk, salt=SALT)


def user_id_from_ref(ref) -> int | None:
    try:
        return int(signing.loads(ref, salt=SALT))
    except (signing.BadSignature, TypeError, ValueError):
        return None


def _money(amount) -> str:
    """6 -> "€6", 4.5 -> "€4.50", or "4,50 €" where that's how it's written."""
    symbol = {"EUR": "€", "USD": "$", "GBP": "£"}.get(settings.PRICE_CURRENCY)
    if symbol and current() != ENGLISH:
        return f"{show(amount, 0 if amount == int(amount) else 2)}\u00a0{symbol}"
    number = f"{amount:.2f}".removesuffix(".00")
    return f"{symbol}{number}" if symbol else f"{number} {settings.PRICE_CURRENCY}"


def prices() -> dict:
    """What each paid plan costs, for the pricing page:
    {plan: {monthly: {id, amount, per_month, saving}, yearly: {...}}}.
    `id` is the Paddle price, empty while that price isn't on sale."""
    out = {}
    for name in (PLUS, MAX):
        shown = settings.PLAN_PRICES[name]
        ids = settings.PADDLE_PRICES[name]
        monthly, yearly = shown["monthly"], shown["yearly"]
        saving = round(100 * (1 - yearly / (monthly * 12))) if monthly else 0
        out[name] = {
            "monthly": {
                "id": ids["monthly"],
                "amount": _money(monthly),
                "per_month": _money(monthly),
                "saving": 0,
            },
            "yearly": {
                "id": ids["yearly"],
                "amount": _money(yearly),
                "per_month": _money(yearly / 12),
                "saving": max(saving, 0),
            },
        }
    return out


def on_sale(name: str) -> bool:
    return any(settings.PADDLE_PRICES[name].values())


# --- Webhooks ---------------------------------------------------------------


def verify_signature(header: str, body: bytes, secret: str, now: float | None = None) -> bool:
    """Check a `Paddle-Signature` header ("ts=…;h1=…"): an HMAC-SHA256 of
    "ts:body" with the webhook secret, made within the last few minutes."""
    if not header or not secret:
        return False
    parts: dict[str, list[str]] = {}
    for item in header.split(";"):
        key, _eq, value = item.partition("=")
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
            if event_type == "transaction.completed":
                from . import providers  # providers imports billing

                data = event.get("data") or {}
                return providers.paid(data) or _apply_credits(data)
            if not event_type.startswith("subscription."):
                return "ignored"
            return _apply_subscription(event.get("data") or {}, _when(event.get("occurred_at")))
    except IntegrityError:
        return "duplicate"


def credits() -> dict | None:
    """The pack of extra research on sale, for the pricing page; None when
    it isn't."""
    if not enabled() or not settings.PADDLE_PRICE_CREDITS:
        return None
    return {"id": settings.PADDLE_PRICE_CREDITS, "amount": _money(settings.PRICE_CREDITS)}


def _apply_credits(data: dict) -> str:
    """A completed one-off purchase: each pack of extra research in it is
    added to the buyer's allowance. Subscription payments carry no pack and
    are left to the subscription events."""
    price = settings.PADDLE_PRICE_CREDITS
    packs = sum(
        int(item.get("quantity") or 0)
        for item in data.get("items") or []
        if price and ((item or {}).get("price") or {}).get("id") == price
    )
    if packs <= 0:
        return "ignored"
    user_id = user_id_from_ref((data.get("custom_data") or {}).get("ref"))
    if user_id is None or not get_user_model().objects.filter(pk=user_id).exists():
        log.warning("Paddle transaction %s has no valid account reference", data.get("id"))
        return "unknown account"
    from . import agent  # agent imports billing

    usd = Decimal(str(settings.AGENT_CREDIT_PACK_USD)) * packs
    agent.add_extra(get_user_model().objects.get(pk=user_id), usd)
    return f"credited {packs}"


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
        raise PaddleError(_("Billing isn't set up."))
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
        raise PaddleError(_("Couldn't reach Paddle. Try again in a minute.")) from exc


# --- Cancelling and refunding, for the back office ------------------------------


def _paddle(method: str, path: str, **kwargs) -> dict:
    if not settings.PADDLE_API_KEY:
        raise PaddleError("Billing isn't set up: PADDLE_API_KEY is missing.")
    try:
        resp = requests.request(
            method,
            f"{api_base()}{path}",
            headers={"Authorization": f"Bearer {settings.PADDLE_API_KEY}"},
            timeout=15,
            **kwargs,
        )
    except requests.RequestException as exc:
        log.warning("Paddle %s %s failed: %s", method, path, exc)
        raise PaddleError("Couldn't reach Paddle. Try again in a minute.") from exc
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if resp.status_code >= 400:
        detail = (body.get("error") or {}).get("detail") or f"status {resp.status_code}"
        log.warning("Paddle %s %s refused: %s", method, path, detail)
        raise PaddleError(f"Paddle refused: {detail}")
    return body.get("data") or {}


def cancel(sub: Subscription, now: bool = False) -> str:
    """Cancel in Paddle, at the end of the paid period unless `now`. The
    local row follows when Paddle's webhook arrives."""
    _paddle(
        "POST",
        f"/subscriptions/{sub.paddle_subscription_id}/cancel",
        json={"effective_from": "immediately" if now else "next_billing_period"},
    )
    return "Cancelled in Paddle now." if now else "Set in Paddle to end with the paid period."


def refund_last(sub: Subscription, reason: str) -> str:
    """Ask Paddle to refund the subscription's latest completed payment in
    full. Paddle approves most refunds itself, so this is a request."""
    found = _paddle(
        "GET",
        "/transactions",
        params={
            "subscription_id": sub.paddle_subscription_id,
            "status": "completed",
            "order_by": "billed_at[DESC]",
            "per_page": 1,
        },
    )
    if not found:
        raise PaddleError("Paddle has no completed payment for this subscription.")
    transaction = found[0]["id"]
    made = _paddle(
        "POST",
        "/adjustments",
        json={
            "action": "refund",
            "type": "full",
            "transaction_id": transaction,
            "reason": (reason or "Refund agreed by support")[:200],
        },
    )
    return f"Refund of {transaction} asked of Paddle ({made.get('status', 'sent')})."

"""Pricing, the billing page and Paddle's webhook (milestone F)."""

import json
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import billing
from .dates import write
from .models import Subscription
from .pages import render_page

log = logging.getLogger(__name__)


def _credits(user) -> dict | None:
    """The pack of extra research, with what Paddle.js needs to sell it, for
    people whose plan includes research."""
    pack = billing.credits()
    if pack is None or not settings.PADDLE_CLIENT_TOKEN or not billing.has_feature(user, "agent"):
        return None
    return {
        **pack,
        "token": settings.PADDLE_CLIENT_TOKEN,
        "sandbox": settings.PADDLE_ENV == "sandbox",
        "ref": billing.checkout_ref(user),
        "email": user.email,
    }


def pricing(request):
    """Public. With billing on and a signed-in person on a lower plan, the
    buttons open Paddle's checkout. People who already pay change plan in
    Paddle's portal, so nobody ends up with two subscriptions."""
    user = request.user
    signed_in = user.is_authenticated
    sub = Subscription.objects.filter(user=user).first() if signed_in else None
    paying = sub is not None and sub.status in billing.PAID
    can_buy = billing.enabled() and signed_in and not paying and bool(settings.PADDLE_CLIENT_TOKEN)
    return render_page(
        request,
        "account/Pricing",
        {
            "prices": billing.prices(),
            "plan": billing.plan(user),
            "paying": paying,
            "on_sale": {name: billing.on_sale(name) for name in (billing.PLUS, billing.MAX)},
            "checkout": {
                "token": settings.PADDLE_CLIENT_TOKEN,
                "sandbox": settings.PADDLE_ENV == "sandbox",
                "ref": billing.checkout_ref(user),
                "email": user.email,
            }
            if can_buy
            else None,
            "free_follow_limit": settings.FREE_FOLLOW_LIMIT,
            "credits": _credits(user) if signed_in else None,
        },
        title=_("Plans and prices"),
    )


@login_required
def billing_view(request):
    if not billing.enabled():
        raise Http404
    user = request.user
    sub = Subscription.objects.filter(user=user).first()
    plan = billing.plan(user)
    return render_page(
        request,
        "account/Billing",
        {
            "plan": billing.LABELS[plan],
            "paid": plan != billing.FREE,
            "complimentary": user.profile.complimentary or user.is_staff,
            "just_paid": request.GET.get("paid") == "1",
            "subscription": {
                "status": sub.status,
                "status_label": sub.get_status_display(),
                "bought_plan": billing.LABELS[billing.plan_of_price(sub.price_id)],
                "ends": write(sub.cancel_at, "j F Y") if sub.cancel_at else "",
                "renews": write(sub.current_period_end, "j F Y")
                if sub.current_period_end and sub.status in billing.PAID
                else "",
                "source": sub.source,
            }
            if sub
            else None,
        },
        title=_("Your plan"),
    )


@login_required
@require_POST
def billing_portal(request):
    sub = Subscription.objects.filter(user=request.user).first()
    if sub is None:
        return redirect("travel:pricing")
    try:
        return redirect(billing.portal_url(sub))
    except billing.PaddleError as exc:
        messages.error(request, str(exc))
        return redirect("travel:billing")


@csrf_exempt
@require_POST
def paddle_webhook(request):
    """Paddle calls this on subscription changes. Signed with the webhook
    secret; answers 200 quickly once the event is stored."""
    if not billing.enabled() or not settings.PADDLE_WEBHOOK_SECRET:
        raise Http404
    body = request.body
    if not billing.verify_signature(
        request.headers.get("Paddle-Signature", ""), body, settings.PADDLE_WEBHOOK_SECRET
    ):
        return HttpResponse("Bad signature", status=400, content_type="text/plain")
    try:
        event = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return HttpResponse("Bad JSON", status=400, content_type="text/plain")
    result = billing.handle_event(event)
    log.info("Paddle %s %s: %s", event.get("event_type"), event.get("event_id"), result)
    return HttpResponse("ok", content_type="text/plain")

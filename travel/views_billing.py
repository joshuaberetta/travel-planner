"""Pricing, the billing page and Paddle's webhook (milestone F)."""

import json
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import billing
from .models import Subscription

log = logging.getLogger(__name__)


def pricing(request):
    """Public. With billing on and a signed-in Free user, the buttons open
    Paddle's checkout."""
    user = request.user
    return render(
        request,
        "travel/pricing.html",
        {
            "prices": billing.prices(),
            "is_plus": billing.is_plus(user),
            "checkout": billing.enabled()
            and user.is_authenticated
            and not billing.is_plus(user)
            and bool(settings.PADDLE_CLIENT_TOKEN),
            "paddle_token": settings.PADDLE_CLIENT_TOKEN,
            "paddle_sandbox": settings.PADDLE_ENV == "sandbox",
            "checkout_ref": billing.checkout_ref(user) if user.is_authenticated else "",
            "free_follow_limit": settings.FREE_FOLLOW_LIMIT,
        },
    )


@login_required
def billing_view(request):
    if not billing.enabled():
        raise Http404
    sub = Subscription.objects.filter(user=request.user).first()
    return render(
        request,
        "travel/billing.html",
        {
            "sub": sub,
            "is_plus": billing.is_plus(request.user),
            "complimentary": request.user.profile.complimentary or request.user.is_staff,
            "just_paid": request.GET.get("paid") == "1",
        },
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

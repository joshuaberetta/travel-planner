"""The Home Screen app: the manifest, the service worker, an offline copy of
what's next, and turning notifications on for a device (travel/push.py).

The service worker is served from the site root so it can answer for every
page. It keeps one thing for offline: the plain page at /offline/, fetched
again whenever the app is opened with a connection and dropped at sign-out.
"""

import json
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from . import billing, push
from .models import Booking, Stay
from .services import ServiceError

DAYS_AHEAD = 60


@require_GET
def manifest(request):
    name = settings.SITE_NAME
    icon = lambda size, purpose="any": {  # noqa: E731
        "src": static(f"img/icon-{size}.png"),
        "sizes": f"{size.split('-')[0]}x{size.split('-')[0]}",
        "type": "image/png",
        "purpose": purpose,
    }
    data = {
        "name": name,
        "short_name": name,
        "id": "/",
        "start_url": "/?source=homescreen",
        "scope": "/",
        "display": "standalone",
        "background_color": "#f3eee1",
        "theme_color": "#f3eee1",
        "icons": [icon("192"), icon("512"), icon("512-maskable", "maskable")],
    }
    return HttpResponse(json.dumps(data), content_type="application/manifest+json")


@require_GET
def service_worker(request):
    response = render(
        request,
        "pwa/sw.js",
        {"icon": static("img/icon-192.png"), "site": settings.SITE_NAME},
        content_type="text/javascript",
    )
    response["Cache-Control"] = "no-cache"
    response["Service-Worker-Allowed"] = "/"
    return response


@never_cache
@require_GET
def offline(request):
    """What's next, as a plain page the service worker keeps for when there
    is no connection. Signed out, it answers 401 and the copy is dropped."""
    user = request.user
    if not user.is_authenticated:
        return HttpResponse(status=401)
    today = timezone.localdate()
    until = today + timedelta(days=DAYS_AHEAD)
    stays = list(
        Stay.objects.filter(person=user.person, end_date__gte=today, start_date__lte=until)
        .select_related("place")
        .order_by("start_date")[:12]
    )
    bookings = []
    if billing.has_feature(user, "money"):
        start = timezone.now() - timedelta(days=1)
        bookings = list(
            Booking.objects.filter(
                owner=user, starts_at__gte=start, starts_at__date__lte=until
            ).order_by("starts_at")[:20]
        )
    return render(
        request,
        "pwa/offline.html",
        {"stays": stays, "bookings": bookings, "saved": timezone.now(), "site": settings.SITE_NAME},
    )


def _json(request) -> dict:
    try:
        data = json.loads(request.body[:5000] or b"{}")
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


@login_required
@require_POST
def push_subscribe(request):
    try:
        push.subscribe(
            request.user, _json(request), request.headers.get("User-Agent", "").split(") ")[0]
        )
    except ServiceError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    return JsonResponse({"ok": True, "devices": request.user.push_subscriptions.count()})


@login_required
@require_POST
def push_unsubscribe(request):
    push.unsubscribe(request.user, _json(request).get("endpoint"))
    return JsonResponse({"ok": True, "devices": request.user.push_subscriptions.count()})


@login_required
@require_POST
def push_kinds(request):
    return JsonResponse({"ok": True, "off": push.set_kinds(request.user, _json(request).get("on"))})


@login_required
@require_POST
def push_device(request):
    return JsonResponse({"on": push.is_on(request.user, _json(request).get("endpoint"))})


@login_required
@require_POST
def push_test(request):
    endpoint = _json(request).get("endpoint")
    try:
        push.test(request.user, endpoint)
    except ServiceError as exc:
        on = push.is_on(request.user, endpoint)
        return JsonResponse({"error": str(exc), "on": on}, status=400)
    return JsonResponse({"ok": True, "on": True})

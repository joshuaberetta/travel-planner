"""Which link brought someone: the source and campaign named in its address.

A link such as `…/?utm_source=instagram&utm_campaign=lisbon-reel` names
where it was posted. The first one a visitor arrives by is kept in their
session, and written to their profile if they sign up; the homepage's
waiting-list form passes the same two names along. Nothing else about the
visit is kept, and nothing follows anyone from site to site.

`funnel` then says, per source, how many signed up, added a first plan,
followed someone and pay: counts only.
"""

import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from . import wall
from .models import Follow, NewsletterSubscriber, Profile, Subscription

SESSION_KEY = "travel_campaign"
PAYING = (Subscription.Status.ACTIVE, Subscription.Status.TRIALING)
DAYS = 90


def clean(value) -> str:
    """A short, plain label: lower case letters, digits, dots, dashes."""
    return re.sub(r"[^a-z0-9._-]+", "-", str(value or "").strip().lower()).strip("-")[:60]


def read(params) -> dict | None:
    source = clean(params.get("utm_source") or params.get("source"))
    if not source:
        return None
    return {
        "source": source,
        "campaign": clean(params.get("utm_campaign") or params.get("campaign")),
    }


class Campaign:
    """Middleware: remember the first tagged link a signed-out visitor came by."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == "GET" and "utm_source" in request.GET:
            user = getattr(request, "user", None)
            if not (user and user.is_authenticated) and SESSION_KEY not in request.session:
                found = read(request.GET)
                if found:
                    request.session[SESSION_KEY] = found
        return self.get_response(request)


def note(request, user) -> None:
    """At signup: the tag from this visit, or else the one their address
    joined the waiting list with."""
    found = request.session.pop(SESSION_KEY, None) if request is not None else None
    if not found and user.email:
        listed = NewsletterSubscriber.objects.filter(email__iexact=user.email).first()
        if listed and listed.source:
            found = {"source": listed.source, "campaign": listed.campaign}
    if found:
        Profile.objects.filter(user=user).update(
            source=clean(found.get("source")), campaign=clean(found.get("campaign"))
        )


VIA = {"invite": "invitation", "follow": "follow link", "adventure": "adventure link"}


def funnel(now=None, days: int = DAYS) -> list[dict]:
    """Accounts made in the last `days`, by what brought them."""
    now = now or timezone.now()
    users = (
        get_user_model()
        .objects.filter(wall.real(), is_active=True, date_joined__gte=now - timedelta(days=days))
        .select_related("profile")
    )
    ids = [u.pk for u in users]
    started = set(
        get_user_model()
        .objects.filter(pk__in=ids, person__stays__isnull=False)
        .values_list("pk", flat=True)
    ) | set(
        get_user_model()
        .objects.filter(pk__in=ids, adventures__isnull=False)
        .values_list("pk", flat=True)
    )
    followed = set(Follow.objects.filter(follower_id__in=ids).values_list("follower_id", flat=True))
    paying = set(
        Subscription.objects.filter(user_id__in=ids, status__in=PAYING).values_list(
            "user_id", flat=True
        )
    )
    rows: dict[tuple[str, str], dict] = {}
    for u in users:
        profile = getattr(u, "profile", None)
        source = (profile and profile.source) or VIA.get(profile.joined_via if profile else "", "")
        key = (source or "direct", (profile.campaign if profile and profile.source else ""))
        row = rows.setdefault(
            key,
            {
                "source": key[0],
                "campaign": key[1],
                "signups": 0,
                "started": 0,
                "followed": 0,
                "paying": 0,
            },
        )
        row["signups"] += 1
        row["started"] += u.pk in started
        row["followed"] += u.pk in followed
        row["paying"] += u.pk in paying
    return sorted(rows.values(), key=lambda r: (-r["signups"], r["source"], r["campaign"]))


def waiting_list(now=None, days: int = DAYS) -> list[dict]:
    """Confirmed waiting-list joins in the last `days`, by source."""
    now = now or timezone.now()
    counts: dict[str, int] = {}
    joined = NewsletterSubscriber.objects.filter(
        created__gte=now - timedelta(days=days), confirmed_at__isnull=False
    )
    for source in joined.values_list("source", flat=True):
        counts[source or "direct"] = counts.get(source or "direct", 0) + 1
    return [{"source": k, "joined": n} for k, n in sorted(counts.items(), key=lambda kv: -kv[1])]

"""First-weeks emails: a nudge for the one thing someone hasn't done yet.

At most three, in an account's first thirty days, never two within three
days, each only while it is still true:

- "start", from day 2: nothing added yet, so how to add a first stay;
- "people", from day 5: plans, but nobody followed and no followers, so the
  follow link;
- "on", from day 9: a stay coming up, so what's on there and meetups.

One switch turns them all off (the link in each, or the profile's
getting_started_emails). Each is recorded as it goes, so running this often
sends nothing twice.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from . import notify, wall, whatson
from .language import speaking
from .models import Adventure, Follow, OnboardingEmail, Stay

log = logging.getLogger(__name__)
FIRST_DAYS = 30
GAP_DAYS = 3
FROM_DAY = {"start": 2, "people": 5, "on": 9}


def _next_stay(user, today):
    return (
        Stay.objects.filter(
            person__user=user,
            end_date__gte=today,
            start_date__lte=today + timedelta(days=settings.EVENTS_HORIZON_DAYS),
        )
        .select_related("place")
        .order_by("start_date")
        .first()
    )


def step_for(user, now=None) -> tuple[str, dict] | None:
    """The email this person is due now, with what it needs, or None."""
    now = now or timezone.now()
    profile = user.profile
    age = (now - user.date_joined).days
    if not user.email or not profile.getting_started_emails or age > FIRST_DAYS:
        return None
    sent = {e.step: e.sent for e in OnboardingEmail.objects.filter(user=user)}
    if sent and max(sent.values()) > now - timedelta(days=GAP_DAYS):
        return None
    has_plans = (
        Stay.objects.filter(person__user=user).exists()
        or Adventure.objects.filter(owner=user).exists()
    )
    if "start" not in sent and age >= FROM_DAY["start"] and not has_plans:
        return "start", {}
    if "people" not in sent and age >= FROM_DAY["people"] and has_plans:
        if not Follow.objects.filter(Q(follower=user) | Q(followed=user)).exists():
            return "people", {}
    if "on" not in sent and age >= FROM_DAY["on"]:
        stay = _next_stay(user, now.date())
        if stay is not None:
            return "on", {"city": whatson.city_of(stay.place)}
    return None


def _write(step: str, data: dict) -> tuple[str, list[str], str]:
    """Subject, lines and the page to open, in the current language."""
    if step == "start":
        return (
            _("Where are you off to next?"),
            [
                _("Add one stay, even a rough one: a city and about when."),
                _(
                    "From there you get a to-do list for the trip, what's on while "
                    "you're there, and who you know nearby."
                ),
            ],
            reverse("travel:stay_create"),
        )
    if step == "people":
        return (
            _("See when your plans cross with friends"),
            [
                _("Your plans are in. They get more useful with a friend or two."),
                _(
                    "Send your follow link to someone you travel with. You choose how "
                    "much each person sees, and you'll hear when you're in the same place."
                ),
            ],
            reverse("travel:people"),
        )
    return (
        _("What's on in %(city)s while you're there") % data,
        [
            _("Events are looked up for the days of your stay in %(city)s.") % data,
            _(
                "You can also host a meetup, a coffee or a walk, and anyone in town "
                "can say they're in."
            ),
        ],
        reverse("travel:whats_on"),
    )


def send_one(user, now=None) -> str | None:
    due = step_for(user, now)
    if due is None:
        return None
    step, data = due
    # Recorded first: a failed send is not retried into someone's inbox twice.
    _row, made = OnboardingEmail.objects.get_or_create(user=user, step=step)
    if not made:
        return None
    with speaking(user):
        subject, lines, path = _write(step, data)
        stop = notify.site_url(
            reverse("travel:unsubscribe", args=[notify.unsubscribe_token(user, "start")])
        )
        body = "\n\n".join(
            [
                *lines,
                notify.site_url(path),
                _("These few emails stop by themselves. To stop them now: %(url)s") % {"url": stop},
            ]
        )
        ok = notify._to_address(user.email, subject, body + "\n", stop)
    log.info("onboarding step=%s user=%s sent=%s", step, user.pk, ok)
    return step if ok else None


def send(now=None) -> int:
    now = now or timezone.now()
    recent = (
        get_user_model()
        .objects.filter(
            wall.real(),
            is_active=True,
            date_joined__gte=now - timedelta(days=FIRST_DAYS + 1),
            profile__getting_started_emails=True,
        )
        .exclude(email="")
        .select_related("profile")
    )
    return sum(1 for user in recent if send_one(user, now))

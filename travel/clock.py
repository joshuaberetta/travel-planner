"""What time it is for a person. The server's clock is UTC: without this, late
in the evening there is a wrong "today" for people in half the world."""

from contextlib import contextmanager
from datetime import tzinfo
from zoneinfo import ZoneInfo

from django.utils import timezone

from . import visa
from .models import Status, Stay


def named(name) -> ZoneInfo | None:
    """The zone a browser says it is in, if there is one called that."""
    if not isinstance(name, str) or not name or len(name) > 64:
        return None
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError):
        return None


def zone(user, given: str = "") -> tzinfo | None:
    """The zone the person is in: what their browser said, else where they are
    staying now, else their home. None when nothing tells."""
    if found := named(given):
        return found
    today = timezone.localdate()
    stay = (
        Stay.objects.filter(person__user=user, start_date__lte=today, end_date__gte=today)
        .exclude(status=Status.IDEA)
        .select_related("place")
        .order_by("-start_date")
        .first()
    )
    place = stay.place if stay else user.profile.home_base
    return visa.zone_of_place(place) if place else None


@contextmanager
def at(where: tzinfo | None):
    """Do something on that clock: "today" is the day it is there."""
    with timezone.override(where or timezone.get_default_timezone()):
        yield


def now_line(where: tzinfo | None) -> str:
    """The date and time there, for the model."""
    now = timezone.now().astimezone(where or timezone.get_default_timezone())
    name = getattr(where, "key", "") or f"UTC{now:%z}"
    known = f"in the traveller's time zone, {name}" if where else "UTC; their zone is not known"
    return f"Today is {now:%A %-d %B %Y} and it is {now:%H:%M} ({known})."

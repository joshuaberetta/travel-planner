"""Bookings by type: the few groups a person thinks in, over the kinds a
booking can have. The bookings page and list_bookings use the same ones."""

from datetime import timedelta

from django.db.models import Q
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import pgettext_lazy

from .models import Booking

K = Booking.Kind
# key: (what the page calls it, the kinds in it). Every kind is in one group.
TYPES = {
    # Not the word for the stays of a plan: what is booked is a place to sleep.
    "stays": (pgettext_lazy("booking", "Stays"), (K.LODGING,)),
    "transport": (_l("Transport"), (K.FLIGHT, K.TRAIN, K.BUS, K.FERRY, K.TRANSFER)),
    "car": (_l("Car hire"), (K.CAR,)),
    "restaurants": (_l("Restaurants"), (K.RESTAURANT,)),
    "activities": (_l("Activities"), (K.EXPERIENCE, K.TICKET)),
    "other": (_l("Other"), (K.OTHER,)),
}


# With no end given, a booking counts as going on for this long after it began.
OPEN_FOR = timedelta(hours=4)
# What a new booking starts as where a type has several kinds; else its only kind.
STARTS_AS = {"activities": K.EXPERIENCE.value}


def is_over(booking, now) -> bool:
    """Over once it has ended; with no end given, a few hours after it began."""
    return (booking.ends_at or booking.starts_at + OPEN_FOR) < now


def not_over(now) -> Q:
    """The same rule, for a query."""
    return Q(ends_at__gte=now) | Q(ends_at__isnull=True, starts_at__gte=now - OPEN_FOR)


def starts_as(key: str) -> str:
    """The kind a new booking of this type starts as; none where the form's own
    first choice is right (transport starts as a flight)."""
    mine = kinds(key)
    return mine[0] if len(mine) == 1 else STARTS_AS.get(key, "")


def kinds(key: str) -> tuple[str, ...]:
    """The kinds in a type, as they are stored."""
    return tuple(k.value for k in TYPES[key][1])


def in_use(bookings) -> list[str]:
    """The types these bookings are of, in the order they are shown."""
    have = {b.kind for b in bookings}
    return [key for key in TYPES if have.intersection(kinds(key))]

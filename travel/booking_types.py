"""Bookings by type: the few groups a person thinks in, over the kinds a
booking can have. The bookings page and list_bookings use the same ones."""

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


def kinds(key: str) -> tuple[str, ...]:
    """The kinds in a type, as they are stored."""
    return tuple(k.value for k in TYPES[key][1])


def in_use(bookings) -> list[str]:
    """The types these bookings are of, in the order they are shown."""
    have = {b.kind for b in bookings}
    return [key for key in TYPES if have.intersection(kinds(key))]

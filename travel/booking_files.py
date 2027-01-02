"""Documents on your own bookings: tickets, confirmations, boarding passes.
Kept as they were sent, as a code on them has to scan, and for the owner alone."""

from django.core.files.base import ContentFile
from django.db import transaction
from django.urls import reverse
from django.utils.translation import gettext as _

from . import stored
from .models import Booking, BookingFile
from .services import NotFound

MAX_FILES = 6


def add(user, booking, name: str, data: bytes) -> BookingFile:
    """Put a document on one of the user's own bookings."""
    if booking.owner_id != user.pk:
        raise NotFound(_("No such booking."))
    ending, name, body = stored.as_sent(name, data)
    with transaction.atomic():
        # One at a time, so that two sent together don't both take the last place.
        Booking.objects.select_for_update().get(pk=booking.pk)
        if booking.files.count() >= MAX_FILES:
            raise stored.FileError(
                _("A booking can have %(max)s files at most.") % {"max": MAX_FILES}
            )
        row = BookingFile(booking=booking, name=name[-200:], size=len(body))
        row.file.save(f"ticket{ending}", ContentFile(body), save=True)
    return row


def get(user, pk) -> BookingFile:
    try:
        return BookingFile.objects.select_related("booking").get(pk=int(pk), booking__owner=user)
    except (BookingFile.DoesNotExist, TypeError, ValueError, OverflowError):
        raise NotFound(_("No such file.")) from None


def remove(user, pk) -> str:
    row = get(user, pk)
    booking, name = row.booking, row.name
    if booking.ticket and booking.ticket.name == row.file.name:
        # It was there before a booking could hold several.
        Booking.objects.filter(pk=booking.pk).update(ticket="", ticket_name="")
    row.delete()  # the file goes with it (see signals)
    return name


def read(row) -> bytes:
    with row.file.open("rb") as f:
        return f.read()


def shown(booking) -> list[dict]:
    """Its documents as a page shows them."""
    return [
        {"id": f.pk, **stored.shown(f.file, f.name, reverse("travel:booking_file", args=[f.pk]))}
        for f in booking.files.all()
    ]

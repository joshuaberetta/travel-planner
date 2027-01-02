"""Documents on your own bookings: tickets, confirmations, boarding passes.
Kept as they were sent, as a code on them has to scan, and for the owner alone,
unless they share one with the travel partner who edits its stay."""

from django.core.files.base import ContentFile
from django.db import transaction
from django.urls import reverse
from django.utils.translation import gettext as _

from . import access, stored
from .models import Booking, BookingFile
from .services import NotFound, by_ref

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


def open_to(user, pk) -> BookingFile:
    """A document to read: the user's own, or one that is shared with them."""
    try:
        return get(user, pk)
    except NotFound:
        row = (
            BookingFile.objects.select_related("booking__stay__person")
            .filter(with_partner=True, **by_ref(pk))
            .first()
        )
        if row is None or not _partner_sees(user, row.booking):
            raise
        return row


def _partner_sees(user, booking) -> bool:
    stay = booking.stay
    return bool(stay and stay.person.user_id == booking.owner_id and access.can_work(user, stay))


def share(user, pk, on: bool) -> BookingFile:
    """Show one document to the partner the stay is edited with, or stop."""
    row = get(user, pk)
    row.with_partner = bool(on)
    row.save(update_fields=["with_partner"])
    return row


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


def shown(booking, user=None) -> list[dict]:
    """Its documents as a page shows them: all to its owner, and to `user`,
    when someone else's page it is, only those shared with them."""
    files = booking.files.all()
    if user is not None and user.pk != booking.owner_id:
        files = [f for f in files if f.with_partner] if _partner_sees(user, booking) else []
    return [
        {"id": f.pk, **stored.shown(f.file, f.name, reverse("travel:booking_file", args=[f.pk]))}
        for f in files
    ]

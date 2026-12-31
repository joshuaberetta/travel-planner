"""One-time links that take a receipt for one expense.

An assistant can't write a phone photo out as text, so it asks for a link
and sends the original file to it, or hands the link to the person, who
picks the photo on a small page. The link is for one expense of one person,
works once and for a quarter of an hour, and only its hash is kept. What
arrives is checked and stored exactly as any other receipt (receipts.add).
"""

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from . import limits, receipts
from .dates import format_dates
from .models import ReceiptUpload
from .services import ServiceError

MINUTES = 15
REFUSALS = 5  # files refused at one link before it stops working
LINKS_AN_HOUR = 30  # per account


class LinkError(ServiceError):
    """The link opens nothing (any more)."""


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def address() -> str:
    """Where the file is sent, and where the page is. The key is never part of it."""
    return settings.SITE_URL.rstrip("/") + reverse("travel:receipt_upload")


def make(user, expense) -> tuple[str, ReceiptUpload]:
    """A new link for one of the user's own expenses: (its key, the row). The
    key is returned once and not kept."""
    receipts._expense(user, expense)
    if limits._over(f"receipt-links:{user.pk}", LINKS_AN_HOUR, limits.HOUR):
        raise ServiceError(_("Too many upload links in an hour. Try again later."))
    token = secrets.token_urlsafe(32)
    row = ReceiptUpload.objects.create(
        expense=expense,
        user=user,
        token_hash=_hash(token),
        expires=timezone.now() + timedelta(minutes=MINUTES),
    )
    return token, row


def _gone() -> LinkError:
    return LinkError(_("This link doesn't work any more. Ask for a new one."))


def _open(token, lock: bool = False) -> ReceiptUpload:
    rows = ReceiptUpload.objects.select_related("expense", "user")
    if lock:
        rows = rows.select_for_update(of=("self",))
    row = rows.filter(token_hash=_hash(str(token or ""))).first()
    if (
        row is None
        or row.used
        or row.expires <= timezone.now()
        or row.refused >= REFUSALS
        or row.expense.owner_id != row.user_id
        or not row.user.is_active
    ):
        raise _gone()
    return row


def about(token) -> dict:
    """What the page shows, to recognise the expense by: nothing else."""
    expense = _open(token).expense
    amount = expense.actual if expense.actual is not None else expense.planned
    return {
        "name": expense.description,
        "amount": f"{amount} {expense.currency}" if amount is not None else "",
        "date": format_dates(expense.date, expense.date) if expense.date else "",
    }


def use(token, name: str, data: bytes):
    """Attach the file sent to a link, which is then used up. A file that is
    refused leaves the link open for another, a few times."""
    with transaction.atomic():
        row = _open(token, lock=True)
        try:
            receipt = receipts.add(row.user, row.expense, name, data)
        except receipts.ReceiptError as exc:
            row.refused += 1
            row.save(update_fields=["refused"])
            refused = exc
        else:
            refused = None
            row.used = timezone.now()
            row.save(update_fields=["used"])
    if refused is not None:
        raise refused
    return receipt

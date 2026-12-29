"""Early check-in and late checkout: whether a place to stay allows each,
from or until when, and what it costs. Kept on lodging bookings and on the
offers of a handoff board, and empty until somebody has asked: an unknown
must never read as a no."""

import re
from decimal import Decimal

from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from .dates import write
from .language import amount

CLOCK = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
PARTS = ("early_checkin", "late_checkout")
FIELDS = tuple(f"{part}{end}" for part in PARTS for end in ("", "_time", "_fee"))


class Answer(models.TextChoices):
    YES = "yes", _l("Yes")
    NO = "no", _l("No")
    ON_REQUEST = "on_request", _l("On request, not promised")


def _answer(label):
    return models.CharField(label, max_length=10, choices=Answer.choices, blank=True)


def _time(label):
    return models.CharField(
        label,
        max_length=5,
        blank=True,
        validators=[RegexValidator(CLOCK, _l("A time like 12:00."))],
        help_text=_l("Local time, like 12:00."),
    )


def _fee(label):
    return models.DecimalField(
        label,
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
        help_text=_l("In the booking's currency. 0 if it is free."),
    )


class Flex(models.Model):
    early_checkin = _answer(_l("Early check-in"))
    early_checkin_time = _time(_l("Early check-in from"))
    early_checkin_fee = _fee(_l("Early check-in fee"))
    late_checkout = _answer(_l("Late checkout"))
    late_checkout_time = _time(_l("Late checkout until"))
    late_checkout_fee = _fee(_l("Late checkout fee"))
    # What was found about the place on the things its owner wants checked,
    # each with where it was read (travel.stayprefs). The owner's eyes only.
    checks = models.JSONField(default=list, blank=True, editable=False)

    class Meta:
        abstract = True


def clean(data: dict, error=ValueError) -> dict:
    """The fields among `data`, checked. Only what is sent is returned."""
    out = {}
    for part in PARTS:
        if part in data:
            value = str(data[part] or "").strip().lower().replace(" ", "_")
            if value in ("not_asked", "unknown"):
                value = ""
            if value and value not in Answer.values:
                raise error(f"{part} must be one of: {', '.join(Answer.values)}, or empty.")
            out[part] = value
        name = f"{part}_time"
        if name in data:
            value = str(data[name] or "").strip()
            if value and not CLOCK.match(value):
                raise error(f"{name} must be a local time like 12:00.")
            out[name] = value
        name = f"{part}_fee"
        if name in data:
            raw = data[name]
            if raw is None or not str(raw).strip():
                out[name] = None
                continue
            from .budgets import read_amount  # not at the top: budgets reads the models

            fee = read_amount(raw)
            if fee is None:
                raise error(f"{name} must be a number, like 20 or 0.")
            fee = fee.quantize(Decimal("0.01"))
            if not 0 <= fee < Decimal("10000000000"):
                raise error(f"{name} must be zero or more.")
            out[name] = fee
    return out


def values(obj) -> dict:
    """The six fields as plain data."""
    out = {}
    for part in PARTS:
        fee = getattr(obj, f"{part}_fee")
        out[part] = getattr(obj, part) or None
        out[f"{part}_time"] = getattr(obj, f"{part}_time")
        out[f"{part}_fee"] = str(fee) if fee is not None else None
    return out


def _zoned(obj, time: str, late: bool) -> str:
    """The time with the zone it is on: a booking's own, at that end of it."""
    at = (getattr(obj, "local_end", None) if late else None) or getattr(obj, "local_start", None)
    return f"{time} {write(at, 'T')}" if at else str(time)


def lines(obj, currency: str = "", fees: bool = True) -> list[str]:
    """Both as sentences: "Early check-in: yes, from 12:00, 20 EUR". Without
    `fees` for someone else's booking: what it cost stays the owner's."""
    out = []
    for part, label, when in (
        ("early_checkin", _("Early check-in"), _("from %(time)s")),
        ("late_checkout", _("Late checkout"), _("until %(time)s")),
    ):
        answer, time, fee = (getattr(obj, part + end) for end in ("", "_time", "_fee"))
        said = str(Answer(answer).label).lower() if answer else _("not asked yet")
        bits = [said]
        if time:
            at = _zoned(obj, time, late=part == "late_checkout")
            bits.append(when % {"time": at})
        if fees and fee is not None:
            bits.append(
                _("free")
                if fee == 0
                else f"{amount(fee, 0 if fee == int(fee) else 2)} {currency}".strip()
            )
        out.append(f"{label}: {', '.join(bits)}")
    return out

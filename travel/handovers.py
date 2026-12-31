"""Handovers: the moments a booking asks something of its owner. A hire is
picked up and returned, a place to stay is checked into and out of, a journey
departs. A booking's end matters as much as its start, and both are told on
the clock where they happen: "today" is today there, not where the server is.

Private to the booking's owner, like the bookings themselves."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.utils import formats, timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import flex, present
from .dates import write
from .models import Booking
from .pages import url

PICK_UP, RETURN, CHECK_IN, CHECK_OUT, DEPART = (
    "pick_up",
    "return",
    "check_in",
    "check_out",
    "depart",
)
TABLE, ACTIVITY = "table", "activity"  # somewhere to be at a set time
LABELS = {
    PICK_UP: _l("Pick up"),
    RETURN: _l("Return"),
    CHECK_IN: _l("Check in"),
    CHECK_OUT: _l("Check out"),
    DEPART: _l("Depart"),
    TABLE: _l("Table"),
    ACTIVITY: _l("Activity"),
}
# What a booking's start and end ask for, by kind.
STARTS = {
    "car": PICK_UP,
    "lodging": CHECK_IN,
    "restaurant": TABLE,
    "experience": ACTIVITY,
    **dict.fromkeys(Booking.TRANSPORT, DEPART),
}
# One row from start to end, not a row for each.
SPANS = (TABLE, ACTIVITY)
ENDS = {"car": RETURN, "lodging": CHECK_OUT}
ENDING = (RETURN, CHECK_OUT)
REACH = timedelta(days=3)  # no zone is further than this from "today and tomorrow"
ARRIVES_WITHIN = timedelta(hours=12)


@dataclass
class Handover:
    booking: Booking
    action: str
    at: datetime  # on the clock where it happens
    after: datetime  # where it falls in the order of the day

    @property
    def label(self) -> str:
        return str(LABELS[self.action])


def moments(b: Booking) -> list[tuple[str, datetime]]:
    out = []
    if b.kind in STARTS:
        out.append((STARTS[b.kind], b.local_start))
    if b.kind in ENDS and b.ends_at:
        out.append((ENDS[b.kind], b.local_end))
    return out


def _mine(user, start: datetime, end: datetime) -> list[Booking]:
    from django.db.models import Q

    return list(
        Booking.objects.filter(owner=user, kind__in=STARTS)
        .filter(Q(starts_at__range=(start, end)) | Q(ends_at__range=(start, end)))
        .select_related("stay__place")
    )


def _arrival(b: Booking) -> datetime:
    return b.ends_at or b.starts_at


def in_order(bookings: list[Booking]) -> dict[int, datetime]:
    """When each booking starts, for putting them in the order they happen.
    A room is ready "from 15:00", but nobody checks in before they get there:
    a check-in sorts after the journey that arrives once it has opened."""
    journeys = [b for b in bookings if b.kind in Booking.TRANSPORT]
    order = {}
    for b in bookings:
        order[b.pk] = b.starts_at
        if b.kind != "lodging":
            continue
        landed = [
            _arrival(j)
            for j in journeys
            if b.starts_at - timedelta(days=1) <= j.starts_at <= b.starts_at + ARRIVES_WITHIN
            and _arrival(j) > b.starts_at
        ]
        if landed:
            order[b.pk] = max(landed) + timedelta(seconds=1)
    return order


def sort_bookings(bookings) -> list[Booking]:
    bookings = list(bookings)
    order = in_order(bookings)
    return sorted(bookings, key=lambda b: (order[b.pk], b.pk))


def _all(user, start: datetime, end: datetime) -> list[Handover]:
    bookings = _mine(user, start, end)
    order = in_order(bookings)
    found = [
        Handover(b, action, at, at if action in ENDING else order[b.pk])
        for b in bookings
        for action, at in moments(b)
    ]
    return sorted(found, key=lambda h: (h.after, h.booking.pk))


def soon(user, now: datetime | None = None) -> list[tuple[str, Handover]]:
    """Today's and tomorrow's handovers, each with "today" or "tomorrow" as
    its own time zone has it, in the order they happen."""
    now = now or timezone.now()
    out = []
    for h in _all(user, now - REACH, now + REACH):
        days = (h.at.date() - now.astimezone(h.at.tzinfo).date()).days
        if days in (0, 1):
            out.append(("today" if days == 0 else "tomorrow", h))
    return out


def between(user, first, last) -> list[Handover]:
    """Every handover from `first` to `last`, by the date where it happens."""
    start = timezone.make_aware(datetime.combine(first, datetime.min.time())) - timedelta(days=1)
    end = timezone.make_aware(datetime.combine(last, datetime.max.time())) + timedelta(days=1)
    return [h for h in _all(user, start, end) if first <= h.at.date() <= last]


def name(b: Booking) -> str:
    """A journey with its route; a hire or a room by its name, the place apart."""
    return b.label if b.kind in Booking.TRANSPORT else b.name


def provider(b: Booking) -> str:
    """Who it is booked with, when the name shown doesn't already say: a
    table titled "Dinner" still names the restaurant."""
    given = b.provider.strip()
    return "" if not given or given.casefold() in name(b).casefold() else given


def place(h: Handover) -> str:
    """Where to be: for a return, where it goes back."""
    b = h.booking
    if h.action in (RETURN, CHECK_IN, CHECK_OUT, *SPANS):
        where = b.destination or b.origin
    else:
        where = b.origin or b.destination
    if not where and b.stay_id and h.action != DEPART:
        where = present.place_label(b.stay.place)
    said = f"{name(b)} {provider(b)}".casefold()
    return "" if where.casefold() in said else where


def due(b: Booking, now: datetime | None = None) -> dict | None:
    """For a hire or a place to stay that has started: what ends it and when,
    as "Return Mon 28 Dec, 17:00". None before it starts and for other kinds."""
    now = now or timezone.now()
    if b.kind not in ENDS or not b.ends_at or b.starts_at > now:
        return None
    end = b.local_end
    days = (end.date() - now.astimezone(end.tzinfo).date()).days
    return {
        "text": _("%(action)s %(when)s")
        % {"action": LABELS[ENDS[b.kind]], "when": write(end, "D j M, H:i")},
        "soon": 0 <= days <= 1 and b.ends_at >= now,
        "passed": b.ends_at < now,
    }


def _until(h: Handover) -> str:
    """When a table or an activity ends, if it ends the day it starts."""
    end = h.booking.local_end if h.action in SPANS else None
    if end is None or end.date() != h.at.date():
        return ""
    return formats.time_format(end, "H:i")


def rows(user, now: datetime | None = None) -> list[dict]:
    """The "Today and tomorrow" block: a group per day, a row per handover."""
    now = now or timezone.now()
    found = soon(user, now)
    zones = {h.at.utcoffset() for _day, h in found}
    groups: dict[str, dict] = {}
    before = None
    for day, h in found:
        b = h.booking
        offset = h.at.utcoffset()
        group = groups.setdefault(
            day,
            {
                "day": day,
                "label": _("Today") if day == "today" else _("Tomorrow"),
                "date": write(h.at, "D j M"),
                "items": [],
            },
        )
        group["items"].append(
            {
                "id": f"{b.pk}-{h.action}",
                "action": h.action,
                "action_label": h.label,
                "kind": b.kind,
                "time": formats.time_format(h.at, "H:i"),
                "until": _until(h),
                # The zone only when it isn't the one the row before was in.
                "zone": write(h.at, "T") if len(zones) > 1 and offset != before else "",
                "from": h.action == CHECK_IN,
                "passed": (b.ends_at if h.action in SPANS and b.ends_at else h.at) < now,
                "late": h.at < now and h.action in ENDING,
                "name": name(b),
                "provider": provider(b),
                "place": place(h),
                "notes": b.notes,
                # An early check-in or late checkout, once there is an answer to show.
                "extra": flex.lines(b, b.currency)
                if b.kind == "lodging" and (b.early_checkin or b.late_checkout)
                else [],
                "phone": b.phone,
                "url": url("booking_detail", b.code),
            }
        )
        before = offset
    return [groups[d] for d in ("today", "tomorrow") if d in groups]


def plain(user, now: datetime | None = None, kinds: tuple[str, ...] = ()) -> list[dict]:
    """The same for the connector: plain data, no wording to translate. `kinds`
    keeps only those of bookings of these kinds."""
    return [
        {
            "day": day,
            "action": h.action,
            "at": h.at.isoformat(),
            "until": h.booking.local_end.isoformat()
            if h.action in SPANS and h.booking.ends_at
            else None,
            "time_zone": getattr(h.at.tzinfo, "key", ""),
            "booking_id": h.booking.pk,
            "label": name(h.booking),
            "provider": provider(h.booking),
            "place": place(h),
            "notes": h.booking.notes,
        }
        for day, h in soon(user, now)
        if not kinds or h.booking.kind in kinds
    ]

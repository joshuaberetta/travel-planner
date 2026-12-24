"""Travel days: the bookings that move you, read as one journey.

A day's transport bookings (flight, train, bus, ferry, transfer) are put in
time order with the wait between each pair. A booking sold as one ticket in
parts ("van, then ferry") counts each part as a leg. Two bookings that
overlap, or that leave too little time to change, come with a warning.
"""

from datetime import timedelta

from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from .dates import write
from .models import Booking

# Less than this between two bookings is worth a warning.
TIGHT = timedelta(minutes=20)
TIGHT_BEFORE_FLIGHT = timedelta(minutes=90)
ICONS = {
    "flight": "✈︎",
    "train": "🚆",
    "bus": "🚌",
    "ferry": "⛴",
    "transfer": "🚐",
    "car": "🚗",
    "lodging": "🛏",
    "ticket": "🎟",
    "restaurant": "🍽",
    "experience": "🎓",
}


def length(delta: timedelta) -> str:
    """5 h 25 min, 40 min, 2 h."""
    minutes = max(0, int(delta.total_seconds() // 60))
    hours, minutes = divmod(minutes, 60)
    if hours and minutes:
        return _("%(hours)s h %(minutes)s min") % {"hours": hours, "minutes": minutes}
    if hours:
        return _("%(hours)s h") % {"hours": hours}
    return _("%(minutes)s min") % {"minutes": minutes}


def _kind_label(kind: str) -> str:
    return str(dict(Booking.Kind.choices).get(kind, kind))


def _legs(b: Booking) -> list[dict]:
    if b.legs:
        return [
            {
                "kind": leg["kind"],
                "kind_label": _kind_label(leg["kind"]),
                "icon": ICONS.get(leg["kind"], "•"),
                "route": " → ".join(p for p in (leg.get("origin"), leg.get("destination")) if p),
                "when": " – ".join(t[-5:] for t in (leg.get("departs"), leg.get("arrives")) if t),
                "booking_id": b.pk,
            }
            for leg in b.legs
        ]
    start, end = b.local_start, b.local_end
    when = write(start, "H:i")
    if end:
        when += " – " + write(end, "H:i" if end.date() == start.date() else "D j M, H:i")
    return [
        {
            "kind": b.kind,
            "kind_label": b.get_kind_display(),
            "icon": ICONS.get(b.kind, "•"),
            "route": b.route or b.name,
            "when": when,
            "booking_id": b.pk,
        }
    ]


def plans(bookings, stay=None) -> list[dict]:
    """What is booked to do at a set time (a table, a class, a show), in time
    order. With a stay: only what belongs to it, or falls within its dates."""
    rows = []
    for b in sorted(bookings, key=lambda b: (b.starts_at, b.pk)):
        if b.kind not in Booking.PLANS:
            continue
        day = b.local_start.date()
        if stay is not None and b.stay_id != stay.pk:
            if b.stay_id or not (stay.start_date <= day <= stay.end_date):
                continue
        start, end = b.local_start, b.local_end
        when = write(start, "H:i")
        if end and end.date() == day:
            when += " – " + write(end, "H:i")
        rows.append(
            {
                "id": b.pk,
                "kind": b.kind,
                "kind_label": b.get_kind_display(),
                "icon": ICONS.get(b.kind, "•"),
                "name": b.name,
                "where": b.where,
                "date": day.isoformat(),
                "day": write(day, "D j M"),
                "when": when,
                "party_size": b.party_size,
                "code": b.code,
            }
        )
    return rows


def between(a: Booking, b: Booking) -> dict | None:
    """The wait between two bookings in time order, or what is wrong between
    them. None when the first has no end to measure from."""
    if a.ends_at is None:
        return None
    gap = b.starts_at - a.ends_at
    place = a.destination or b.origin
    if gap < timedelta(0):
        return {
            "kind": "overlap",
            "minutes": int(gap.total_seconds() // 60),
            "text": _("“%(a)s” has not ended when “%(b)s” starts.") % {"a": a.label, "b": b.label},
        }
    text = (
        _("%(time)s wait in %(place)s") % {"time": length(gap), "place": place}
        if place
        else _("%(time)s wait") % {"time": length(gap)}
    )
    limit = TIGHT_BEFORE_FLIGHT if b.kind == Booking.Kind.FLIGHT else TIGHT
    return {
        "kind": "tight" if gap < limit else "wait",
        "minutes": int(gap.total_seconds() // 60),
        "text": text,
        "place": place,
    }


def travel_days(bookings) -> list[dict]:
    """The transport among these bookings, one row per day it starts on."""
    rows = sorted(
        (b for b in bookings if b.kind in Booking.TRANSPORT), key=lambda b: (b.starts_at, b.pk)
    )
    days: dict = {}
    for b in rows:
        days.setdefault(b.local_start.date(), []).append(b)
    out = []
    for day, items in days.items():
        parts, warnings, people = [], [], {}
        for i, b in enumerate(items):
            if i:
                gap = between(items[i - 1], b)
                if gap:
                    parts.append({"type": "wait", **gap})
                    if gap["kind"] == "overlap":
                        warnings.append(gap["text"])
                    elif gap["kind"] == "tight":
                        warnings.append(
                            _("Only %(time)s between “%(a)s” and “%(b)s”.")
                            % {
                                "time": length(timedelta(minutes=gap["minutes"])),
                                "a": items[i - 1].label,
                                "b": b.label,
                            }
                        )
            for leg in _legs(b):
                parts.append({"type": "leg", **leg})
            for p in b.people.all():
                people[p.pk] = p.name
        legs = sum(1 for p in parts if p["type"] == "leg")
        travellers = max(len(people), 1)
        first, last = items[0], items[-1]
        ends = last.local_end or last.local_start
        out.append(
            {
                "date": day.isoformat(),
                "day": write(day, "D j M Y"),
                "route": " → ".join(p for p in (first.origin, last.destination) if p),
                "from": write(first.local_start, "H:i"),
                "to": write(ends, "H:i" if ends.date() == day else "D j M, H:i"),
                "legs": legs,
                "legs_label": ngettext("%(count)s leg", "%(count)s legs", legs) % {"count": legs},
                "travellers": travellers,
                "travellers_label": ngettext(
                    "%(count)s traveller", "%(count)s travellers", travellers
                )
                % {"count": travellers},
                "names": list(people.values()),
                "parts": parts,
                "warnings": warnings,
                "booking_ids": [b.pk for b in items],
            }
        )
    return out


def clashes(booking: Booking) -> list[str]:
    """What is wrong between one transport booking and the owner's others
    around it: an overlap, or too little time to change."""
    if booking.kind not in Booking.TRANSPORT:
        return []
    end = booking.ends_at or booking.starts_at
    others = Booking.objects.filter(
        owner_id=booking.owner_id,
        kind__in=Booking.TRANSPORT,
        starts_at__lte=end + TIGHT_BEFORE_FLIGHT,
        starts_at__gte=booking.starts_at - timedelta(days=2),
    ).exclude(pk=booking.pk)
    out = []
    for other in others:
        a, b = sorted((booking, other), key=lambda x: (x.starts_at, x.pk or 0))
        gap = between(a, b)
        if gap and gap["kind"] == "overlap":
            out.append(gap["text"])
        elif gap and gap["kind"] == "tight":
            out.append(
                _("Only %(time)s between “%(a)s” and “%(b)s”.")
                % {"time": length(timedelta(minutes=gap["minutes"])), "a": a.label, "b": b.label}
            )
    return out

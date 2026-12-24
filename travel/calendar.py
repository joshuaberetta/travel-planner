"""A private iCal feed per user (RFC 5545), so stays show up in Google
Calendar, Apple Calendar or Outlook. The URL holds a random key; anyone
with it can read the feed, so it can be reset from the profile.

What goes in: your own stays and events, and (if you choose) stays and
events of people you follow, at the level they share with you. Never
notes, and never anything at Busy level.
"""

import secrets
from datetime import UTC, datetime, timedelta

from django.utils import timezone
from django.utils.translation import gettext as _

from . import access, present, services
from .access import Level
from .language import speaking
from .models import Booking, Profile, Status

PRODID = "-//Travel planner//Calendar feed//EN"
PAST_DAYS = 365


def new_key() -> str:
    return secrets.token_urlsafe(24)


def token_for(profile: Profile) -> str:
    return f"{profile.user_id}-{profile.calendar_key}" if profile.calendar_key else ""


def profile_for_token(token: str) -> Profile | None:
    user_id, _dash, key = token.partition("-")
    if not user_id.isdigit() or not key:
        return None
    profile = Profile.objects.filter(user_id=int(user_id)).select_related("user").first()
    if profile is None or not profile.calendar_key or not profile.user.is_active:
        return None
    if not secrets.compare_digest(profile.calendar_key, key):
        return None
    return profile


def _escape(text: str) -> str:
    return (
        (text or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _fold(line: str) -> str:
    """Lines longer than 75 octets continue on the next line after a space."""
    raw = line.encode()
    if len(raw) <= 75:
        return line
    parts, start = [], 0
    while start < len(raw):
        end = min(start + (75 if not parts else 74), len(raw))
        while end < len(raw) and (raw[end] & 0xC0) == 0x80:  # don't split a character
            end -= 1
        parts.append(raw[start:end].decode())
        start = end
    return "\r\n ".join(parts)


def _event(uid, stamp, start, end, summary, location="", description="", status="", url=""):
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{stamp}",
        f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
        f"DTEND;VALUE=DATE:{end + timedelta(days=1):%Y%m%d}",
        f"SUMMARY:{_escape(summary)}",
        "TRANSP:TRANSPARENT",
    ]
    if location:
        lines.append(f"LOCATION:{_escape(location)}")
    if description:
        lines.append(f"DESCRIPTION:{_escape(description)}")
    if status:
        lines.append(f"STATUS:{status}")
    if url:
        lines.append(f"URL:{url}")
    lines.append("END:VEVENT")
    return lines


def _timed(uid, stamp, start: datetime, end: datetime, summary, location="", description=""):
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{stamp}",
        f"DTSTART:{_stamp(start)}",
        f"DTEND:{_stamp(end)}",
        f"SUMMARY:{_escape(summary)}",
    ]
    if location:
        lines.append(f"LOCATION:{_escape(location)}")
    if description:
        lines.append(f"DESCRIPTION:{_escape(description)}")
    lines.append("END:VEVENT")
    return lines


ICONS = {
    "flight": "✈",
    "train": "🚆",
    "bus": "🚌",
    "car": "🚗",
    "lodging": "🛏",
    "ticket": "🎟",
    "restaurant": "🍽",
    "experience": "🎓",
}


def _booking_events(b: Booking, host: str, site: str) -> list[str]:
    """A booking as calendar events, in UTC (calendars show local time).
    Lodging becomes a check-in and a check-out; the rest one event each."""
    icon = ICONS.get(b.kind, "•")
    ref = f" ({b.reference})" if b.reference else ""
    facts = [
        b.provider,
        (_("Seat or room: %(seat)s") % {"seat": b.seat}) if b.seat else "",
        f"{site}/bookings/",
    ]
    description = "\n".join(f for f in facts if f)
    stamp = _stamp(b.updated)
    if b.kind == Booking.Kind.LODGING:
        out = _timed(
            f"booking-{b.pk}-in@{host}",
            stamp,
            b.starts_at,
            b.starts_at + timedelta(minutes=30),
            _("%(icon)s Check in: %(label)s%(ref)s") % {"icon": icon, "label": b.label, "ref": ref},
            b.destination,
            description,
        )
        if b.ends_at:
            out += _timed(
                f"booking-{b.pk}-out@{host}",
                stamp,
                b.ends_at,
                b.ends_at + timedelta(minutes=30),
                _("%(icon)s Check out: %(label)s") % {"icon": icon, "label": b.label},
                b.destination,
                description,
            )
        return out
    end = b.ends_at or b.starts_at + timedelta(hours=1)
    return _timed(
        f"booking-{b.pk}@{host}",
        stamp,
        b.starts_at,
        end,
        f"{icon} {b.label}{ref}",
        b.origin,
        description,
    )


def _stamp(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def feed(user, *args, **kwargs) -> str:
    """The calendar in its owner's language (a calendar app sends none)."""
    with speaking(user):
        return _feed(user, *args, **kwargs)


def _feed(user, include_following: bool, host: str, site: str, include_bookings=False) -> str:
    since = timezone.localdate() - timedelta(days=PAST_DAYS)
    stays = services.stays_between(user, since)
    if not include_following:
        stays = stays.filter(person__in=access.editable_people(user))
    stays = access.with_levels(user, stays.select_related("person", "place"))
    events = access.visible_events(user).filter(end_date__gte=since)
    if not include_following:
        events = events.filter(person__in=access.editable_people(user))
    events = access.with_levels(user, events)

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Travel",
        "REFRESH-INTERVAL;VALUE=DURATION:PT6H",
        "X-PUBLISHED-TTL:PT6H",
    ]
    me = getattr(user, "person", None)
    for s in stays:
        if s.level < Level.LOCATION:
            continue
        mine = s.person_id == (me.pk if me else None)
        details = s.level >= Level.DETAILS
        where = present.place_label(s.place)
        title = s.label if details else where
        summary = title if mine else f"{s.person.name}: {title}"
        notes = []
        if s.dates_are_approximate:
            notes.append(
                _("Dates are %(precision)s.")
                % {"precision": s.get_date_precision_display().lower()}
            )
        if details and s.status != Status.CONFIRMED:
            notes.append(s.get_status_display())
        lines += _event(
            f"stay-{s.pk}@{host}",
            _stamp(s.updated),
            s.start_date,
            s.end_date,
            summary,
            location=str(s.place) if details else where,
            description=" ".join(notes),
            status="TENTATIVE" if s.status != Status.CONFIRMED else "CONFIRMED",
            url=f"{site}/stays/{s.pk}/",
        )
    for e in events:
        if e.level < Level.DETAILS:
            continue
        mine = e.person_id == (me.pk if me else None)
        summary = e.title if mine else f"{e.person.name}: {e.title}"
        place = e.effective_place
        lines += _event(
            f"event-{e.pk}@{host}",
            _stamp(e.updated),
            e.start_date,
            e.end_date,
            summary,
            location=str(place) if place else "",
            url=e.link,
        )
    if include_bookings:
        since_dt = timezone.now() - timedelta(days=PAST_DAYS)
        for b in Booking.objects.filter(owner=user, starts_at__gte=since_dt):
            lines += _booking_events(b, host, site)
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"

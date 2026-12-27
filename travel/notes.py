"""Travel-day notes: a short email to people the traveller chose, when they
set off and when they say they've arrived. And an email to the traveller
themselves the day before a stay starts.

- The people are a name and an email address; they need no account. Each gets
  one question first and nothing more until they say yes from its link. The
  same link stops the notes at any time.
- "Setting off" goes out by itself when a booked flight, train or bus is due
  to leave. It gives the booked times and says they are the booked times:
  nothing here follows the journey itself.
- "Arrived" only goes when the traveller says so.

A note names the journey's places and times and nothing else of a booking:
never its reference, seat or cost.
"""

from datetime import timedelta

from django.core import signing
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.utils import formats, timezone
from django.utils.translation import gettext as _

from . import dates, findings, handovers, limits, notify, now, wall, whatson
from .language import speaking
from .models import Booking, PlaceBrief, Status, Stay
from .models_social import NoteRecipient, TravelNote

SALT = "travel-notes"
MOST = 10  # people who may get one traveller's notes
LATE = timedelta(hours=3)  # a departure longer ago than this is not announced
ARRIVED_EVERY = timedelta(minutes=30)
JOURNEYS = [Booking.Kind.FLIGHT, Booking.Kind.TRAIN, Booking.Kind.BUS]
Kind = TravelNote.Kind
Answer = NoteRecipient.Status


class NoteError(Exception):
    pass


# --- The people --------------------------------------------------------------


def token(recipient: NoteRecipient) -> str:
    return signing.dumps(recipient.pk, salt=SALT)


def from_token(value: str) -> NoteRecipient | None:
    try:
        pk = signing.loads(value, salt=SALT)
    except signing.BadSignature:
        return None
    return NoteRecipient.objects.filter(pk=pk).select_related("owner__person").first()


def people(user):
    return NoteRecipient.objects.filter(owner=user)


def listening(user) -> list[NoteRecipient]:
    return list(people(user).filter(status=Answer.YES))


def add(user, name: str, email: str) -> NoteRecipient:
    """Add someone and ask them. Nothing else is sent until they say yes."""
    name, email = (name or "").strip()[:80], (email or "").strip().lower()
    if not name:
        raise NoteError(_("Give their name."))
    try:
        validate_email(email)
    except ValidationError:
        raise NoteError(_("That doesn't look like an email address.")) from None
    if email == (user.email or "").lower():
        raise NoteError(_("That's your own address."))
    if wall.is_test(user) or wall.test_address(email):
        # A made-up account never writes to an address, which could be anyone's.
        raise NoteError(_("Test accounts can't send travel notes."))
    if people(user).filter(email=email).exists():
        raise NoteError(_("%(email)s is already on your list.") % {"email": email})
    if not limits.mail_allowed(user, email):
        raise NoteError(_("That's a lot of requests for one day. Try again tomorrow."))
    if people(user).count() >= MOST:
        raise NoteError(_("At most %(most)s people can get your notes.") % {"most": MOST})
    try:
        with transaction.atomic():
            return NoteRecipient.objects.create(
                owner=user, name=name, email=email, asked_at=timezone.now()
            )
    except IntegrityError:
        raise NoteError(_("%(email)s is already on your list.") % {"email": email}) from None


def remove(user, pk) -> NoteRecipient:
    row = people(user).filter(pk=pk).first()
    if row is None:
        raise NoteError(_("That person isn't on your list."))
    row.delete()
    return row


def answer(recipient: NoteRecipient, yes: bool) -> NoteRecipient:
    recipient.status = Answer.YES if yes else Answer.STOPPED
    recipient.answered_at = timezone.now()
    recipient.save(update_fields=["status", "answered_at"])
    return recipient


# --- What a note says --------------------------------------------------------


def _clock(moment) -> str:
    return formats.time_format(moment, "H:i")


def _zone(moment) -> str:
    """'Lisbon time', from Europe/Lisbon; the offset when there is no city."""
    key = getattr(moment.tzinfo, "key", "") or ""
    if "/" in key:
        return _("%(city)s time") % {"city": key.rsplit("/", 1)[1].replace("_", " ")}
    return moment.strftime("UTC%z") if key != "UTC" else "UTC"


def journey(booking: Booking) -> dict:
    """What a note may say of a booking."""
    start, end = booking.local_start, booking.local_end
    return {
        "kind": booking.get_kind_display(),
        "name": booking.title or booking.provider,
        "origin": booking.origin,
        "destination": booking.destination,
        "leaves": _clock(start),
        "leaves_zone": _zone(start),
        "arrives": _clock(end) if end else "",
        "arrives_zone": _zone(end) if end else "",
        "arrives_day": dates.short_date(end.date()) if end and end.date() != start.date() else "",
    }


def _leaving_text(name: str, booking: Booking) -> str:
    if booking.destination:
        return _("%(name)s is setting off for %(place)s") % {
            "name": name,
            "place": booking.destination,
        }
    return _("%(name)s is setting off") % {"name": name}


def _send(user, kind: str, text: str, template: str, context: dict, **about) -> TravelNote:
    """Record the note, then email it. Recorded first, so a crash halfway
    never sends it twice."""
    to = listening(user)
    note = TravelNote.objects.create(owner=user, kind=kind, text=text[:300], **about)
    sent = 0
    with speaking(user):
        for person in to:
            sent += notify.travel_note(person, text, template, context)
    note.sent_to = sent
    note.save(update_fields=["sent_to"])
    return note


def due(now=None):
    """Journeys leaving about now, of travellers whose notes are on and have
    someone to go to, not yet announced."""
    now = now or timezone.now()
    told = TravelNote.objects.filter(kind=Kind.LEAVING, booking__isnull=False).values("booking_id")
    return (
        Booking.objects.filter(
            kind__in=JOURNEYS,
            starts_at__lte=now,
            starts_at__gt=now - LATE,
            owner__is_active=True,
            owner__profile__departure_notes=True,
            owner__note_recipients__status=Answer.YES,
        )
        .exclude(pk__in=told)
        .select_related("owner__person", "owner__profile")
        .distinct()
    )


def send_leaving(booking: Booking) -> TravelNote | None:
    user = booking.owner
    with speaking(user):
        text = _leaving_text(notify.display_name(user), booking)
    try:
        with transaction.atomic():
            return _send(
                user,
                Kind.LEAVING,
                text,
                "travel/email/note_leaving.txt",
                {"journey": journey(booking)},
                booking=booking,
            )
    except IntegrityError:
        return None  # another run got there first


def arrival_city(user, today=None) -> str:
    """Where the traveller most likely is: where the last journey announced
    today went, else the stay they are in, else the city they show."""
    today = today or timezone.localdate()
    last = (
        TravelNote.objects.filter(
            owner=user, kind=Kind.LEAVING, sent_at__gte=timezone.now() - timedelta(days=1)
        )
        .select_related("booking")
        .first()
    )
    if last and last.booking and last.booking.destination:
        return last.booking.destination
    stay = (
        Stay.objects.filter(
            person__user=user,
            status=Status.CONFIRMED,
            start_date__lte=today,
            end_date__gte=today,
        )
        .select_related("place")
        .order_by("-start_date")
        .first()
    )
    if stay:
        return stay.place.city or stay.place.name
    shown = now.mine(user, today)  # a city they set by hand
    return shown["city"] if shown and shown["source"] == "set" else ""


def send_arrived(user, city: str = "") -> TravelNote:
    """The traveller says they've arrived."""
    city = (city or "").strip()[:120]
    if not listening(user):
        raise NoteError(_("Nobody has said yes to your notes yet."))
    recent = TravelNote.objects.filter(
        owner=user, kind=Kind.ARRIVED, sent_at__gte=timezone.now() - ARRIVED_EVERY
    )
    if recent.exists():
        raise NoteError(_("You sent that a few minutes ago."))
    with speaking(user):
        name = notify.display_name(user)
        text = (
            _("%(name)s has arrived in %(place)s") % {"name": name, "place": city}
            if city
            else _("%(name)s has arrived") % {"name": name}
        )
    return _send(user, Kind.ARRIVED, text, "travel/email/note_arrived.txt", {})


def recent(user, count: int = 5):
    return TravelNote.objects.filter(owner=user).exclude(kind=Kind.BEFORE)[:count]


# --- The day before ----------------------------------------------------------


def _brief(place) -> PlaceBrief | None:
    city = (place.city or place.name or "").casefold()
    found = {
        b.city_key: b
        for b in PlaceBrief.objects.filter(country=place.country, city_key__in={"", city})
    }
    return found.get(city) or found.get("")


def tomorrow(today=None):
    """Confirmed stays starting tomorrow whose traveller wants the email and
    hasn't had it, away from their home base."""
    day = (today or timezone.localdate()) + timedelta(days=1)
    sent = TravelNote.objects.filter(kind=Kind.BEFORE, stay__isnull=False).values("stay_id")
    stays = (
        Stay.objects.filter(
            start_date=day,
            status=Status.CONFIRMED,
            person__user__is_active=True,
            person__user__profile__day_before_email=True,
        )
        .exclude(pk__in=sent)
        .select_related("place", "person__user__profile")
    )
    return [s for s in stays if s.place_id != s.person.user.profile.home_base_id]


def day_before(stay: Stay) -> dict:
    """What the email holds. Empty lists and no brief: nothing worth sending."""
    user = stay.person.user
    first, last = stay.start_date - timedelta(days=1), stay.start_date + timedelta(days=1)
    # What starts in those days, and what ends: a hire to return and a room
    # to check out of matter as much as the flight.
    booked = [
        (b.starts_at, b.local_start, b.label)
        for b in Booking.objects.filter(owner=user).order_by("starts_at")
        if first <= b.local_start.date() <= last and b.kind not in handovers.STARTS
    ] + [
        (
            h.after,
            h.at,
            _("%(action)s: %(what)s") % {"action": h.label, "what": handovers.name(h.booking)},
        )
        for h in handovers.between(user, first, last)
    ]
    return {
        "stay": stay,
        "bookings": [
            {
                "label": label,
                "day": dates.short_date(at.date()),
                "at": _clock(at),
                "zone": _zone(at),
            }
            for _order, at, label in sorted(booked, key=lambda row: row[0])
        ],
        "todo": findings.for_stay(user, stay)[:6],
        "brief": _brief(stay.place),
        "on": [
            {
                "title": h.title,
                "day": dates.short_date(max(h.starts, stay.start_date)),
                "venue": h.venue,
                "url": h.url,
            }
            for h in whatson.order(
                whatson.near(user, stay.place, stay.start_date, stay.end_date),
                whatson.likes(user),
            )[:5]
            if h.added_by_id != user.pk
        ],
        "listening": len(listening(user)),
    }


def send_day_before(stay: Stay) -> bool:
    user = stay.person.user
    with speaking(user):
        content = day_before(stay)
        if not (content["bookings"] or content["todo"] or content["brief"] or content["on"]):
            return False
        where = stay.place.city or stay.place.name
        try:
            with transaction.atomic():
                TravelNote.objects.create(
                    owner=user,
                    kind=Kind.BEFORE,
                    stay=stay,
                    text=_("Tomorrow: %(place)s") % {"place": where},
                    sent_to=1,
                )
        except IntegrityError:
            return False
        return notify.day_before_email(user, where, content)


def export_for(user) -> dict:
    return {
        "travel_note_people": [
            {"name": p.name, "email": p.email, "status": p.status, "added": p.created.isoformat()}
            for p in people(user)
        ],
        "travel_notes_sent": [
            {"kind": n.kind, "text": n.text, "sent": n.sent_at.isoformat(), "to": n.sent_to}
            for n in TravelNote.objects.filter(owner=user)
        ],
    }

"""Travel partners: two people who edit chosen stays and trips together.

One asks, the other accepts, and nothing opens by that. Each owner then picks
which of their own stays and trips the other may edit. This file decides who
may ask whom, what a partner may change and what ends it; `travel/access.py`
decides what they see. The website and the connector both come here.

What a partner may never do: delete the stay or trip (they can suggest it),
change who sees it, or open it to anyone. What they are never shown: costs,
budgets, documents the owner didn't share, and that anything else exists.
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from . import access, billing, notify, plan_checks, services, vee, wall
from .forms import BookingForm, EventForm, StayForm, TripForm, offer_once
from .language import speaking
from .models import (
    Booking,
    Change,
    EditedTogether,
    Event,
    Follow,
    OneStay,
    OwnNote,
    Partnership,
    Person,
    Stay,
    StayPermit,
    Trip,
    Visibility,
)
from .services import NotFound, ServiceError

MAX_NOTE = 5000
CLOSE_DAYS = 2  # two entries of one journey may differ this much at either end


def _no(text: str) -> ServiceError:
    return ServiceError(text, {"__all__": [text]})


# --- The partnership --------------------------------------------------------------


def _all(user):
    gone = wall.unreachable_ids(user)
    return (
        Partnership.objects.filter(Q(asker=user) | Q(asked=user))
        .exclude(Q(asker__in=gone) | Q(asked__in=gone))
        .select_related("asker__person", "asked__person")
    )


def partnerships(user):
    return list(_all(user).filter(accepted__isnull=False))


def waiting(user) -> tuple[list, list]:
    """(asked of me, asked by me), not answered yet."""
    rows = list(_all(user).filter(accepted=None))
    return [p for p in rows if p.asked_id == user.pk], [p for p in rows if p.asker_id == user.pk]


def get(user, pk, accepted: bool | None = True) -> Partnership:
    try:
        row = _all(user).filter(pk=int(pk)).first()
    except (TypeError, ValueError, OverflowError):
        row = None
    if row is None or (accepted is not None and bool(row.accepted) != accepted):
        raise NotFound(_("No such travel partner."))
    return row


def can_be_asked(user) -> list:
    """Whoever follows this user or is followed by them, and isn't a partner
    yet, nor asked. Only people who know of each other: asking by name or
    address would tell who has an account."""
    pairs = Follow.objects.filter(
        Q(follower=user) | Q(followed=user), status=Follow.Status.APPROVED
    ).values_list("follower_id", "followed_id")
    ids = {pk for pair in pairs for pk in pair} - {user.pk}
    ids -= wall.unreachable_ids(user)
    ids -= {pk for p in Partnership.objects.filter(Q(asker=user) | Q(asked=user))
            for pk in (p.asker_id, p.asked_id)}  # fmt: skip
    people = get_user_model().objects.filter(pk__in=ids, is_active=True)
    return list(people.select_related("person").order_by("person__name"))


@transaction.atomic
def ask(user, other) -> Partnership:
    """Ask someone to be a travel partner. Nothing changes until they accept."""
    if other.pk not in {p.pk for p in can_be_asked(user)}:
        raise _no(
            _(
                "You can ask someone who follows you or whom you follow, and who isn't your "
                "travel partner or asked already."
            )
        )
    row = Partnership.objects.create(asker=user, asked=other)
    name = notify.display_name(user)

    def tell():
        with speaking(other):
            notify.partner(
                other,
                _("%(name)s asks you to be travel partners") % {"name": name},
                "travel/email/partner_asked.txt",
                {"name": name},
            )

    transaction.on_commit(tell)
    return row


@transaction.atomic
def answer(user, pk, accept: bool) -> Partnership:
    row = Partnership.objects.select_for_update().filter(pk=get(user, pk, False).pk).first()
    if row is None or row.asked_id != user.pk or row.accepted:
        raise NotFound(_("No such request."))
    if not accept:
        row.delete()
        return row
    row.accepted = timezone.now()
    row.save(update_fields=["accepted"])
    name = notify.display_name(user)

    def tell():
        with speaking(row.asker):
            notify.partner(
                row.asker,
                _("%(name)s is now your travel partner") % {"name": name},
                "travel/email/partner_accepted.txt",
                {"name": name},
            )

    transaction.on_commit(tell)
    return row


@transaction.atomic
def end(user, pk) -> Partnership:
    """Either side ends it, or takes back or declines a request. The right to
    edit stops at once; what each added stays with the stay's owner. The other
    isn't told."""
    row = get(user, pk, None)
    row.delete()  # what was edited together goes with it, and the signals with that
    return row


def part(user, other) -> None:
    """A block ends it too, from whichever side."""
    Partnership.objects.filter(Q(asker=user, asked=other) | Q(asker=other, asked=user)).delete()


def set_new(user, row, on: bool) -> None:
    """The user's own choice: their new stays with both on them are edited together."""
    name = "asker_new" if row.asker_id == user.pk else "asked_new"
    setattr(row, name, bool(on))
    row.save(update_fields=[name])


def new_on(user, row) -> bool:
    return row.asker_new if row.asker_id == user.pk else row.asked_new


# --- What is edited together ---------------------------------------------------------


def opened_by(user, row) -> list[EditedTogether]:
    """What this user opened to the other person of the partnership."""
    return list(
        row.items.filter(Q(stay__person__user=user) | Q(trip__owner=user))
        .select_related("stay__place", "stay__person", "trip")
        .order_by("stay__start_date", "pk")
    )


def opened_to(user, row=None) -> list[EditedTogether]:
    """What the other person, or any partner, opened to this user."""
    rows = access.together_rows(user).exclude(
        Q(partnership__asker__in=wall.unreachable_ids(user))
        | Q(partnership__asked__in=wall.unreachable_ids(user))
    )
    if row is not None:
        rows = rows.filter(partnership=row)
    return list(
        rows.select_related(
            "stay__place", "stay__person", "trip__owner__person", "partnership"
        ).order_by("stay__start_date", "pk")
    )


def stays_to_choose(user):
    """The user's own stays from today on. An older one is opened from its own page."""
    return (
        Stay.objects.filter(person__user=user, end_date__gte=timezone.localdate())
        .select_related("place", "person")
        .order_by("start_date", "pk")
    )


def trips_to_choose(user):
    """Their own trips that aren't group trips: those have their own roles."""
    return Trip.objects.filter(owner=user, pot=False, shared=False).order_by("-pk")


def pick(user, stays=(), trips=()) -> list:
    """The user's own stays and trips with these ids, whatever their dates.
    One that isn't theirs reads as not there."""

    def found(model, mine, ids):
        ids = {int(i) for i in ids if str(i).isdecimal()}
        rows = list(model.objects.filter(mine, pk__in=ids))
        if len(rows) != len(ids):
            raise NotFound(_("No such stay.") if model is Stay else _("No such trip."))
        return rows

    return [
        *sorted(found(Stay, Q(person__user=user), stays), key=lambda s: (s.start_date, s.pk)),
        *found(Trip, Q(owner=user, pot=False, shared=False), trips),
    ]


def _key(item) -> dict:
    return {"trip": item} if isinstance(item, Trip) else {"stay": item}


@transaction.atomic
def open_up(user, row, items) -> int:
    """Edit these own stays and trips together with the partner. How many are new."""
    new = 0
    for item in items:
        if not access.can_edit(user, item):
            raise NotFound(_("No such stay."))
        new += EditedTogether.objects.get_or_create(partnership=row, **_key(item))[1]
    return new


@transaction.atomic
def close(user, item, row=None) -> int:
    """Stop editing one of the user's own stays or trips together."""
    if not access.can_edit(user, item):
        raise NotFound(_("No such stay."))
    rows = EditedTogether.objects.filter(**_key(item))
    if row is not None:
        rows = rows.filter(partnership=row)
    gone = list(rows)
    for one in gone:
        one.delete()
    return len(gone)


def with_whom(user, item) -> list[EditedTogether]:
    """The rows that open this item of the user's, one for each partner."""
    rows = EditedTogether.objects.filter(
        partnership__accepted__isnull=False, **_key(item)
    ).select_related("partnership__asker__person", "partnership__asked__person")
    gone = wall.unreachable_ids(user)
    return [r for r in rows if r.partnership.other_id(user) not in gone]


def on_new_stay(user, stay) -> None:
    """A new stay of the user's with a partner on it, where they switched on that
    such stays are edited together. Never one they keep to themself: that may
    be a surprise."""
    if stay.person.user_id != user.pk or stay.visibility == Visibility.PRIVATE:
        return
    on_it = {uid for p in stay.companions.all() for uid in (p.user_id, p.linked_user_id) if uid}
    for row in partnerships(user):
        if new_on(user, row) and row.other_id(user) in on_it:
            open_up(user, row, [stay])


def owner_of(item):
    """Whose plan an item is in."""
    if isinstance(item, (Trip, Booking)):
        return item.owner
    return item.person.user or item.person.owner


# --- What a partner may change -------------------------------------------------------


def get_shared(user, model, ref):
    """Someone else's stay, event or trip that this user may edit with them."""
    obj = model.objects.filter(**services.by_ref(ref)).first()
    if obj is None or not access.can_work(user, obj):
        raise NotFound(_("No such %(thing)s.") % {"thing": _(model._meta.verbose_name)})
    return obj


def _people(user, stay):
    """Who a partner can put on a stay: whoever is on it, themself, and the
    people of the other stays the two edit together, all of whom they already
    see. On a stay for the people on it, nobody new with an account but
    themself: that would open it to them."""
    there = set(stay.companions.values_list("pk", flat=True))
    shared = access.grants(user).together
    known = Person.objects.filter(
        joint_stays__in=shared, joint_stays__person=stay.person
    ).distinct()
    if stay.visibility == Visibility.PEOPLE:
        known = known.filter(user=None, linked_user=None)
    known = set(known.values_list("pk", flat=True))
    me = set()
    if not stay.companions.filter(linked_user=user).exists():
        me = {user.person.pk}
    return Person.objects.filter(pk__in=there | known | me).exclude(pk=stay.person_id)


def _only(form, names) -> None:
    for name in list(form.fields):
        if name not in names and not name.startswith("place_"):
            del form.fields[name]


STAY_FIELDS = (
    "title", "start_date", "end_date", "date_precision", "category", "status", "companions",
    "notes",
)  # fmt: skip
EVENT_FIELDS = (
    "title", "start_date", "end_date", "date_precision", "category", "link", "notes",
)  # fmt: skip
BOOKING_FIELDS = (
    "kind", "title", "provider", "reference", "origin", "destination", "starts_at", "start_tz",
    "ends_at", "end_tz", "seat", "notes",
)  # fmt: skip


def stay_form(user, stay, data=None) -> StayForm:
    """The stay's own form, without what stays its owner's to decide."""
    form = StayForm(data, instance=stay, user=owner_of(stay))
    _only(form, STAY_FIELDS)
    who = form.fields["companions"]
    who.queryset = _people(user, stay)
    who.label_from_instance = lambda p: user.person.name if p.linked_user_id == user.pk else p.name
    form.initial["companions"] = [p.pk for p in stay.companions.all()]
    offer_once(form)
    return form


def event_form(user, stay, data=None, event=None) -> EventForm:
    event = event or Event(stay=stay, person=stay.person)
    initial = {}
    if event.pk is None:
        initial = {"start_date": stay.start_date, "end_date": stay.start_date,
                   "category": stay.category}  # fmt: skip
    form = EventForm(data, instance=event, user=owner_of(stay), initial=initial)
    # Their own surprise, on a stay that isn't theirs: see `save`.
    _only(form, EVENT_FIELDS if event.pk else (*EVENT_FIELDS, "only_me"))
    if "only_me" in form.fields:
        form.fields["only_me"].help_text = _(
            "A surprise? Then it goes in your own plan, where nobody else sees it, and not on "
            "this stay."
        )
    return form


def takes_bookings(stay) -> bool:
    """Whether the stay's owner has bookings at all, to see what is added."""
    owner = owner_of(stay)
    return stay.person.user_id == owner.pk and billing.has_feature(owner, "money")


def booking_form(user, stay, data=None) -> BookingForm:
    from . import visa  # it imports the forms

    if not takes_bookings(stay):
        raise _no(_("Bookings are not part of this person's plan."))
    owner = owner_of(stay)
    zone = getattr(visa.zone_of_place(stay.place), "key", None) or "UTC"
    # The clock is given, so the form doesn't look for one in the owner's other stays.
    initial = {"start_tz": zone, "currency": "EUR"}
    form = BookingForm(data, instance=Booking(owner=owner, stay=stay), user=owner, initial=initial)
    _only(form, BOOKING_FIELDS)
    return form


def trip_form(user, trip, data=None) -> TripForm:
    form = TripForm(data, instance=trip)
    form.fields["notes"].help_text = ""  # not private to them
    return form


def save(user, form, channel: str = "web", external_ref=None):
    """Save one of the forms above, as this partner."""
    obj = form.instance
    about = obj if isinstance(obj, (Stay, Trip)) else obj.stay
    if not access.can_work(user, about):
        raise NotFound(_("No such stay."))
    if isinstance(obj, Trip):
        return save_trip(user, form, channel)
    if isinstance(obj, Event) and obj.pk is None and form.is_valid() and obj.only_me:
        obj.place = obj.place or about.place
        obj.stay, obj.person, obj.only_me = None, user.person, False
        obj.visibility = Visibility.PRIVATE
    return services.save_form(user, form, channel, external_ref)


def delete(user, obj, channel: str = "web") -> str:
    """A partner takes out an event of a stay edited together; its owner can
    put it back. The stay itself only its owner can delete."""
    if not isinstance(obj, Event) or not access.can_work(user, obj):
        raise NotFound(_("No such item."))
    label, before = str(obj), {**services.snapshot(obj), "code": obj.code}
    with transaction.atomic():
        services._log(user, channel, Change.Action.DELETE, obj, before, None)
        obj.delete()
    return label


def save_trip(user, form, channel: str = "web"):
    """A trip's name and notes, by either of the two. Written down, as it can
    be put back: nobody's words are lost to the other's."""
    if not form.is_valid():
        raise ServiceError(_("Please fix the highlighted fields."), services._errors(form))
    before = trip_words(Trip.objects.get(pk=form.instance.pk))
    with transaction.atomic():
        trip = form.save()
        log_trip(user, trip, before, channel)
    return trip


def trip_words(trip) -> dict:
    return {"title": trip.title, "notes": trip.notes}


def log_trip(user, trip, before: dict, channel: str = "web") -> None:
    after = trip_words(trip)
    trip.change = None
    if before != after:
        trip.change = services._log(user, channel, Change.Action.UPDATE, trip, before, after)


def trip_of(user, ref) -> Trip:
    """A trip of someone else's that this user edits with them."""
    trip = Trip.objects.filter(**services.by_ref(ref)).select_related("owner__person").first()
    if trip is None or not access.can_work(user, trip):
        raise NotFound(_("No such trip."))
    return trip


def trip_stays(user, trip) -> list[Stay]:
    """The stays of a trip that this partner sees on it: those edited together."""
    shared = access.grants(user).together
    return list(
        Stay.objects.filter(trip=trip, pk__in=shared)
        .select_related("place", "person")
        .order_by("start_date", "end_date", "pk")
    )


def trip_picks(user, trip) -> list[Stay]:
    """The owner's stays the partner can put in the trip: edited together,
    and in no trip. One in another trip isn't offered, nor said to be."""
    shared = access.grants(user).together
    return list(
        Stay.objects.filter(pk__in=shared, trip=None, person__user=trip.owner)
        .select_related("place", "person")
        .order_by("start_date", "pk")
    )


@transaction.atomic
def move(user, trip, stay_id, into: bool, channel: str = "web") -> Stay:
    """Put a stay that is edited together in a trip that is, or take it out."""
    if not access.can_work(user, trip):
        raise NotFound(_("No such trip."))
    rows = trip_picks(user, trip) if into else trip_stays(user, trip)
    stay = next((s for s in rows if str(s.pk) == str(stay_id)), None)
    if stay is None:
        raise NotFound(_("No such stay."))
    before = services.snapshot(stay)
    stay.trip = trip if into else None
    stay.save(update_fields=["trip", "updated"])
    stay.change = services._log(
        user, channel, Change.Action.UPDATE, stay, before, services.snapshot(stay)
    )
    return stay


# --- Two at once ------------------------------------------------------------------------

# What the other changed is said only in fields both of them see.
SAID = {"title", "start_date", "end_date", "date_precision", "category", "status", "companions",
        "notes", "place_id", "link"}  # fmt: skip


class Behind(ServiceError):
    """The other one changed the item after this person opened it."""


def mark(obj) -> str:
    """The item as it is now, for a form to carry: its latest change."""
    if not obj.pk:
        return ""
    last = Change.objects.filter(kind=services.kind_of(obj), item_id=obj.pk)
    return str(last.order_by("-pk").values_list("pk", flat=True).first() or 0)


def check(user, obj, seen: str) -> None:
    """Raise Behind when someone else changed the item since `seen`. Call in
    the transaction that saves: the item is locked, so of two at once the
    second finds what the first did."""
    if not str(seen or "").isdecimal():
        return
    type(obj).objects.select_for_update(of=("self",)).filter(pk=obj.pk).first()
    newer = Change.objects.filter(
        kind=services.kind_of(obj), item_id=obj.pk, pk__gt=int(seen)
    ).exclude(user=user)
    said = []
    for change in newer.select_related("user__person").order_by("pk"):
        fields = [f for f in services.diff(change.before, change.after) if f in SAID]
        if fields:
            said.append((notify.display_name(change.user), fields))
    if not said:
        return
    names = ", ".join(dict.fromkeys(name for name, _fields in said))
    what = ", ".join(dict.fromkeys(field_name(f) for _name, fields in said for f in fields))
    text = _(
        "%(name)s changed this while you had it open: %(what)s. Nothing of yours is saved "
        "yet. Save again to keep yours: Recent changes can put theirs back. Or open the page "
        "again to start from theirs."
    ) % {"name": names, "what": what}
    raise Behind(text, {"__all__": [text]})


def field_name(name: str) -> str:
    return {
        "title": _("Title"),
        "start_date": _("Start date"),
        "end_date": _("End date"),
        "date_precision": _("How exact the dates are"),
        "category": _("Category"),
        "status": _("Status"),
        "companions": _("Companions"),
        "notes": _("Notes"),
        "place_id": _("Place"),
        "link": _("Link"),
    }.get(name, name)


# --- Changes ---------------------------------------------------------------------------------


def changes(user):
    """What Recent changes lists: the user's own, what a partner changed in
    their plan, and what they changed in a partner's while they may still
    edit it."""
    shared = access.grants(user).together
    trips = access.together_rows(user).filter(trip__isnull=False).values("trip_id")
    events = access.visible_events(user).filter(stay__in=shared).values("pk")
    bookings = Booking.objects.filter(stay__in=shared).values("pk")
    gone = wall.unreachable_ids(user)
    theirs = Q(user=user, plan_of__isnull=False) & (
        Q(kind="stay", item_id__in=shared)
        | Q(kind="event", item_id__in=events)
        | Q(kind="event", action=Change.Action.DELETE, before__stay__in=list(shared))
        | Q(kind="booking", item_id__in=bookings)
        | Q(kind="trip", item_id__in=trips)
    )
    return Change.objects.filter(
        Q(user=user, plan_of=None) | Q(plan_of=user) | (theirs & ~Q(plan_of__in=gone))
    )


def made_by(user, change) -> dict:
    """Who made it, where that isn't plain: a partner in the user's plan, or
    the user in a partner's."""
    if change.plan_of_id is None:
        return {}
    if change.user_id == user.pk:
        return {"by": _("You, in the plan of %(name)s")
                % {"name": notify.display_name(change.plan_of)}}  # fmt: skip
    return {"by": notify.display_name(change.user)}


def undo_trip(user, change, channel) -> dict:
    """Put a trip's name and notes back (services.undo has checked who may)."""
    trip = Trip.objects.filter(pk=change.item_id).first()
    if trip is None:
        raise _no(_("That item no longer exists."))
    save_trip(user, TripForm(change.before, instance=trip), channel)
    return {"undone": change.action, "kind": "trip", "id": trip.pk}


# --- Suggesting to delete ----------------------------------------------------------------------


def _row_to(user, item) -> EditedTogether:
    row = access.together_rows(user).filter(**_key(item)).first()
    if row is None or not access.can_work(user, item):
        raise NotFound(_("No such stay."))
    return row


@transaction.atomic
def suggest_delete(user, item, on: bool = True) -> None:
    """Tell the owner that this could go. Nothing is deleted."""
    row = _row_to(user, item)
    first = on and row.delete_suggested is None
    row.delete_suggested = timezone.now() if on else None
    row.save(update_fields=["delete_suggested"])
    if not first:
        return
    owner, name = owner_of(item), notify.display_name(user)
    label = item.title if isinstance(item, Trip) else item.label
    page = reverse(
        "travel:trip_detail" if isinstance(item, Trip) else "travel:stay_detail", args=[item.code]
    )

    def tell():
        with speaking(owner):
            text = _("%(name)s suggests deleting “%(what)s”") % {"name": name, "what": label}
            vee.write(
                owner, "people", text, links=[vee.link(label, page, icon="people")],
                once=f"partner delete {row.pk} {timezone.localdate()}",
            )  # fmt: skip

    transaction.on_commit(tell)


def keep(user, item) -> None:
    """The owner keeps it: the suggestion goes."""
    if not access.can_edit(user, item):
        raise NotFound(_("No such stay."))
    EditedTogether.objects.filter(**_key(item)).update(delete_suggested=None)


# --- "Just for me" --------------------------------------------------------------------------------


def note(user, item) -> str:
    row = OwnNote.objects.filter(user=user, **_key(item)).first()
    return row.text if row else ""


def set_note(user, item, text: str) -> str:
    """What only this person reads on a stay or trip they can open."""
    if isinstance(item, Trip):
        sees = access.can_edit(user, item) or access.can_work(user, item)
    else:
        sees = access.level_for(user, item) >= access.Level.LOCATION
    if not sees:
        raise NotFound(_("No such stay."))
    text = str(text or "").strip()
    if len(text) > MAX_NOTE:
        raise _no(_("A note can be %(max)s characters long.") % {"max": MAX_NOTE})
    if text:
        OwnNote.objects.update_or_create(user=user, **_key(item), defaults={"text": text})
    else:
        OwnNote.objects.filter(user=user, **_key(item)).delete()
    return text


# --- One journey entered twice -----------------------------------------------------


def _same_journey(a, b) -> bool:
    near = timedelta(days=CLOSE_DAYS)
    return (
        abs(a.start_date - b.start_date) <= near
        and abs(a.end_date - b.end_date) <= near
        and a.start_date <= b.end_date
        and b.start_date <= a.end_date
        and plan_checks.same_place(a.place, b.place)
    )


def doubles(user) -> list[tuple]:
    """(partnership, my stay, theirs) for journeys both entered, as far as the
    user may see the other's. A part of a group trip's stop is left alone."""
    rows = partnerships(user)
    if not rows:
        return []
    today = timezone.localdate()
    mine = list(
        Stay.objects.filter(person__user=user, end_date__gte=today, trip_stop=None)
        .select_related("place", "person")
        .order_by("start_date", "pk")
    )
    g = access.grants(user)
    out = []
    for row in rows:
        other = row.other(user)
        theirs = access.with_levels(
            user,
            access.visible_stays(user, g).filter(
                person__user=other, end_date__gte=today, trip_stop=None
            ),
            g,
        )
        theirs = [s for s in theirs if s.level >= access.Level.DETAILS]
        out += [(row, a, b) for a in mine for b in theirs if _same_journey(a, b)]
    return out


def merges(user) -> list[OneStay]:
    rows = OneStay.objects.filter(partnership__in=partnerships(user))
    return list(
        rows.select_related(
            "partnership", "keep__place", "keep__person", "drop__place", "drop__person", "by"
        )
    )


@transaction.atomic
def suggest_one(user, row, keep_id, drop_id) -> OneStay:
    """Suggest keeping one stay of two. The other person sees which, where and
    when, and nothing happens until they agree."""
    pairs = {frozenset((a.pk, b.pk)): (a, b) for r, a, b in doubles(user) if r.pk == row.pk}
    pair = pairs.get(frozenset((keep_id, drop_id)))
    if pair is None or keep_id == drop_id:
        raise NotFound(_("No such stay."))
    keep_, drop = pair if pair[0].pk == keep_id else pair[::-1]
    OneStay.objects.filter(keep=drop, drop=keep_).delete()  # they changed their mind on which
    merge, new = OneStay.objects.get_or_create(
        partnership=row, keep=keep_, drop=drop, defaults={"by": user}
    )
    if new:
        other, name = row.other(user), notify.display_name(user)

        def tell():
            with speaking(other):
                text = _("%(name)s suggests keeping one shared stay for %(what)s") % {
                    "name": name,
                    "what": keep_.place.city or keep_.place.name,
                }
                vee.write(
                    other, "people", text,
                    links=[vee.link(_("Travel partners"), reverse("travel:partners"),
                                    icon="people")],
                    once=f"one stay {merge.pk}",
                )  # fmt: skip

        transaction.on_commit(tell)
    return merge


def _merge(user, pk) -> OneStay:
    merge = next((m for m in merges(user) if str(m.pk) == str(pk)), None)
    if merge is None:
        raise NotFound(_("No such stay."))
    return merge


def decline_one(user, pk) -> None:
    _merge(user, pk).delete()


@transaction.atomic
def agree_one(user, pk, channel: str = "web") -> Stay:
    """The other person agrees: the kept stay is edited together and has both on
    it, and the second copy goes. Its events are copied over first, those its
    owner keeps to themself as their own, and its notes become their own note.
    Recent changes can put the copy back."""
    merge = _merge(user, pk)
    if merge.by_id == user.pk:
        raise _no(_("The other person has to agree first."))
    stays = Stay.objects.select_for_update(of=("self",)).select_related("place", "person__user")
    kept, gone = stays.get(pk=merge.keep_id), stays.get(pk=merge.drop_id)
    owner, leaver = kept.person.user, gone.person.user
    there = {(e.title.casefold(), e.start_date) for e in kept.events.filter(only_me=False)}
    for event in gone.events.select_related("place"):
        if not event.only_me and (event.title.casefold(), event.start_date) in there:
            continue
        fields = ("title", "start_date", "end_date", "date_precision", "category", "link", "notes")
        copy = Event(**{f: getattr(event, f) for f in fields})
        copy.place = event.place or (gone.place if event.only_me else None)
        copy.person = gone.person if event.only_me else kept.person
        copy.stay = None if event.only_me else kept
        copy.save()
        services._log(leaver, channel, Change.Action.CREATE, copy, None, services.snapshot(copy))
    words = [w for w in (note(leaver, kept), note(leaver, gone), gone.notes.strip()) if w]
    open_up(owner, merge.partnership, [kept])
    if words:
        set_note(leaver, kept, "\n\n".join(words)[:MAX_NOTE])
    if not kept.companions.filter(Q(user=leaver) | Q(linked_user=leaver)).exists():
        before = services.snapshot(kept)
        kept.companions.add(gone.person)
        services._log(leaver, channel, Change.Action.UPDATE, kept, before, services.snapshot(kept))
    # The last legal day they entered is for the journey, not for the copy of it.
    StayPermit.objects.filter(owner=leaver, stay=gone).exclude(
        person__in=StayPermit.objects.filter(owner=leaver, stay=kept).values("person")
    ).update(stay=kept)
    services.delete(leaver, gone, channel)
    return kept


# --- The download -------------------------------------------------------------------


def export_for(user) -> dict:
    """For "Download everything": who, what each opened, one's own notes, and
    what one changed in someone else's plan, without the rest of that item."""
    rows = list(_all(user))
    return {
        "partners": [
            {
                "user": row.other(user).username,
                "asked": row.created,
                "accepted": row.accepted,
                "new_stays_together": new_on(user, row),
                "opened_by_you": [str(t.stay or t.trip) for t in opened_by(user, row)],
                "opened_to_you": [str(t.stay or t.trip) for t in opened_to(user, row)]
                if row.accepted
                else [],
            }
            for row in rows
        ],
        "suggested_one_stay": [
            {"keep": str(m.keep), "drop": str(m.drop), "by_you": m.by_id == user.pk}
            for m in merges(user)
        ],
        "just_for_me_notes": [
            {"on": str(n.stay or n.trip), "text": n.text, "updated": n.updated}
            for n in OwnNote.objects.filter(user=user).select_related("stay__place", "trip")
        ],
        "changes_in_their_plans": [
            {"when": c.created, "action": c.action, "kind": c.kind, "label": c.label,
             "changes": services.diff(c.before, c.after) if c.before and c.after else {}}
            for c in Change.objects.filter(user=user, plan_of__isnull=False)
        ],
    }  # fmt: skip

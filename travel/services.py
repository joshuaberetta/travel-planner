"""The service layer: every create, update, delete and query on stays and
events goes through here, whoever asks (the web views today; the MCP
connector and a JSON API next). Rules live in one place:

- access: `travel.access` decides what a user may see or change;
- validation: the same forms the web UI uses (StayForm, EventForm);
- trimming: `travel.present` decides which fields a viewer gets.

Writes take a `channel` ("web", "mcp:<client>", "import") so the audit log
(C4) can record where a change came from.
"""

import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from . import access, codes, countries, geocoding, overlaps, plan_checks, present
from .forms import (
    BookingForm,
    EventForm,
    ExpenseForm,
    LocalDateTimeField,
    StayForm,
    clean_legs,
)
from .geo import haversine_km
from .known import ORDER, known_people
from .models import (
    Booking,
    Change,
    EditedTogether,
    Event,
    Expense,
    KnownPlace,
    PackingList,
    Person,
    Stay,
    Trip,
    Visibility,
)
from .plain import plain

log = logging.getLogger(__name__)


class ServiceError(Exception):
    """A request that can't be done as asked. `errors` maps field names (or
    "__all__") to messages, ready to show to a person or a model."""

    def __init__(self, message: str, errors: dict | None = None):
        super().__init__(message)
        self.errors = errors or {}


class NotFound(ServiceError):
    """No such item, or not one this user may see or change (deliberately
    the same answer, so ids can't be probed)."""


# --- Lookups -------------------------------------------------------------------


def by_ref(ref) -> dict:
    """Lookup for an id: the short code from a link, or the number."""
    if codes.is_code(ref):
        return {"code": ref}
    try:
        return {"pk": int(ref)}
    except (TypeError, ValueError):
        return {"pk": None}


def get_stay(user, pk) -> Stay:
    """A stay the user may see at Location level or above, with `.level`.
    `pk` may also be the stay's code."""
    stay = access.visible_stays(user).filter(**by_ref(pk)).first()
    if stay is None:
        raise NotFound(_("No such stay."))
    stay.level = access.level_for(user, stay)
    if stay.level < access.Level.LOCATION:
        raise NotFound(_("No such stay."))
    return stay


def get_editable(user, model, pk):
    """A stay, event or booking the user may change."""
    if model in OWNED:
        obj = model.objects.filter(owner_id=user.pk, **by_ref(pk)).first()
        if obj is None:
            raise NotFound(_("No such %(thing)s.") % {"thing": _(model._meta.verbose_name)})
        return obj
    obj = model.objects.filter(**by_ref(pk)).select_related("person").first()
    if obj is None or not access.can_edit(user, obj):
        raise NotFound(_("No such %(thing)s.") % {"thing": _(model._meta.verbose_name)})
    return obj


# --- Writes --------------------------------------------------------------------


def stay_form(user, data=None, instance=None, initial=None) -> StayForm:
    return StayForm(data, instance=instance, user=user, initial=initial)


def event_form(user, data=None, instance=None, initial=None) -> EventForm:
    return EventForm(data, instance=instance, user=user, initial=initial)


def booking_form(user, data=None, instance=None, initial=None) -> BookingForm:
    return BookingForm(data, instance=instance, user=user, initial=initial)


def expense_form(user, data=None, instance=None, initial=None) -> ExpenseForm:
    return ExpenseForm(data, instance=instance, user=user, initial=initial)


def _may_use_trip(user, trip_id) -> bool:
    """Their own trip, or a group trip they take part in."""
    trip = Trip.objects.filter(pk=trip_id, pot=False).first()
    if trip is None:
        return False
    if trip.owner_id == user.pk:
        return True
    from . import group  # group imports this module

    return trip.shared and group.can_post(user, trip)


def save_form(user, form, channel: str = "web", external_ref: str | None = None):
    """Save a valid StayForm, EventForm or BookingForm. The one place writes happen, so
    the audit log (and the overlap refresh, by signal) hook in here. The
    saved object gets `.change`: the logged Change, or None if nothing
    changed."""
    if not form.is_valid():
        raise ServiceError(_("Please fix the highlighted fields."), _errors(form))
    instance = form.instance
    before = snapshot(type(instance).objects.get(pk=instance.pk)) if instance.pk else None
    if external_ref is not None:
        instance.external_ref = external_ref.strip()
    if isinstance(instance, OWNED) and not instance.owner_id:
        instance.owner = user
    with transaction.atomic():
        obj = form.save()
        if isinstance(obj, Booking):
            from . import group  # group imports this module

            group.clean_booking_sharing(obj)  # whichever way it was saved: web or connector
            obj.refresh_from_db()
        after = snapshot(obj)
        obj.change = None
        if before != after:
            action = Change.Action.UPDATE if before else Change.Action.CREATE
            obj.change = _log(user, channel, action, obj, before, after)
        if isinstance(obj, Stay):
            _partners(user, obj, before)
    return obj


def _partners(user, stay, before) -> None:
    """What saving a stay means for the travel partners it is edited with."""
    from . import partners  # it imports this module

    if before is None:
        partners.on_new_stay(user, stay)
    elif stay.visibility == Visibility.PRIVATE != before["visibility"]:
        # Kept to themself from now on: hidden from a partner like from anyone.
        EditedTogether.objects.filter(stay=stay).delete()


def save_stay(
    user,
    data: dict,
    instance: Stay | None = None,
    channel: str = "web",
    external_ref: str | None = None,
) -> Stay:
    """Create or update a stay from plain data (the form's field names)."""
    if instance is not None and not access.can_edit(user, instance):
        raise NotFound(_("No such stay."))
    form = stay_form(user, with_current(data, instance), instance)
    obj = save_form(user, form, channel, external_ref)
    if instance is not None and data.get("visibility") == Visibility.PRIVATE:
        # Said outright, it holds for a partner too, also where it already was.
        EditedTogether.objects.filter(stay=obj).delete()
    return obj


def save_event(
    user,
    data: dict,
    instance: Event | None = None,
    channel: str = "web",
    external_ref: str | None = None,
) -> Event:
    if instance is not None and not access.can_edit(user, instance):
        raise NotFound(_("No such event."))
    form = event_form(user, with_current(data, instance), instance)
    return save_form(user, form, channel, external_ref)


def save_booking(user, data: dict, instance: Booking | None = None, channel: str = "web"):
    """Create or update a booking from plain data (the form's field names)."""
    if instance is not None and not access.can_edit(user, instance):
        raise NotFound(_("No such booking."))
    form = booking_form(user, with_current(data, instance), instance)
    return save_form(user, form, channel)


def save_expense(user, data: dict, instance: Expense | None = None, channel: str = "web"):
    if instance is not None and not access.can_edit(user, instance):
        raise NotFound(_("No such expense."))
    form = expense_form(user, with_current(data, instance), instance)
    return save_form(user, form, channel)


def delete(user, obj, channel: str = "web") -> str:
    """Delete a stay (and its events), an event or a booking. Returns its
    label. A stay's bookings stay, unlinked."""
    if not access.can_edit(user, obj):
        raise NotFound(_("No such item."))
    label = str(obj)
    before = snapshot(obj)
    if getattr(obj, "code", ""):
        before["code"] = obj.code  # so an undo gives it its old address back
    if isinstance(obj, Stay):
        before["events"] = [snapshot(e) for e in obj.events.all()]
        # Bookings and expenses outlive the stay, unlinked; an undo links them back.
        before["linked"] = {
            "bookings": list(obj.bookings.filter(owner=user).values_list("pk", flat=True)),
            "expenses": list(obj.expenses.filter(owner=user).values_list("pk", flat=True)),
            "packing": list(
                PackingList.objects.filter(owner=user, stay=obj).values_list("pk", flat=True)
            ),
        }
    with transaction.atomic():
        _log(user, channel, Change.Action.DELETE, obj, before, None)
        obj.delete()
    return label


def with_model_defaults(model, data: dict) -> dict:
    """Model defaults for choice fields left out, for a new item (an update
    keeps the item's own values instead)."""
    data = dict(data)
    for name in ("date_precision", "category", "status", "visibility"):
        if name not in data and hasattr(model, name):
            data[name] = model._meta.get_field(name).default
    return data


# --- Audit log, undo, references and previews -------------------------------

# What the connector reads and edits today. Bookings are logged and undone
# on the web too, but stay out of the connector until D5 (`budget` scope).
KINDS = {"stay": Stay, "event": Event}
LOGGED = {**KINDS, "booking": Booking, "expense": Expense}
FORMS = {Stay: StayForm, Event: EventForm, Booking: BookingForm, Expense: ExpenseForm}
OWNED = (Booking, Expense)  # private to their owner, no Person


def kind_of(obj) -> str:
    kinds = {Stay: "stay", Event: "event", Booking: "booking", Expense: "expense", Trip: "trip"}
    return kinds[type(obj)]


def plan_of(obj):
    """Whose plan an item is in."""
    if isinstance(obj, (*OWNED, Trip)):
        return obj.owner
    return obj.person.user or obj.person.owner


def snapshot(obj) -> dict:
    """The item as plain form data: enough to show what changed and to put
    it back."""
    data = {}
    for name in FORMS[type(obj)]._meta.fields:
        field = obj._meta.get_field(name)
        if field.many_to_many:
            data[name] = sorted(getattr(obj, name).values_list("pk", flat=True)) if obj.pk else []
        elif field.is_relation:
            data[name] = getattr(obj, field.attname)
        else:
            value = getattr(obj, name)
            if isinstance(value, datetime):
                value = value.astimezone(UTC).isoformat()  # one form, whatever zone it came in
            elif isinstance(value, date):
                value = value.isoformat()
            elif isinstance(value, Decimal):
                value = str(value.quantize(Decimal(1).scaleb(-field.decimal_places)))
            data[name] = value
    if hasattr(obj, "place_id"):
        data["place_id"] = obj.place_id
    if hasattr(obj, "external_ref"):
        data["external_ref"] = obj.external_ref
    return data


def _log(user, channel, action, obj, before, after) -> Change:
    log.info("%s %s id=%s user=%s channel=%s", action, kind_of(obj), obj.pk, user.pk, channel)
    owner = plan_of(obj)
    return Change.objects.create(
        user=user,
        plan_of=None if owner == user else owner,  # a travel partner's change
        channel=channel[:80],
        action=action,
        kind=kind_of(obj),
        item_id=obj.pk,
        label=str(obj)[:300],
        before=before,
        after=after,
        external_ref=getattr(obj, "external_ref", ""),
    )


def diff(before: dict | None, after: dict | None) -> dict:
    """{field: [before, after]} for fields that differ."""
    before, after = before or {}, after or {}
    keys = [k for k in {**before, **after} if k not in ("events", "linked")]

    def same(a, b):  # a browser sends \r\n where the connector sends \n
        texts = isinstance(a, str) and isinstance(b, str)
        return a.splitlines() == b.splitlines() if texts else a == b

    return {k: [before.get(k), after.get(k)] for k in keys if not same(before.get(k), after.get(k))}


def find_by_ref(user, model, ref: str):
    """The user's own stay or event with this external reference, if any."""
    ref = (ref or "").strip()
    if not ref:
        return None
    return (
        model.objects.filter(person__in=access.editable_people(user), external_ref=ref)
        .order_by("pk")
        .first()
    )


class _Rollback(Exception):
    pass


def preview(fn):
    """Run `fn` (which writes and returns a result) and roll everything back:
    a dry run that goes through exactly the same checks as the real thing."""
    box = {}
    try:
        with transaction.atomic():
            box["result"] = fn()
            raise _Rollback
    except _Rollback:
        pass
    return box["result"]


def recent_changes(user, limit: int = 20, kinds=None):
    from . import partners  # it imports this module

    changes = partners.changes(user).select_related("user__person", "plan_of__person")
    if kinds is not None:
        changes = changes.filter(kind__in=kinds)
    return changes[:limit]


def undo(user, change: Change, channel: str = "web") -> dict:
    """Put an item back the way it was before `change`. Only the latest
    change to an item can be undone, and only once. The owner of a plan can
    undo what a travel partner changed in it; a partner only their own changes,
    while they may still edit the item."""
    from . import partners  # it imports this module

    owner = change.plan_of or change.user
    if user.pk != owner.pk and not (
        change.user_id == user.pk and partners.changes(user).filter(pk=change.pk).exists()
    ):
        raise NotFound(_("No such change."))
    if change.undone_at:
        raise ServiceError(
            _("Already undone."), {"__all__": [_("That change was already undone.")]}
        )
    later = Change.objects.filter(
        Q(user=owner, plan_of=None) | Q(plan_of=owner),
        kind=change.kind,
        item_id=change.item_id,
        pk__gt=change.pk,
        undone_at=None,
        reverts=None,
    )
    if later.exists():
        raise ServiceError(
            _("Not the latest change."),
            {"__all__": [_("The item changed again since; undo the later change first.")]},
        )
    from . import decide_share, packing  # they import this module

    elsewhere = {
        decide_share.LOGGED_AS: decide_share.undo,
        **dict.fromkeys(packing.LOGGED, packing.undo),
        "trip": partners.undo_trip,
    }
    said = elsewhere.get(change.kind)
    model = None if said else LOGGED[change.kind]
    current = model.objects.filter(pk=change.item_id).first() if model else None
    last_pk = Change.objects.order_by("-pk").values_list("pk", flat=True).first() or 0
    with transaction.atomic():
        if said:
            result = said(user, change, channel)
        elif change.action == Change.Action.CREATE:
            if current is None:
                raise ServiceError(
                    _("Already gone."), {"__all__": [_("That item no longer exists.")]}
                )
            delete(owner, current, channel)
            result = {"undone": "create", "deleted": change.label}
        else:
            skip = ("events", "external_ref", "linked", "code")
            data = {k: v for k, v in change.before.items() if k not in skip}
            if user.pk != owner.pk and change.after is not None:
                # Only what they changed: the rest may be the owner's since.
                data = {k: data[k] for k in diff(change.before, change.after) if k in data}
            if data.get("trip") and not _may_use_trip(owner, data["trip"]):
                data["trip"] = None  # the trip is gone, or no longer theirs to add to
            for name, linked in (("stay", Stay), ("booking", Booking)):
                if model in OWNED and data.get(name) and not linked.objects.filter(pk=data[name]):
                    data[name] = None  # likewise a stay or booking deleted since
            ref = change.before.get("external_ref", "")
            if change.action == Change.Action.UPDATE:
                if current is None:
                    raise ServiceError(
                        _("Already gone."), {"__all__": [_("That item no longer exists.")]}
                    )
                obj = _saver(model)(owner, data, current, channel, ref)
            else:  # delete: make it again, with its events
                obj = _saver(model)(owner, data, None, channel, ref)
                code = change.before.get("code")
                if code and not model.objects.filter(code=code).exists():
                    # Its old address, so links to it work again.
                    model.objects.filter(pk=obj.pk).update(code=code)
                    obj.code = code
                for event in change.before.get("events", []):
                    event = {**event, "stay": obj.pk}
                    save_event(owner, event, None, channel, event.pop("external_ref", ""))
                linked = change.before.get("linked") or {}
                Booking.objects.filter(
                    owner=owner, pk__in=linked.get("bookings", []), stay=None
                ).update(stay=obj)
                Expense.objects.filter(
                    owner=owner, pk__in=linked.get("expenses", []), stay=None
                ).update(stay=obj)
                PackingList.objects.filter(
                    owner=owner, pk__in=linked.get("packing", []), stay=None, trip=None
                ).update(stay=obj)
            result = {"undone": change.action, "kind": change.kind, "id": obj.pk}
        change.undone_at = timezone.now()
        change.save(update_fields=["undone_at"])
        made = Change.objects.filter(user__in={user, owner}, pk__gt=last_pk)
        made.exclude(pk=change.pk).update(
            reverts=change, user=user, plan_of=None if owner.pk == user.pk else owner
        )
    return result


def save_item(kind: str, user, data: dict, instance=None, channel="web", ref=None):
    """Save any logged kind from plain data."""
    return _saver(LOGGED[kind])(user, data, instance, channel, ref)


def booking_instant(data: dict, name: str = "starts_at"):
    """The instant one of a booking's times stands for (or None if it can't
    tell). A time without an offset is on the clock of its own time zone."""
    try:
        value = LocalDateTimeField().clean(data.get(name))
    except ValidationError:
        return None
    if value is not None and value.tzinfo is None:
        zone = data.get("end_tz") if name == "ends_at" else None
        try:
            value = value.replace(tzinfo=ZoneInfo(str(zone or data.get("start_tz") or "")))
        except (ValueError, ZoneInfoNotFoundError):
            return None
    return value


def booking_start(data: dict):
    return booking_instant(data, "starts_at")


def reference_key(reference: str) -> str:
    """A booking reference as it is compared: "#testab", "TEST AB" and "TESTAB" are one."""
    return "".join(c for c in (reference or "").upper() if c.isalnum())


_CODE = re.compile(r"\b[A-Z]{3}\b")
_FLIGHT = re.compile(r"\b([A-Z][A-Z0-9]|[A-Z0-9][A-Z])\s?(\d{1,4})\b")


def _stop(text: str) -> tuple[str, str]:
    """(airport or station code, name) of one end of a route: "Lisbon (LIS)"
    is ("LIS", "lisbon"), "LIS" is ("LIS", "") and "Lisbon" is ("", "lisbon")."""
    text = (text or "").strip()
    inside = re.search(r"\(([A-Za-z]{3})\)", text)
    if inside:
        return inside.group(1).upper(), geocoding.plain(
            text[: inside.start()] + text[inside.end() :]
        )
    if _CODE.fullmatch(text):
        return text, ""
    return "", geocoding.plain(text)


def same_stop(a: str, b: str) -> bool | None:
    """Whether two wordings name the same end of a route; None when it can't
    be told (a code against a name, two different names, or one of them empty)."""
    (code_a, name_a), (code_b, name_b) = _stop(a), _stop(b)
    if code_a and code_b:
        return code_a == code_b
    if name_a and name_b and name_a == name_b:
        return True
    # Two different wordings are not two places: "Lissabon Airport" is Lisbon.
    return None


def flight_numbers(*texts: str) -> set[str]:
    """Flight numbers written in a title or a note: "TP 259" and "TP259" are one."""
    found = set()
    for text in texts:
        for carrier, number in _FLIGHT.findall((text or "").upper()):
            if not (carrier + number).isdigit():
                found.add(f"{carrier}{int(number)}")
    return found


def match_booking(user, data: dict) -> tuple[Booking | None, str, list[Booking]]:
    """(booking, reason, unclear) for the saved booking this data is about.
    The reference is compared without case, spaces or "#". Same reference and
    start: that one. Same reference and route with another time: that one too
    (the time changed); the route is compared by airport codes where both have
    them, so "Lisbon (LIS)" and "LIS" are one, and a return leg or a
    connection on the same reference stays its own booking. `unclear` lists
    the bookings it could be when it can't tell."""
    key = reference_key(data.get("reference"))
    if not key:
        return None, "", []
    kind = data.get("kind") or ""
    mine = [
        b
        for b in Booking.objects.filter(owner_id=user.pk).exclude(reference="")
        if reference_key(b.reference) == key
    ]
    start = booking_start(data)
    if start is not None:
        exact = [b for b in mine if b.starts_at == start]
        if exact:
            return exact[0], "reference", []
    rows = [b for b in mine if not kind or b.kind == kind]
    origin, destination = data.get("origin") or "", data.get("destination") or ""
    numbers = flight_numbers(data.get("title") or "")
    same, maybe = [], []
    for b in rows:
        ends = (same_stop(b.origin, origin), same_stop(b.destination, destination))
        theirs = flight_numbers(b.title)
        crossed = (same_stop(b.origin, destination), same_stop(b.destination, origin))
        if False in ends or True in crossed:
            continue  # another leg on the same reference: the way back, or onwards
        if ends == (True, True):
            same.append(b)
        elif numbers and theirs:
            if numbers & theirs:
                same.append(b)
        elif not (origin or destination) and not (b.origin or b.destination):
            same.append(b)
        else:
            maybe.append(b)
    if len(same) == 1:
        return same[0], "reference_route", []
    return None, "", same or maybe


def similar_bookings(user, data: dict) -> list[Booking]:
    """Saved bookings that look like this one under another reference: the
    same kind at the same instant, with a flight number in common or the same
    route. One trip is often booked by two people, or re-issued."""
    start = booking_start(data)
    if start is None:
        return []
    key = reference_key(data.get("reference"))
    numbers = flight_numbers(data.get("title") or "", data.get("notes") or "")
    origin, destination = data.get("origin") or "", data.get("destination") or ""
    out = []
    for b in Booking.objects.filter(owner_id=user.pk, starts_at=start):
        if key and reference_key(b.reference) == key:
            continue  # match_booking's to decide
        if data.get("kind") and b.kind != data["kind"]:
            continue
        route = (same_stop(b.origin, origin), same_stop(b.destination, destination))
        if numbers & flight_numbers(b.title, b.notes) or route == (True, True):
            out.append(b)
    return out


BOOKING_TIMES = ("starts_at", "ends_at", "cancel_by")


def comparable(model, data: dict) -> dict:
    """Plain data in the form a snapshot has it, so that the same time, amount
    or list written another way is not a difference."""
    out = dict(data)
    if model is Booking:
        for name in BOOKING_TIMES:
            if out.get(name):
                instant = booking_instant(out, name)
                if instant is not None:
                    out[name] = instant.astimezone(UTC).isoformat()
        for name in ("cost", "refund"):
            if out.get(name) not in (None, ""):
                try:
                    out[name] = str(Decimal(str(out[name])).quantize(Decimal("0.01")))
                except ArithmeticError:
                    pass
        if isinstance(out.get("currency"), str):
            out["currency"] = out["currency"].strip().upper()
        if "legs" in out:
            try:
                out["legs"] = clean_legs(out["legs"])
            except ValidationError:
                pass
    for name, value in out.items():
        if isinstance(value, list) and all(isinstance(v, int) for v in value):
            out[name] = sorted(value)
    return out


def would_change(item, data: dict) -> dict:
    """What saving this data over a saved item would change."""
    before = snapshot(item)
    after = comparable(type(item), data)
    if isinstance(item, Booking) and not after.get("end_tz") and "end_tz" in after:
        after["end_tz"] = before.get("end_tz", "")
    return diff(
        {k: v for k, v in before.items() if k in after},
        {k: v for k, v in after.items() if k in before},
    )


def _saver(model):
    if model in OWNED:
        save = save_booking if model is Booking else save_expense
        return lambda user, data, instance, channel, ref: save(user, data, instance, channel)
    return save_stay if model is Stay else save_event


def with_current(data: dict, instance) -> dict:
    """For updates from plain data: keep current values for fields the
    caller left out, so "move the end date" doesn't blank the rest."""
    data = dict(data)
    if instance is not None:
        for name in FORMS[type(instance)]._meta.fields:
            if name in data:
                continue
            value = getattr(instance, name, None)
            if instance._meta.get_field(name).many_to_many:
                data[name] = [p.pk for p in getattr(instance, name).all()]
            elif hasattr(value, "pk"):
                data[name] = value.pk
            elif value is not None:
                data[name] = value
        place = getattr(instance, "place", None)
        if place is not None and "place_id" not in data and "place_name" not in data:
            data["place_id"] = place.pk
    return data


def _errors(form) -> dict:
    return {field: [str(e) for e in errs] for field, errs in form.errors.items()}


# --- Queries -------------------------------------------------------------------


def stays_between(user, start: date | None = None, end: date | None = None, people=None):
    """Stays the user may see (any level), overlapping the window."""
    qs = access.visible_stays(user)
    if start:
        qs = qs.filter(end_date__gte=start)
    if end:
        qs = qs.filter(start_date__lte=end)
    if people:
        qs = qs.filter(person__in=people)
    return qs.order_by("start_date", "end_date")


def feed(user, stays, events, joint: bool = False) -> dict:
    """The map and timeline data for already filtered stays and events,
    trimmed to what the user may see. A stay's companions (seen from Details
    level) are named on it; with `joint`, each of them the user may see also
    gets a row of their own for it, so a shared stay shows on both lines."""
    stays = access.with_levels(
        user, stays.order_by("person_id", "start_date").prefetch_related("companions")
    )
    events = access.with_levels(user, events)
    highlighted = overlaps.highlighted_stay_ids(user)
    visible = {p.pk: p for p in access.visible_people(user)} if joint else {}
    stay_rows, people = [], {s.person for s in stays} | {e.person for e in events if e.level}
    for s in stays:
        row = present.stay_dict(s, s.level, highlighted)
        if not row:
            continue
        stay_rows.append(row)
        if s.level < access.Level.DETAILS:
            continue
        companions = access.along(user, s)
        row["companions"] = [{"id": c.pk, "name": c.name} for c in companions]
        for n, c in enumerate(companions):
            # Entered for them as well already: one row is enough.
            twice = any(
                o.person_id == c.pk
                and o.start_date <= s.end_date
                and o.end_date >= s.start_date
                and plan_checks.same_place(o.place, s.place)
                for o in stays
            )
            if c.pk in visible and not twice:
                # Its own id, so the pages can tell the rows apart; `joint_of` is the stay.
                stay_rows.append(
                    {
                        **row,
                        "id": -(s.pk * 64 + n),
                        "person": c.pk,
                        "joint_of": s.pk,
                        "editable": False,
                        "overlap": False,
                    }
                )
                people.add(visible[c.pk])
    event_rows = [d for d in (present.event_dict(e, e.level) for e in events) if d]
    return {
        "me": getattr(user, "person", None) and user.person.pk,
        "people": [
            {"id": p.pk, "name": p.name, "colour": p.colour}
            for p in sorted(people, key=lambda p: (p.user_id != user.id, p.name))
        ],
        "stays": stay_rows,
        "events": event_rows,
    }


def overview(user, start: date | None = None, end: date | None = None, people=None) -> dict:
    """Who is where in a window: the default first call for an assistant."""
    stays = stays_between(user, start, end, people)
    events = access.visible_events(user)
    if start:
        events = events.filter(end_date__gte=start)
    if end:
        events = events.filter(start_date__lte=end)
    if people:
        events = events.filter(person__in=people)
    return feed(user, stays, events)


def search(user, query: str, start: date | None = None, end: date | None = None) -> list[dict]:
    """Free-text search over what the user may see. Titles and notes only
    match where the viewer may see them (Details level, or their own)."""
    query = query.strip()
    if not query:
        return []
    stays = access.with_levels(user, stays_between(user, start, end))
    highlighted = overlaps.highlighted_stay_ids(user)
    # Without accents or case, so "Montréal" finds "Montreal"; a country by its
    # name or its code, and a code only as a code ("PT" is not in "September").
    q = geocoding.plain(query)
    country = countries.find(query)
    results = []
    for s in stays:
        if s.level < access.Level.LOCATION:
            continue
        place = s.place
        haystack = [place.city, s.person.name]
        if s.level >= access.Level.DETAILS:
            haystack += [place.name, s.title]
        if s.level >= access.Level.FULL:
            haystack += [s.notes, plain(s.notes)]
        if s.level == access.Level.OWNER:
            haystack.append(s.external_ref)
        in_country = bool(country) and place.country == country
        text = len(q) > 2 or not country
        if in_country or (text and q and any(q in geocoding.plain(h or "") for h in haystack)):
            results.append(present.stay_dict(s, s.level, highlighted))
    return results


@dataclass
class Whereabouts:
    person: Person
    stays: list[dict]


def where_is(user, person: Person, on: date) -> Whereabouts:
    """Where a person the user may see is on a date (empty if unknown)."""
    if not access.visible_people(user).filter(pk=person.pk).exists():
        raise NotFound(_("No such person."))
    stays = access.with_levels(
        user,
        access.visible_stays(user)
        .filter(
            Q(person=person)
            | Q(companions=person)
            | (Q(pk__in=access.with_me(user).values("pk")) if person.user_id == user.pk else Q())
        )
        .filter(start_date__lte=on, end_date__gte=on)
        .distinct(),
    )
    highlighted = overlaps.highlighted_stay_ids(user)
    rows = []
    for s in stays:
        # Someone else's stay they are a companion on: named only where companions show.
        joint = s.person_id != person.pk
        if joint and s.level < access.Level.DETAILS:
            continue
        row = present.stay_dict(s, s.level, highlighted)
        if row and joint:
            row["with"] = {"id": s.person_id, "name": s.person.name}
        if row:
            rows.append(row)
    return Whereabouts(person, rows)


def find_people(user, name: str):
    """People the user may see whose name or username matches."""
    name = name.strip()
    return access.visible_people(user).filter(
        Q(name__icontains=name) | Q(user__username__iexact=name)
    )


# --- Assistant queries (the Claude connector, C3) ---------------------------


def _person(p) -> dict:
    return {"id": p.pk, "name": p.name}


def stay_detail(user, pk) -> dict:
    """One stay with what the viewer may see of it: companions and events
    from Details level, notes and bookings (not their cost) from Full."""
    stay = get_stay(user, pk)
    data = present.stay_dict(stay, stay.level, overlaps.highlighted_stay_ids(user))
    data["person"] = _person(stay.person)
    if stay.level >= access.Level.DETAILS:
        data["companions"] = [_person(c) for c in access.along(user, stay)]
        events = access.with_levels(user, access.visible_events(user).filter(stay=stay))
        data["events"] = [event_dict_for(user, e) for e in events if e.level]
    if stay.level >= access.Level.FULL:
        data["notes"] = stay.notes
    if stay.level >= access.Level.FULL:
        from . import booking_files  # it imports this module

        data["bookings"] = [
            shared_booking_dict(b)
            | (
                {"documents": [{"id": f["id"], "name": f["name"]} for f in files]}
                if (files := booking_files.shown(b, user)) and stay.level < access.Level.OWNER
                else {}
            )
            for b in shared_bookings(stay)
        ]
    if stay.level == access.Level.OWNER:
        data["external_ref"] = stay.external_ref
        data["no_lodging_needed"] = stay.no_lodging_needed
        data["seen_by"] = _seen_by(stay)
        data["trip"] = {"id": stay.trip_id, "title": stay.trip.title} if stay.trip_id else None
    return data | _together(user, stay, stay)


def _together(user, item, stay) -> dict:
    """For a stay, or an event of it, that is edited together."""
    from . import partners  # it imports this module

    out = {}
    if item is stay and (own := partners.note(user, stay)):
        out["own_note"] = own  # nobody else has it
    if access.can_work(user, item):
        out |= {"can_edit": True, "edited_together_with": [_person(stay.person)["name"]]}
    elif stay.person.user_id == user.pk and (rows := partners.with_whom(user, stay)):
        names = [r.partnership.other(user).person.name for r in rows]
        out["edited_together_with"] = names
    if "edited_together_with" in out:
        out["last_change"] = int(partners.mark(item) or 0)
    return out


def _seen_by(item) -> list[dict]:
    """Who sees a stay or event of the user's, and how much."""
    return [
        {"name": f.follower.person.name, "level": level.name.lower()}
        for f, level in access.event_viewers(item)
    ]


def shared_bookings(stay):
    """The stay owner's bookings for a stay, for a Full-level follower."""
    return stay.bookings.filter(owner_id=stay.person.user_id).order_by("starts_at")


def shared_booking_dict(b) -> dict:
    """A booking as a Full-level follower sees it: when, where and the
    reference, never the cost."""
    return {
        "kind": b.kind,
        "title": b.label,
        "provider": b.provider,
        "reference": b.reference,
        "starts_at": b.local_start.isoformat() if b.starts_at else None,
        "ends_at": b.local_end.isoformat() if b.ends_at else None,
        "seat": b.seat,
        "url": reverse("travel:booking_detail", args=[b.code]),
    }


def event_dict_for(user, event) -> dict:
    data = present.event_dict(event, event.level)
    if event.level >= access.Level.FULL:
        data["notes"] = event.notes
    return data


def event_detail(user, pk) -> dict:
    event = access.visible_events(user).filter(pk=pk).first()
    if event is not None:
        event.level = access.level_for(user, event)
    if event is None or event.level < access.Level.DETAILS:
        raise NotFound(_("No such event."))
    data = event_dict_for(user, event)
    data["person"] = _person(event.person)
    if event.stay_id is None:
        data["companions"] = [_person(c) for c in access.along(user, event)]
    if event.level >= access.Level.FULL:
        from . import wallet  # here: it reads what the pages say, which import this module

        data |= wallet.for_connector("event", event.code)
    if event.level == access.Level.OWNER:
        # Who the event really opens for, whatever its own visibility says.
        data["seen_by"] = _seen_by(event)
    return data | (_together(user, event, event.stay) if event.stay_id else {})


def find_place(query: str, country: str = "", point=None, near=()):
    """The place for a free-text name, with what else it could be (a
    geocoding.Found), or None if nothing matches. `near` is the coordinates
    of the stays around it, which decide between two places of one name."""
    try:
        return geocoding.find(query, country, point, near)
    except geocoding.LookupFailed as exc:
        log.warning("place lookup failed: %s", exc)
        if geocoding.outage_is_long():
            text = _(
                "%(query)s could not be looked up: the place lookup service has not been "
                "answering for a while, and may take longer to come back. This doesn't mean "
                "there is no such place. Give lat and lng with the name to save it without a "
                "lookup, or pick a place you have used before."
            )
        else:
            text = _(
                "%(query)s could not be looked up: the place lookup service isn't "
                "answering right now. This doesn't mean there is no such place. "
                "Try again in a minute, or pick a place you have used before."
            )
        raise ServiceError(
            _("The place lookup isn't answering"), {"place": [text % {"query": repr(query)}]}
        ) from exc


NEAR_DAYS = 14  # a stay further off in time than this says little about where they are


def near_points(user, start: date | None = None, end: date | None = None) -> list[tuple]:
    """Where the user's own plans put them around some dates: any stay during
    them, and the stays ending or starting within two weeks, the nearest in
    time first. Today's when no dates are given."""
    start = start or timezone.localdate()
    end = end or start
    mine = Stay.objects.filter(person__user=user).select_related("place")
    window = mine.filter(
        start_date__lte=end + timedelta(days=NEAR_DAYS),
        end_date__gte=start - timedelta(days=NEAR_DAYS),
    )

    def gap(s):
        if s.start_date <= end and s.end_date >= start:
            return 0
        return (start - s.end_date).days if s.end_date < start else (s.start_date - end).days

    rows = sorted(window[:20], key=lambda s: (gap(s), s.start_date))[:4]
    return [(s.place.lat, s.place.lng) for s in rows]


def place_object(query: str, country: str = "", point=None, near=()):
    """The saved Place for a place given as text, and its check (see place_found)."""
    fields, _label, check = place_found(query, country, point, near)
    if "place_id" in fields:
        data = fields
    else:
        data = {k.removeprefix("place_"): v for k, v in fields.items()}
    return geocoding.get_or_create_place(data), check


def place_found(
    query: str, country: str = "", point=None, near=()
) -> tuple[dict, str, dict | None]:
    """Form fields, a label and (when the match should be looked at) a check
    for a place given as text. Raises ServiceError when nothing matches."""
    found = find_place(query, country, point, near)
    if found is None:
        where = _(" in %(country)s") % {"country": country.upper()} if country else ""
        raise ServiceError(
            _("Place not found"),
            {
                "place": [
                    _("Couldn't find a place called %(query)s.") % {"query": repr(query)} + where
                ]
            },
        )
    place = found.place
    city = place.city if place.city != place.name else ""
    label = ", ".join(b for b in [place.name, city, place.country] if b)
    if place.place_id:
        return {"place_id": place.place_id}, label, found.check()
    fields = {
        "place_name": place.name,
        "place_city": place.city,
        "place_country": place.country,
        "place_lat": place.lat,
        "place_lng": place.lng,
        "place_source": place.source,
        "place_source_id": place.source_id,
    }
    return fields, label, found.check()


def place_fields(query: str, country: str = "") -> tuple[dict, str]:
    fields, label, _check = place_found(query, country)
    return fields, label


# Distances to someone seen at Location level are rounded, so that asking
# from many points can't pin down more than the city they chose to share.
COARSE_KM = 10


def who_is_near(user, lat: float, lng: float, start: date, end: date, radius_km: int) -> list[dict]:
    """People the user may see (Location level or more) with a stay within
    `radius_km` of a point, overlapping the dates. Closest first."""
    stays = access.with_levels(user, stays_between(user, start, end).exclude(person__user=user))
    highlighted = overlaps.highlighted_stay_ids(user)
    rows = []
    for s in stays:
        if s.level < access.Level.LOCATION:
            continue
        coarse = s.level < access.Level.DETAILS
        here = present.place_dict(s.place, coarse=coarse)
        km = haversine_km(lat, lng, here["lat"], here["lng"])
        if km > radius_km:
            continue
        km = round(km / COARSE_KM) * COARSE_KM if coarse else round(km)
        row = present.stay_dict(s, s.level, highlighted)
        rows.append({**row, "person": _person(s.person), "distance_km": km})
    rows.sort(key=lambda r: (r["distance_km"], r["start"]))
    return rows


def list_overlaps(user, include_past: bool = False) -> list[dict]:
    """Overlaps between the user's stays and people they follow, worked out
    now and each trimmed to the level the viewer may see. Stores nothing."""
    highlighted = overlaps.highlighted_stay_ids(user)
    levels = access.grants(user)
    seen = user.profile.overlaps_seen_at
    today = timezone.localdate()
    out = []
    for o in overlaps.current(user):
        if o.end_date < today and not include_past:
            continue
        level = access.level_for(user, o.their_stay, levels)
        if level < access.Level.LOCATION:
            continue
        coarse_km = level < access.Level.DETAILS
        km = o.distance_km
        if km is not None:
            km = round(km / COARSE_KM) * COARSE_KM if coarse_km else round(km)
        out.append(
            {
                "kind": o.kind,
                # At Location level the distance is rounded, so the wording stays as coarse.
                "kind_label": o.get_kind_display() if coarse_km else overlaps.kind_text(o),
                "start": o.start_date.isoformat(),
                "end": o.end_date.isoformat(),
                "distance_km": km,
                "possible": o.possible,
                "together": o.together,
                "new": seen is None or o.changed > seen,
                "person": _person(o.their_stay.person),
                "mine": present.stay_dict(o.my_stay, access.Level.OWNER, highlighted),
                "theirs": present.stay_dict(o.their_stay, level, highlighted),
            }
        )
    return out


def who_do_i_know(
    user, place=None, country: str = "", start: date | None = None, end: date | None = None
) -> list[dict]:
    """The user's private "people I know" list, filtered to a place (within
    their overlap radius, or nearby) or a country. With dates, only bases
    that hold then, and whether their own travel takes them away.
    Owner-only data."""
    from . import known

    radius = user.profile.overlap_radius_km
    country = country.strip().upper()
    out = {}
    places = list(
        KnownPlace.objects.filter(known__in=known_people(user)).select_related(
            "known__person", "place"
        )
    )
    theirs = (
        known.travels(user, {kp.known.person_id for kp in places}, start, end)
        if start and end
        else {}
    )
    for kp in places:
        if start and end and not kp.covers(start, end):
            continue
        where, km = None, None
        if place is not None and kp.scope == KnownPlace.Scope.CITY:
            km = round(haversine_km(place.lat, place.lng, kp.place.lat, kp.place.lng))
            where = "here" if km <= radius else "nearby" if km <= overlaps.NEARBY_KM else None
        target_country = country or (place.country if place is not None else "")
        if where is None and target_country and kp.place.country == target_country:
            where, km = "country", None
        if where is None:
            continue
        k = kp.known
        best = out.get(k.pk)
        if best and ORDER[best["where"]] <= ORDER[where]:
            continue
        out[k.pk] = {
            "person": _person(k.person),
            "where": where,
            "distance_km": km,
            "place": present.place_label(kp.place),
            "note": kp.note,
            "from": kp.from_date.isoformat() if kp.from_date else None,
            "until": kp.until_date.isoformat() if kp.until_date else None,
            "how_known": k.how_known,
            "reach_out": k.reach_out,
            "tags": k.tag_list,
            "last_met": k.last_met.isoformat() if k.last_met else None,
            "could_stay_with_them": k.can_host or None,
            "muted": k.muted,
        }
        if start and end:
            gone, gone_to = known.away(kp, theirs.get(k.person_id, []), start, end)
            out[k.pk]["away_then"] = gone or None
            out[k.pk]["away_in"] = gone_to or None
    return sorted(
        out.values(), key=lambda r: (ORDER[r["where"]], r["distance_km"] or 0, r["person"]["name"])
    )

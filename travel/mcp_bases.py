"""Connector tools for where people are based: the user's private notes on
their contacts and the people they follow. Nobody else ever sees them."""

import re
from dataclasses import asdict

from django.db import transaction
from django.urls import reverse

from . import access, known, present, services
from .geo import distance_km
from .geocoding import get_or_create_place
from .mcp import (
    DATE,
    DRY_RUN,
    INVALID_PARAMS,
    PLACE_HINTS,
    RpcError,
    Tool,
    _date,
    _int,
    _place_or_error,
    _schema,
    _text,
)
from .models import Change, KnownPerson, KnownPlace, Stay, Trip
from .services import preview

HOST = {"yes": "they have offered", "ask": "worth asking", "": "not set"}


def base_dict(kp: KnownPlace) -> dict:
    return {
        "base_id": kp.pk,
        "place": present.place_label(kp.place),
        "scope": kp.scope,
        "from": kp.from_date.isoformat() if kp.from_date else None,
        "until": kp.until_date.isoformat() if kp.until_date else None,
        "note": kp.note,
    }


def notes_dict(k: KnownPerson) -> dict:
    return {
        "how_known": k.how_known,
        "reach_out": k.reach_out,
        "tags": k.tag_list,
        "last_met": k.last_met.isoformat() if k.last_met else None,
        "could_stay_with_them": k.can_host or None,
        "muted": k.muted,
    }


def about(user, people) -> dict[int, dict]:
    """{person id: {bases, ...notes}} for list_people."""
    out = {}
    records = known.known_people(user).filter(person__in=people).prefetch_related("places__place")
    for k in records:
        out[k.person_id] = {"bases": [base_dict(kp) for kp in k.places.all()], **notes_dict(k)}
    return out


def log(user, channel, action, kp, before=None, after=None, pk=None):
    """Bases in the change history. Listed there, not undone from it."""
    Change.objects.create(
        user=user,
        channel=channel[:80],
        action=action,
        kind="base",
        item_id=pk or kp.pk,
        label=f"{kp.known.person.name}: {present.place_label(kp.place)}"[:300],
        before=before,
        after=after,
    )


def log_contact_deleted(user, channel, contact):
    """A contact about to be deleted, and each base that goes with them, in
    the change history. Listed there, not undone from it."""
    for kp in KnownPlace.objects.filter(known__owner=user, known__person=contact).select_related(
        "known__person", "place"
    ):
        log(user, channel, Change.Action.DELETE, kp, base_dict(kp))
    Change.objects.create(
        user=user,
        channel=channel[:80],
        action=Change.Action.DELETE,
        kind="contact",
        item_id=contact.pk,
        label=contact.name[:300],
        before={"name": contact.name, "stays": contact.stays.count()},
    )


def _person(user, arguments):
    pk = _int(arguments, "person_id", required=True)
    person = access.visible_people(user).exclude(user=user).filter(pk=pk).first()
    if person is None:
        raise RpcError(
            INVALID_PARAMS, "person_id must be a contact or someone the user follows (list_people)"
        )
    return person


def _span(arguments):
    start, end = _date(arguments, "from"), _date(arguments, "until")
    if start and end and end < start:
        raise RpcError(INVALID_PARAMS, "until is before from")
    return start, end


def _save_base(user, arguments: dict, channel: str = "mcp") -> dict:
    person = _person(user, arguments)
    base_id = _int(arguments, "base_id")
    existing = None
    if base_id is not None:
        existing = KnownPlace.objects.filter(
            pk=base_id, known__owner=user, known__person=person
        ).first()
        if existing is None:
            raise RpcError(INVALID_PARAMS, "No base of that person with that base_id")
    query = _text(arguments, "place")
    if existing is None and not query:
        raise RpcError(INVALID_PARAMS, "place is required for a new base")
    scope = _text(arguments, "scope") or (existing.scope if existing else KnownPlace.Scope.CITY)
    if scope not in KnownPlace.Scope.values:
        raise RpcError(INVALID_PARAMS, "scope must be city or country")
    found = _place_or_error(query, arguments) if query else None
    start, end = _span(arguments)

    def run(dry):
        record, _new = KnownPerson.objects.get_or_create(owner=user, person=person)
        kp = existing or KnownPlace(known=record)
        before = base_dict(kp) if existing else None
        kp.scope = scope
        if found is not None:
            kp.place = get_or_create_place(asdict(found))
        if "from" in arguments:
            kp.from_date = start
        if "until" in arguments:
            kp.until_date = end
        if "note" in arguments:
            kp.note = _text(arguments, "note")[:120]
        if kp.from_date and kp.until_date and kp.until_date < kp.from_date:
            raise RpcError(INVALID_PARAMS, "until is before from")
        kp.save()
        action = Change.Action.UPDATE if existing else Change.Action.CREATE
        log(user, channel, action, kp, before, base_dict(kp))
        return {
            "dry_run": dry,
            "action": "update" if existing else "create",
            "person": {
                "id": person.pk,
                "name": person.name,
                "url": reverse("travel:person_detail", args=[person.code]),
            },
            "base": base_dict(kp),
            "seen_by": "the user only",
        }

    if arguments.get("dry_run"):
        return preview(lambda: run(True))
    with transaction.atomic():
        return run(False)


def _remove_base(user, arguments: dict, channel: str = "mcp") -> dict:
    kp = (
        KnownPlace.objects.filter(pk=_int(arguments, "base_id", required=True), known__owner=user)
        .select_related("known__person", "place")
        .first()
    )
    if kp is None:
        raise RpcError(INVALID_PARAMS, "No base with that base_id (see list_people)")
    out = {"person": kp.known.person.name, "base": base_dict(kp)}
    if arguments.get("dry_run"):
        return {"dry_run": True, "would": "remove", **out}
    with transaction.atomic():
        log(user, channel, Change.Action.DELETE, kp, out["base"])
        kp.delete()
    return {"action": "remove", **out}


NOTE_FIELDS = ("how_known", "reach_out", "tags")


def _save_notes(user, arguments: dict, channel: str = "mcp") -> dict:
    person = _person(user, arguments)
    given = [
        k for k in (*NOTE_FIELDS, "last_met", "could_stay_with_them", "muted") if k in arguments
    ]
    if not given:
        raise RpcError(INVALID_PARAMS, "Nothing to change: give at least one field")
    host = arguments.get("could_stay_with_them")
    if "could_stay_with_them" in arguments and (host or "") not in HOST:
        raise RpcError(INVALID_PARAMS, "could_stay_with_them must be yes, ask or null")

    def run(dry):
        record, _new = KnownPerson.objects.get_or_create(owner=user, person=person)
        for field in NOTE_FIELDS:
            if field in arguments:
                value = arguments[field]
                if field == "tags" and isinstance(value, list):
                    value = ", ".join(str(v) for v in value)
                setattr(record, field, str(value or "")[:200])
        if "last_met" in arguments:
            record.last_met = _date(arguments, "last_met")
        if "could_stay_with_them" in arguments:
            record.can_host = host or ""
        if "muted" in arguments:
            record.muted = bool(arguments["muted"])
        record.save()
        return {
            "dry_run": dry,
            "person": {
                "id": person.pk,
                "name": person.name,
                "url": reverse("travel:person_detail", args=[person.code]),
            },
            "notes": notes_dict(record),
            "seen_by": "the user only",
        }

    if arguments.get("dry_run"):
        return preview(lambda: run(True))
    with transaction.atomic():
        return run(False)


def match_dict(m: known.Match) -> dict:
    k = m.known
    row = {
        "person": {
            "id": k.person_id,
            "name": k.person.name,
            "url": reverse("travel:person_detail", args=[k.person.code]),
        },
        "where": m.where,
        "distance_km": m.distance_km,
        "base": base_dict(m.place),
        "away_then": m.away or None,
        "away_in": m.away_in or None,
        **notes_dict(k),
    }
    row["message_draft"] = known.draft(m)
    return row


def based_where_going(user) -> list[dict]:
    """For list_overlaps: who is based at each upcoming stay of the user's."""
    out = []
    for stay, matches in known.along(user, [m[0].stay for m in known.upcoming(user).values()]):
        out.append(
            {
                "stay_id": stay.pk,
                "place": present.place_label(stay.place),
                "start": stay.start_date.isoformat(),
                "end": stay.end_date.isoformat(),
                "people": [match_dict(m) for m in matches],
            }
        )
    return out


def _mine(user, arguments) -> tuple[str, list[Stay]]:
    trip_id, ids = arguments.get("trip_id"), arguments.get("stay_ids")
    stays = Stay.objects.filter(person__user=user).select_related("place", "person")
    if trip_id is not None:
        trip = Trip.objects.filter(owner=user, pot=False, **services.by_ref(trip_id)).first()
        if trip is None:
            raise RpcError(INVALID_PARAMS, f"No trip of yours with id {trip_id}")
        return trip.title, list(stays.filter(trip=trip))
    if ids:
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            raise RpcError(INVALID_PARAMS, "stay_ids must be a list of numbers")
        found = list(stays.filter(pk__in=ids))
        if len(found) != len(set(ids)):
            raise RpcError(INVALID_PARAMS, "stay_ids must all be stays of the user's own")
        return "", found
    raise RpcError(INVALID_PARAMS, "Give trip_id or stay_ids")


def _along(user, arguments: dict, channel: str = "mcp") -> dict:
    name, stays = _mine(user, arguments)
    radius = user.profile.overlap_radius_km
    stops = []
    for stay, matches in known.along(user, stays):
        passing = services.who_is_near(
            user, stay.place.lat, stay.place.lng, stay.start_date, stay.end_date, radius
        )
        stops.append(
            {
                "stay_id": stay.pk,
                "place": present.place_label(stay.place),
                "start": stay.start_date.isoformat(),
                "end": stay.end_date.isoformat(),
                "status": stay.status,
                "based_there": [match_dict(m) for m in matches],
                "travelling_there_too": passing,
            }
        )
    return {
        "trip": name or None,
        "stops": stops,
        "note": (
            "based_there comes from the user's private notes on where people live; "
            "travelling_there_too from stays the user can see. away_then 'all' means "
            "their own travel takes them elsewhere for the whole stop, 'part' for some "
            "of it. could_stay_with_them is the user's own note: never assume it when it "
            "is null. message_draft is for the user to send themselves: nothing is sent."
        ),
    }


def _candidates(user):
    """Stays noted for a contact that stand in for where they live: the title
    says 'base' or 'home'."""
    stays = Stay.objects.filter(person__owner=user).select_related("place", "person")
    return [s for s in stays if re.search(r"\b(base|based|home|lives)\b", s.title, re.I)]


def _convert(user, arguments: dict, channel: str = "mcp") -> dict:
    ids = arguments.get("stay_ids")
    found = _candidates(user)
    if ids is not None:
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            raise RpcError(INVALID_PARAMS, "stay_ids must be a list of numbers")
        found = list(
            Stay.objects.filter(person__owner=user, pk__in=ids).select_related("place", "person")
        )
        if len(found) != len(set(ids)):
            raise RpcError(
                INVALID_PARAMS, "stay_ids must all be stays noted for the user's contacts"
            )
    keep_start = bool(arguments.get("keep_start_dates"))
    keep_end = bool(arguments.get("keep_end_dates"))
    dry = arguments.get("dry_run", True) is not False
    has = {}
    for kp in KnownPlace.objects.filter(
        known__owner=user, known__person__in={s.person_id for s in found}
    ).select_related("place"):
        has.setdefault(kp.known.person_id, []).append(kp)
    rows = []
    with transaction.atomic():
        for stay in found:
            existing = has.get(stay.person_id, [])
            same = next(
                (
                    kp
                    for kp in existing
                    if kp.scope == KnownPlace.Scope.CITY
                    and distance_km(kp.place, stay.place) <= user.profile.overlap_radius_km
                ),
                None,
            )
            start = stay.start_date if keep_start else None
            end = stay.end_date if keep_end else None
            row = {
                "stay_id": stay.pk,
                "title": stay.title,
                "stay_dates": [stay.start_date.isoformat(), stay.end_date.isoformat()],
                "person": {"id": stay.person_id, "name": stay.person.name},
                "bases_they_already_have": [base_dict(kp) for kp in existing],
                "events_on_the_stay": stay.events.count(),
            }
            if same is not None:
                row["becomes_base"] = None
                row["result"] = "stay deleted; the base they already have there is kept as it is"
            else:
                row["becomes_base"] = {
                    "place": present.place_label(stay.place),
                    "from": start.isoformat() if start else None,
                    "until": end.isoformat() if end else None,
                }
                if existing:
                    row["result"] = "a second base, beside the one they already have elsewhere"
            rows.append(row)
            if dry:
                continue
            if same is None:
                record, _new = KnownPerson.objects.get_or_create(owner=user, person=stay.person)
                kp = KnownPlace.objects.create(
                    known=record,
                    place=stay.place,
                    from_date=start,
                    until_date=end,
                    note=stay.notes[:120] if stay.notes else "",
                )
                row["base_id"] = kp.pk
                has.setdefault(stay.person_id, []).append(kp)
                log(user, channel, Change.Action.CREATE, kp, None, base_dict(kp))
            stay.delete()
    return {
        "dry_run": dry,
        "converted" if not dry else "would_convert": rows,
        "note": (
            "Each stay is deleted and a base takes its place. The stay's dates are dropped "
            "unless keep_start_dates or keep_end_dates, as a made-up date would wrongly "
            "limit the base. Where the person already has a base in that place, no second "
            "one is made. Nothing changes until dry_run is false: show the user the list first."
        ),
    }


PERSON_ID = {"type": "integer", "description": "A contact or someone you follow, from list_people"}

TOOLS = [
    Tool(
        name="save_home_base",
        title="Note where someone is based",
        description=(
            "Note where a contact or someone the user follows lives or is based, with "
            "from and until dates when it is for a time (a past or next base is another "
            "base with its own dates). Private to the user; it feeds who_do_i_know, "
            "who_is_along and the reach-out reminders. Not for a visit: that is a stay "
            "(plan_stay with person_id). With base_id, changes that base. dry_run previews."
        ),
        input_schema=_schema(
            {
                "person_id": PERSON_ID,
                "place": {
                    "type": "string",
                    "description": "A city, or a country for scope country",
                },
                **PLACE_HINTS,
                "scope": {
                    "type": "string",
                    "enum": list(KnownPlace.Scope.values),
                    "description": "city (default): that city and around. country: anywhere in it",
                },
                "from": {**DATE, "description": "Based there from; leave out if always"},
                "until": {**DATE, "description": "Until; leave out if still there"},
                "note": {"type": "string"},
                "base_id": {"type": "integer", "description": "To change an existing base"},
                "dry_run": DRY_RUN,
            },
            ("person_id",),
        ),
        scope="write",
        read_only=False,
        idempotent=True,
        run=_save_base,
        destructive=True,
    ),
    Tool(
        name="remove_home_base",
        title="Remove a base",
        description="Remove a base noted for someone (base_id from list_people). dry_run previews.",
        input_schema=_schema({"base_id": {"type": "integer"}, "dry_run": DRY_RUN}, ("base_id",)),
        scope="write",
        read_only=False,
        destructive=True,
        run=_remove_base,
    ),
    Tool(
        name="save_person_notes",
        title="Your private notes on someone",
        description=(
            "The user's private notes on a contact or someone they follow: how they know "
            "them, how to reach them, tags, when they last met, and whether the user "
            "could stay with them (yes: they have offered; ask: worth asking; null: not "
            "set). Only what the user told you: never guess could_stay_with_them. Fields "
            "left out stay as they are."
        ),
        input_schema=_schema(
            {
                "person_id": PERSON_ID,
                "how_known": {"type": "string"},
                "reach_out": {"type": "string", "description": "Email, phone, WhatsApp or a link"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "last_met": DATE,
                "could_stay_with_them": {"type": ["string", "null"], "enum": ["yes", "ask", None]},
                "muted": {"type": "boolean", "description": "No reminders or suggestions"},
                "dry_run": DRY_RUN,
            },
            ("person_id",),
        ),
        scope="write",
        read_only=False,
        idempotent=True,
        run=_save_notes,
        destructive=True,
    ),
    Tool(
        name="who_is_along",
        title="Who is based or travelling along a route",
        description=(
            "For each stop of one of the user's trips (trip_id) or of some of their stays "
            "(stay_ids; ideas with rough dates work too): who is based there, from the "
            "user's private notes, and who is travelling there at the same time. Says "
            "when someone based there is away on those dates. For a place with no stay "
            "yet, use who_do_i_know."
        ),
        input_schema=_schema(
            {
                "trip_id": {"type": ["integer", "string"]},
                "stay_ids": {"type": "array", "items": {"type": "integer"}},
            }
        ),
        scope="read",
        run=_along,
        read_only=True,
    ),
    Tool(
        name="convert_base_stays",
        title="Turn stand-in stays into bases",
        description=(
            "Before bases existed, where a contact lives was sometimes saved as a long "
            "stay titled like 'Sam's base'. This turns such stays into real bases and "
            "deletes the stays. With no stay_ids it finds contacts' stays whose title "
            "says base or home. It previews unless dry_run is false: show the user the "
            "list and get their yes first, as deleting the stays can't be undone here."
        ),
        input_schema=_schema(
            {
                "stay_ids": {"type": "array", "items": {"type": "integer"}},
                "keep_start_dates": {
                    "type": "boolean",
                    "description": "Keep each stay's start as the base's from (default: drop it)",
                },
                "keep_end_dates": {
                    "type": "boolean",
                    "description": "Keep each stay's end as the base's until (default: drop it)",
                },
                "dry_run": {"type": "boolean", "default": True},
            }
        ),
        scope="write",
        read_only=False,
        destructive=True,
        run=_convert,
    ),
]

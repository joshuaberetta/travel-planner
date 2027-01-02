"""Drafts: stays, events and bookings proposed from outside sources, for review.

Claude (or later the app's own agent) reads a booking email or itinerary
and proposes items; they land here, matched against what is already in the
plan, and change nothing until the owner confirms them.
"""

from dataclasses import dataclass
from datetime import date

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from . import access, services
from .geo import haversine_km
from .models import Booking, Draft, Place, Stay

# A proposed stay this close (and overlapping in dates) to one of the
# person's stays is probably the same trip.
SAME_PLACE_KM = 50


def _point(data: dict):
    if data.get("place_id"):
        place = Place.objects.filter(pk=data["place_id"]).first()
        return (place.lat, place.lng) if place else None
    if data.get("place_lat") is not None and data.get("place_lng") is not None:
        return float(data["place_lat"]), float(data["place_lng"])
    return None


def find_match(user, kind: str, data: dict, ref: str):
    """(item, reason) for an existing item this draft probably is."""
    if kind == "booking":
        found, reason, _unclear = services.match_booking(user, data)
        return found, reason
    model = services.KINDS[kind]
    found = services.find_by_ref(user, model, ref)
    if found is not None:
        return found, "external_ref"
    if kind != "stay":
        return None, ""
    try:
        start = date.fromisoformat(str(data["start_date"]))
        end = date.fromisoformat(str(data["end_date"]))
    except (KeyError, ValueError):
        return None, ""
    point = _point(data)
    if point is None:
        return None, ""
    candidates = Stay.objects.filter(
        person_id=data.get("person"),
        person__in=access.editable_people(user),
        start_date__lte=end,
        end_date__gte=start,
    ).select_related("place")
    for stay in candidates:
        if haversine_km(*point, stay.place.lat, stay.place.lng) <= SAME_PLACE_KM:
            return stay, "same_dates_place"
    return None, ""


def _check(user, kind: str, data: dict, instance) -> dict:
    """Validation problems saving this would hit, found by a dry run."""

    def attempt():
        try:
            services.save_item(kind, user, data, instance, "draft-check")
        except services.ServiceError as e:
            return e.errors
        return {}

    return services.preview(attempt)


@dataclass
class UpToDate:
    """A proposal that says only what is already saved: no draft is made."""

    item: object
    reason: str


def up_to_date_dict(kind: str, found: UpToDate, data: dict) -> dict:
    start, end = _span(found.item)
    return {
        "id": None,
        "kind": kind,
        "status": "up_to_date",
        "title": data.get("title", ""),
        "start": start,
        "end": end,
        "match": {
            "id": found.item.pk,
            "label": str(found.item),
            "start": start,
            "end": end,
            "reason": found.reason,
            "would_change": {},
        },
        "problems": {},
        "note": "Already saved and up to date: no draft was made, and there is nothing to confirm.",
    }


def propose(
    user,
    kind: str,
    data: dict,
    place_label: str = "",
    source: str = "",
    ref: str = "",
    channel: str = "web",
) -> "Draft | UpToDate":
    """Store a draft (or refresh the pending one with the same reference).
    A booking that is already saved just so gives UpToDate instead."""
    data = dict(data)
    if kind == "booking":
        if source:
            data.setdefault("source", source[:200])
    else:
        data.setdefault("person", user.person.pk)
    match, reason = find_match(user, kind, data, ref)
    if match is None:
        data = services.with_model_defaults(services.LOGGED[kind], data)
    problems = _check(user, kind, data, match)
    if kind == "booking" and match is None:
        unclear = services.match_booking(user, data)[2]
        if unclear:
            ids = ", ".join(str(b.pk) for b in unclear)
            problems = {
                **problems,
                "match": [
                    f"This reference is already on saved booking(s) with id {ids}, and the route "
                    "can't be told apart from here. Ask whether this changes one of them, "
                    "and confirm with its id in match_id, or as_new for another leg."
                ],
            }
        else:
            alike = services.similar_bookings(user, data)
            if alike:
                ids = ", ".join(str(b.pk) for b in alike)
                problems = {
                    **problems,
                    "match": [
                        f"Saved booking(s) with id {ids} are the same journey at the same time "
                        "under another reference. Ask whether this is the same booking, and "
                        "confirm with its id in match_id, or as_new if it is a second ticket."
                    ],
                }
    if kind == "booking" and match is not None and not problems:
        # Afresh: the dry run above wrote the new values onto `match` in memory.
        match = type(match).objects.get(pk=match.pk)
        if not services.would_change(match, data):
            # The same email again: nothing to review, and no draft to clear away.
            if ref:
                Draft.objects.filter(
                    user=user, kind=kind, external_ref=ref, status=Draft.Status.PENDING
                ).delete()
            return UpToDate(match, reason)
    draft = None
    if ref:
        draft = Draft.objects.filter(
            user=user, kind=kind, external_ref=ref, status=Draft.Status.PENDING
        ).first()
    draft = draft or Draft(user=user, kind=kind, external_ref=ref)
    draft.data = data
    draft.place_label = place_label[:300]
    draft.source = source[:200]
    draft.match_id = match.pk if match else None
    draft.match_reason = reason
    draft.problems = problems
    draft.channel = channel[:80]
    draft.save()
    return draft


def pending(user):
    return Draft.objects.filter(user=user, status=Draft.Status.PENDING)


def get_pending(user, pk) -> Draft:
    draft = pending(user).filter(pk=pk).first()
    if draft is None:
        raise services.NotFound(_("No such draft waiting for review."))
    return draft


def confirm(user, draft: Draft, overrides: dict | None = None, as_new=False, channel="web"):
    """Save the draft into the plan: as an update of its match, unless
    `as_new`, else as a new item. Returns the saved stay or event."""
    model = services.LOGGED[draft.kind]
    instance = None
    if draft.match_id and not as_new:
        instance = model.objects.filter(pk=draft.match_id).first()
        if instance is not None and not access.can_edit(user, instance):
            instance = None
    data = {**draft.data, **(overrides or {})}
    if instance is not None:
        # An update only applies what the draft actually says.
        data.pop("person", None)
    else:
        data = services.with_model_defaults(model, data)
    with transaction.atomic():
        obj = services.save_item(
            draft.kind, user, data, instance, channel, draft.external_ref or None
        )
        draft.status = Draft.Status.CONFIRMED
        draft.item_id = obj.pk
        draft.decided_at = timezone.now()
        draft.problems = {}
        draft.save(update_fields=["status", "item_id", "decided_at", "problems"])
    return obj


def discard(user, draft: Draft) -> None:
    draft.status = Draft.Status.DISCARDED
    draft.decided_at = timezone.now()
    draft.save(update_fields=["status", "decided_at"])


def _span(item) -> tuple[str, str]:
    if isinstance(item, Booking):
        end = item.local_end
        return item.local_start.isoformat(), end.isoformat() if end else ""
    return item.start_date.isoformat(), item.end_date.isoformat()


# Copies of a contact's plans once kept "From Ana" in the sender's language, under
# the channel "friend". Since then they keep the name alone, under "contact".
_FROM = ("From ", "De la part de ", "De ", "من ")


def source_of(draft: Draft) -> str:
    """Where it came from. For a copy of plans someone offered, that is their name."""
    if draft.channel == "friend":
        for word in _FROM:
            if draft.source.startswith(word):
                return draft.source.removeprefix(word)
    return draft.source


def as_dict(draft: Draft) -> dict:
    d = draft.data
    match = None
    if draft.match_id:
        model = services.LOGGED[draft.kind]
        item = model.objects.filter(pk=draft.match_id).first()
        if item is not None:
            start, end = _span(item)
            match = {
                "id": item.pk,
                "label": str(item),
                "start": start,
                "end": end,
                "reason": draft.match_reason,
                "would_change": services.would_change(item, d),
            }
    possible = []
    if draft.kind == "booking" and match is None and "match" in (draft.problems or {}):
        # It may change one of these: the reference is theirs, the route unclear.
        unclear = services.match_booking(draft.user, d)[2]
        # Why each is offered: its reference is this one's, or it is the same
        # journey at the same time under another.
        why = "reference" if unclear else "journey"
        for b in unclear or services.similar_bookings(draft.user, d):
            start, end = _span(b)
            possible.append({"id": b.pk, "label": str(b), "start": start, "end": end, "why": why})
    return {
        "id": draft.pk,
        "kind": draft.kind,
        "status": draft.status,
        "title": d.get("title", ""),
        "place": draft.place_label,
        "start": d.get("start_date") or d.get("starts_at"),
        "end": d.get("end_date") or d.get("ends_at"),
        "fields": {k: v for k, v in d.items() if not k.startswith("place_")},
        "source": source_of(draft),
        "external_ref": draft.external_ref,
        "match": match,
        "possible_matches": possible,
        "problems": draft.problems,
        "warnings": draft.warnings,
        "item_id": draft.item_id,
    }

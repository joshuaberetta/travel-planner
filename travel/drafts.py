"""Drafts: stays and events proposed from outside sources, for review.

Claude (or later the app's own agent) reads a booking email or itinerary
and proposes items; they land here, matched against what is already in the
plan, and change nothing until the owner confirms them.
"""

from datetime import date

from django.db import transaction
from django.utils import timezone

from . import access, services
from .geo import haversine_km
from .models import Draft, Place, Stay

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
    saver = services.save_stay if kind == "stay" else services.save_event

    def attempt():
        try:
            saver(user, data, instance, "draft-check")
        except services.ServiceError as e:
            return e.errors
        return {}

    return services.preview(attempt)


def propose(
    user,
    kind: str,
    data: dict,
    place_label: str = "",
    source: str = "",
    ref: str = "",
    channel: str = "web",
) -> Draft:
    """Store a draft (or refresh the pending one with the same reference)."""
    data = dict(data)
    data.setdefault("person", user.person.pk)
    match, reason = find_match(user, kind, data, ref)
    if match is None:
        data = services.with_model_defaults(services.KINDS[kind], data)
    problems = _check(user, kind, data, match)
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
        raise services.NotFound("No such draft waiting for review.")
    return draft


def confirm(user, draft: Draft, overrides: dict | None = None, as_new=False, channel="web"):
    """Save the draft into the plan: as an update of its match, unless
    `as_new`, else as a new item. Returns the saved stay or event."""
    model = services.KINDS[draft.kind]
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
    saver = services.save_stay if model is Stay else services.save_event
    with transaction.atomic():
        obj = saver(user, data, instance, channel, draft.external_ref or None)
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


def as_dict(draft: Draft) -> dict:
    d = draft.data
    match = None
    if draft.match_id:
        model = services.KINDS[draft.kind]
        item = model.objects.filter(pk=draft.match_id).select_related("place").first()
        if item is not None:
            match = {
                "id": item.pk,
                "label": str(item),
                "start": item.start_date.isoformat(),
                "end": item.end_date.isoformat(),
                "reason": draft.match_reason,
                "would_change": services.diff(
                    {k: v for k, v in services.snapshot(item).items() if k in d},
                    {k: v for k, v in d.items() if k in services.snapshot(item)},
                ),
            }
    return {
        "id": draft.pk,
        "kind": draft.kind,
        "status": draft.status,
        "title": d.get("title", ""),
        "place": draft.place_label,
        "start": d.get("start_date"),
        "end": d.get("end_date"),
        "fields": {k: v for k, v in d.items() if not k.startswith("place_")},
        "source": draft.source,
        "external_ref": draft.external_ref,
        "match": match,
        "problems": draft.problems,
        "item_id": draft.item_id,
    }

"""Groups of followers and the levels set for them on single stays, events
and trips (the rules are in access.py). Kept apart from the stay and event
forms so the connector, which saves through those forms, never touches them."""

from datetime import date

from django.db import transaction

from . import access, present
from .models import Audience, Event, Follow, ShareLevel, ShareOverride, Stay, Trip

PREFIX = "group_"
TARGET = {Stay: "stay", Event: "event", Trip: "trip"}


def can_share(user, obj) -> bool:
    """Group levels apply to your own plans only, never a contact's."""
    if isinstance(obj, Trip):
        return obj.owner_id == user.id
    return obj.person_id is None or obj.person.user_id == user.id


def group_rows(user, obj) -> list[dict]:
    """One row per group of the user's, with the level set on `obj` ("" for
    none), for the "Who sees this" part of a form."""
    groups = list(Audience.objects.filter(owner=user))
    if not groups or (obj is not None and obj.pk and not can_share(user, obj)):
        return []
    current = {}
    if obj is not None and obj.pk:
        current = dict(
            ShareOverride.objects.filter(**{TARGET[type(obj)]: obj}).values_list(
                "audience_id", "level"
            )
        )
    return [{"group": g, "name": f"{PREFIX}{g.pk}", "value": current.get(g.pk, "")} for g in groups]


@transaction.atomic
def save_levels(user, obj, data) -> bool:
    """Set group levels on `obj` from form data (`group_<id>`: a ShareLevel
    value, or "" for the member's own level). Returns whether anything changed."""
    if not can_share(user, obj):
        return False
    target = TARGET[type(obj)]
    valid = set(ShareLevel.values)
    changed = False
    for group in Audience.objects.filter(owner=user):
        key = f"{PREFIX}{group.pk}"
        if key not in data:
            continue
        value = data.get(key) or ""
        existing = ShareOverride.objects.filter(audience=group, **{target: obj}).first()
        if value not in valid:
            if existing:
                existing.delete()
                changed = True
        elif existing is None:
            ShareOverride.objects.create(audience=group, level=value, **{target: obj})
            changed = True
        elif existing.level != value:
            existing.level = value
            existing.save(update_fields=["level"])
            changed = True
    return changed


def followers(user):
    return (
        Follow.objects.filter(followed=user, status=Follow.Status.APPROVED)
        .select_related("follower__person")
        .order_by("follower__person__name")
    )


def preview(owner, follow: Follow, today: date) -> list[dict]:
    """The owner's stays from `today` on as `follow`'s follower sees them."""
    viewer = follow.follower
    g = access.grants(viewer)
    stays = Stay.objects.filter(person__user=owner, end_date__gte=today).select_related(
        "place", "person"
    )
    rows = []
    for stay in stays.order_by("start_date"):
        level = access.level_for(viewer, stay, g)
        data = present.stay_dict(stay, level, frozenset())  # only the title is used
        rows.append(
            {
                "stay": stay,
                "level": level,
                "shown": data["title"] if data else "",
                "events": [
                    e
                    for e in stay.events.all()
                    if access.level_for(viewer, e, g) >= access.Level.DETAILS
                ],
            }
        )
    return rows

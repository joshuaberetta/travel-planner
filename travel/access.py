"""Who may see and edit what, and how much. Every view goes through here.

Rules (private by default):
- You see and edit your own Person and the contacts you own: everything.
- You see another user's stays only if you follow them (approved) and they
  marked the stay for followers. How much you see depends on the level they
  gave you:
    BUSY      that they are away on those dates; no place, title or category
    LOCATION  also the place (city, country) and status
    DETAILS   also title, category, events and companions
  Notes and visibility settings are never shown to anyone but the owner.
- Events are shown to followers only at DETAILS level, when their stay (or,
  for an event outside a stay, the event itself) is marked for followers.
- Contacts (people without accounts) are never shown to anyone else.
"""

from enum import IntEnum, nonmember

from django.db.models import Q, QuerySet

from .models import Event, Follow, FollowLevel, Person, Stay, Visibility


class Level(IntEnum):
    NONE = 0
    BUSY = 1
    LOCATION = 2
    DETAILS = 3
    OWNER = 4

    # Templates get the class as `L`; stop Django calling it.
    do_not_call_in_templates = nonmember(True)


_FROM_FOLLOW = {
    FollowLevel.BUSY: Level.BUSY,
    FollowLevel.LOCATION: Level.LOCATION,
    FollowLevel.DETAILS: Level.DETAILS,
}


def followed_levels(user) -> dict[int, Level]:
    """{user id: Level} for everyone `user` follows with an approved follow."""
    if not user.is_authenticated:
        return {}
    rows = Follow.objects.filter(follower=user, status=Follow.Status.APPROVED).values_list(
        "followed_id", "level"
    )
    return {uid: _FROM_FOLLOW[level] for uid, level in rows}


def editable_people(user) -> QuerySet[Person]:
    if not user.is_authenticated:
        return Person.objects.none()
    return Person.objects.filter(Q(user=user) | Q(owner=user))


def visible_stays(user) -> QuerySet[Stay]:
    if not user.is_authenticated:
        return Stay.objects.none()
    return Stay.objects.filter(
        Q(person__user=user)
        | Q(person__owner=user)
        | Q(visibility=Visibility.FRIENDS, person__user_id__in=list(followed_levels(user)))
    ).select_related("person", "place")


def visible_events(user) -> QuerySet[Event]:
    if not user.is_authenticated:
        return Event.objects.none()
    details = [uid for uid, lvl in followed_levels(user).items() if lvl >= Level.DETAILS]
    return Event.objects.filter(
        Q(person__user=user)
        | Q(person__owner=user)
        | Q(stay__isnull=False, stay__visibility=Visibility.FRIENDS, person__user_id__in=details)
        | Q(stay__isnull=True, visibility=Visibility.FRIENDS, person__user_id__in=details)
    ).select_related("person", "place", "stay__place")


def visible_people(user) -> QuerySet[Person]:
    """People whose name may appear in filters and pickers: yourself, your
    contacts, and users you follow (approved)."""
    if not user.is_authenticated:
        return Person.objects.none()
    return Person.objects.filter(
        Q(user=user) | Q(owner=user) | Q(user_id__in=list(followed_levels(user)))
    )


def can_edit(user, obj) -> bool:
    if hasattr(obj, "owner_id") and not isinstance(obj, Person):  # trips, bookings
        return user.is_authenticated and obj.owner_id == user.id
    person = obj if isinstance(obj, Person) else obj.person
    return user.is_authenticated and (person.user_id == user.id or person.owner_id == user.id)


def level_for(user, obj, levels: dict[int, Level] | None = None) -> Level:
    """How much `user` may see of a stay or event. Pass `levels` (from
    followed_levels) when checking many objects."""
    if can_edit(user, obj):
        return Level.OWNER
    if levels is None:
        levels = followed_levels(user)
    stay = obj if isinstance(obj, Stay) else obj.stay
    marked = (stay.visibility if stay else obj.visibility) == Visibility.FRIENDS
    if not marked:
        return Level.NONE
    level = levels.get(obj.person.user_id, Level.NONE)
    if isinstance(obj, Event) and level < Level.DETAILS:
        return Level.NONE
    return level


def with_levels(user, items):
    """Attach `.level` to each stay or event, for templates and serializers.
    Returns a list."""
    levels = followed_levels(user)
    items = list(items)
    for item in items:
        item.level = level_for(user, item, levels)
    return items

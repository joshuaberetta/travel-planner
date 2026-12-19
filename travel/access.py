"""Who may see and edit what. Every view should go through these helpers.

Rules (private by default):
- You see and edit your own Person, and the contacts you own.
- You see another user's stays and events only if they marked them
  "friends" and they share with you (a Share row from them to you).
- An event inside a stay is visible when its stay is.
"""

from django.db.models import Q, QuerySet

from .models import Event, Person, Stay, Visibility


def editable_people(user) -> QuerySet[Person]:
    if not user.is_authenticated:
        return Person.objects.none()
    return Person.objects.filter(Q(user=user) | Q(owner=user))


def _sharing_owner_ids(user):
    return user.shares_received.values_list("owner_id", flat=True)


def visible_stays(user) -> QuerySet[Stay]:
    if not user.is_authenticated:
        return Stay.objects.none()
    return Stay.objects.filter(
        Q(person__user=user)
        | Q(person__owner=user)
        | Q(
            visibility=Visibility.FRIENDS,
            person__user_id__in=_sharing_owner_ids(user),
        )
    ).select_related("person", "place")


def visible_events(user) -> QuerySet[Event]:
    if not user.is_authenticated:
        return Event.objects.none()
    owners = _sharing_owner_ids(user)
    return Event.objects.filter(
        Q(person__user=user)
        | Q(person__owner=user)
        | Q(
            stay__isnull=False,
            stay__visibility=Visibility.FRIENDS,
            person__user_id__in=owners,
        )
        | Q(
            stay__isnull=True,
            visibility=Visibility.FRIENDS,
            person__user_id__in=owners,
        )
    ).select_related("person", "place", "stay__place")


def visible_people(user) -> QuerySet[Person]:
    """People whose name may appear in filters: yourself, your contacts, and
    users who share with you."""
    if not user.is_authenticated:
        return Person.objects.none()
    return Person.objects.filter(
        Q(user=user) | Q(owner=user) | Q(user_id__in=_sharing_owner_ids(user))
    )


def can_edit(user, obj) -> bool:
    person = obj if isinstance(obj, Person) else obj.person
    return user.is_authenticated and (person.user_id == user.id or person.owner_id == user.id)

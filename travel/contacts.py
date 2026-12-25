"""Contacts: people whose plans and details you keep yourself (Person with an
owner). Their stays count for your overlaps like anyone else's, and are never
shown to anyone but you.

A contact can be linked to an account: when someone you invited signs up, or
to someone you already follow. Linking changes nothing about who sees what.
The contact stays yours alone, with everything on it: the stays you noted
("they told me they'd be in Spain until the 4th"), where they are based, and
your notes. The account's person is never shown any of it, or that it exists.
What they enter themselves reaches you through following, at the level they
choose, as for anyone.

Giving them a copy of the plans you kept is a separate step you choose:
share_plans() offers dates, places and titles to their account, where each
waits for them to keep or discard. Never your notes.
"""

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from . import access, wall
from .models import Event, Person, Stay, Visibility

STAY_FIELDS = ("title", "start_date", "end_date", "date_precision", "category", "status")
EVENT_FIELDS = ("title", "start_date", "end_date", "date_precision", "category", "link")


class LinkError(Exception):
    pass


def _copy(obj, fields, **extra):
    return {f: getattr(obj, f) for f in fields} | extra


def link(contact: Person, user) -> None:
    """Mark a contact as the owner's private record of this account."""
    if contact.owner_id is None:
        raise LinkError(_("Only a contact can be linked."))
    if user.pk == contact.owner_id:
        raise LinkError(_("That is your own account."))
    if not wall.same_side(contact.owner, user):
        raise LinkError(_("No such account."))
    taken = Person.objects.filter(owner=contact.owner, linked_user=user).exclude(pk=contact.pk)
    if taken.exists():
        raise LinkError(_("Another contact of yours is already linked to that account."))
    contact.linked_user = user
    contact.save(update_fields=["linked_user"])


def link_to_followed(contact: Person, person: Person) -> None:
    """Link to someone the owner already follows."""
    if person.user_id is None or person.user_id not in access.followed_levels(contact.owner):
        raise LinkError(_("Link a contact to someone you follow."))
    link(contact, person.user)


def unlink(contact: Person) -> None:
    contact.linked_user = None
    contact.save(update_fields=["linked_user"])


def linkable(owner) -> list[Person]:
    """Followed people not yet linked to one of the owner's contacts."""
    taken = set(
        Person.objects.filter(owner=owner, linked_user__isnull=False).values_list(
            "linked_user_id", flat=True
        )
    )
    followed = Person.objects.filter(user_id__in=list(access.followed_levels(owner)))
    return [p for p in followed.order_by("name") if p.user_id not in taken]


MOST_COPIED = 60  # stays and events in one copy


@transaction.atomic
def share_plans(contact: Person) -> int:
    """Offer the linked account a copy of the plans kept for them: dates,
    places and titles. Nothing goes into their plan by itself: each stay and
    event waits among their items to review, named as coming from this
    person, and they keep or discard it. Returns the number of stays
    offered. Once only, so a second press makes no second copy."""
    from . import drafts, notify

    user = contact.linked_user
    if user is None:
        raise LinkError(_("Link this contact to an account first."))
    if contact.plans_shared_at:
        raise LinkError(_("You already gave them a copy."))
    if not wall.same_side(contact.owner, user):
        raise LinkError(_("No such account."))
    stays = list(Stay.objects.filter(person=contact).select_related("place")[:MOST_COPIED])
    events = list(
        Event.objects.filter(person=contact).select_related("place")[: MOST_COPIED - len(stays)]
    )
    source = _("From %(name)s") % {"name": notify.display_name(contact.owner)}

    def data(item, fields):
        out = {f: getattr(item, f) for f in fields}
        for key in ("start_date", "end_date"):
            out[key] = out[key].isoformat() if out[key] else ""
        if item.place_id:
            out["place_id"] = item.place_id
        return out | {"visibility": Visibility.PRIVATE}

    for stay in stays:
        drafts.propose(
            user, "stay", data(stay, STAY_FIELDS), str(stay.place), source, channel="friend"
        )
    for event in events:
        # Without its link: an address from someone else isn't put on their plan.
        fields = [f for f in EVENT_FIELDS if f != "link"]
        label = str(event.place) if event.place_id else ""
        drafts.propose(user, "event", data(event, fields), label, source, channel="friend")
    contact.plans_shared_at = timezone.now()
    contact.save(update_fields=["plans_shared_at"])
    return len(stays)

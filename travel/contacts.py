"""Contacts: people whose plans and details you keep yourself (Person with an
owner). Their stays count for your overlaps like anyone else's, and are never
shown to anyone but you.

A contact can be linked to an account: when someone you invited signs up, or
to someone you already follow. Linking shows them nothing that wasn't meant for
the people on it: your stays and events set to that, with this contact on them,
open to the account if it follows you (travel.access). Nothing else changes.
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
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import override

from . import access, language, wall
from .models import ContactOffer, Event, Follow, Person, Stay, Trip, Visibility
from .models_group import TripMember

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
    _save_link(contact)


def link_to_followed(contact: Person, person: Person) -> None:
    """Link to someone the owner already follows."""
    if person.user_id is None or person.user_id not in access.followed_levels(contact.owner):
        raise LinkError(_("Link a contact to someone you follow."))
    link(contact, person.user)


def unlink(contact: Person) -> None:
    contact.linked_user = None
    _save_link(contact)


def _save_link(contact: Person) -> None:
    from . import signals  # here: it imports the invitations, which import this

    contact.save(update_fields=["linked_user"])
    # What is for the people on it may open or close with the link, and overlaps with it.
    signals.resync_for(contact.owner.person)


def naming(contact: Person) -> tuple[list[Stay], list[Event]]:
    """The owner's own stays and events, now or to come, with this contact (or
    the account it is linked to) on them. Events in a stay go with the stay."""
    on_it = Q(companions=contact)
    if contact.linked_user_id:
        on_it |= Q(companions__user=contact.linked_user_id)
    ahead = {"person__user": contact.owner_id, "end_date__gte": timezone.localdate()}
    stays = Stay.objects.filter(on_it, **ahead).distinct().select_related("place", "person")
    events = Event.objects.filter(on_it, stay=None, **ahead).distinct()
    return (
        list(stays.order_by("start_date", "pk")),
        list(events.select_related("place", "person").order_by("start_date", "pk")),
    )


def opens_to(contact: Person, person: Person) -> int:
    """How many stays and events open to this person the moment the contact is
    linked to them: those for the people on it, with the contact on them. None
    for someone who doesn't follow the owner."""
    user = person.user
    if (
        user is None
        or not Follow.objects.filter(
            follower=user, followed=contact.owner_id, status=Follow.Status.APPROVED
        ).exists()
    ):
        return 0
    meant = {"person__user": contact.owner_id, "visibility": Visibility.PEOPLE}
    return sum(
        model.objects.filter(companions=contact, **meant)
        .exclude(pk__in=model.objects.filter(companions=person))
        .distinct()
        .count()
        for model in (Stay, Event)
    )


def unshown(contact: Person, item) -> bool:
    """Whether an item can be opened to the people on it with nobody losing
    sight of it: it is private, and no level set for a group shows it."""
    if item.visibility != Visibility.PRIVATE:
        return False
    return not set(access.viewers(item)) - {contact.linked_user_id}


def follow_of(contact: Person) -> Follow | None:
    """The linked account's approved follow of the contact's owner, if any."""
    return Follow.objects.filter(
        follower=contact.linked_user_id, followed=contact.owner_id, status=Follow.Status.APPROVED
    ).first()


def trips_to_offer(contact: Person) -> list[Trip]:
    """Pots and group trips the owner runs and may invite this account to."""
    from . import group

    if contact.linked_user_id is None:
        return []
    organised = Trip.objects.filter(
        shared=True,
        members__user=contact.owner_id,
        members__role__in=group.RUNS,
        members__status=TripMember.Status.JOINED,
    ).distinct()
    return [
        t
        for t in organised.order_by("title", "pk")
        if group.invitable(contact.owner, t).filter(pk=contact.linked_user_id).exists()
    ]


@transaction.atomic
def share_with(contact: Person, *, stays=(), events=(), level="", trip=None, copy=False) -> dict:
    """What the owner ticked on the page after linking, all or nothing. Each
    stay and event becomes one that only the people on it see; one that is
    already shown to others is left alone. `stays` and `events` are ids."""
    from . import following, group, services

    if contact.linked_user_id is None:
        raise LinkError(_("Link this contact to an account first."))
    owner, done = contact.owner, {"shared": 0, "invited": "", "copied": None, "level": ""}
    for items, chosen, save in zip(
        naming(contact), (stays, events), (services.save_stay, services.save_event), strict=True
    ):
        for item in items:
            if item.pk in chosen and unshown(contact, item):
                save(owner, {"visibility": Visibility.PEOPLE}, item)
                done["shared"] += 1
    follow = follow_of(contact)
    if level and follow and level != follow.level:
        following.set_level(owner, follow.pk, level)
        done["level"] = level
    if copy:
        done["copied"] = share_plans(contact)
    if trip is not None:  # last: this one sends an email
        group.invite_user(owner, trip, contact.linked_user)
        done["invited"] = trip.title
    return done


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


def offered(contact: Person) -> int:
    """How many of the plans kept for a contact its account was offered a copy of."""
    if contact.linked_user_id is None:
        return 0
    return ContactOffer.objects.filter(contact=contact, user=contact.linked_user_id).count()


def to_offer(contact: Person) -> tuple[list[Stay], list[Event]]:
    """The stays and events kept for a contact that its account hasn't been
    offered a copy of. One noted since counts, and so does all of it after the
    contact was linked to another account. Without an account, everything."""
    given = ContactOffer.objects.filter(contact=contact, user=contact.linked_user_id)
    stays = Stay.objects.filter(person=contact).exclude(
        pk__in=given.filter(stay__isnull=False).values("stay")
    )
    events = Event.objects.filter(person=contact, only_me=False).exclude(
        pk__in=given.filter(event__isnull=False).values("event")
    )
    return list(stays.select_related("place")), list(events.select_related("place"))


@transaction.atomic
def share_plans(contact: Person) -> int:
    """Offer the linked account a copy of the plans kept for them: dates,
    places and titles. Nothing goes into their plan by itself: each stay and
    event waits among their items to review, named as coming from this
    person, and they keep or discard it. Returns how many were offered. Each
    goes to one account once, so a second press makes no second copy."""
    from . import drafts, notify

    user = contact.linked_user
    if user is None:
        raise LinkError(_("Link this contact to an account first."))
    if not wall.same_side(contact.owner, user):
        raise LinkError(_("No such account."))
    # Two presses at once: the second waits, and then finds nothing left.
    Person.objects.select_for_update().get(pk=contact.pk)
    stays, events = to_offer(contact)
    if not stays and not events and offered(contact):
        raise LinkError(_("You already gave them a copy."))
    stays = stays[:MOST_COPIED]
    events = events[: MOST_COPIED - len(stays)]
    source = notify.display_name(contact.owner)  # a name: the page says "From" in its own words

    def data(item, fields):
        out = {f: getattr(item, f) for f in fields}
        for key in ("start_date", "end_date"):
            out[key] = out[key].isoformat() if out[key] else ""
        if item.place_id:
            out["place_id"] = item.place_id
        return out | {"visibility": Visibility.PRIVATE}

    # What the draft says of itself is kept with it: in the language of who reads it.
    with override(language.of(user)):
        for stay in stays:
            drafts.propose(
                user, "stay", data(stay, STAY_FIELDS), str(stay.place), source, channel="contact"
            )
        for event in events:
            # Without its link: an address from someone else isn't put on their plan.
            fields = [f for f in EVENT_FIELDS if f != "link"]
            label = str(event.place) if event.place_id else ""
            drafts.propose(user, "event", data(event, fields), label, source, channel="contact")
    ContactOffer.objects.bulk_create(
        [ContactOffer(contact=contact, user=user, stay=s) for s in stays]
        + [ContactOffer(contact=contact, user=user, event=e) for e in events]
    )
    contact.plans_shared_at = timezone.now()
    contact.save(update_fields=["plans_shared_at"])
    return len(stays) + len(events)

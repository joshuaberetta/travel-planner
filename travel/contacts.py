"""Contacts: people without an account whose plans you keep yourself
(Person with an owner). Their stays count for your overlaps like anyone
else's, and are never shown to anyone but you.

When you invite a contact and they sign up, hand_over() gives them a copy of
the plans you kept for them (dates, places, titles; not your notes), so their
timeline starts filled in, then links your records to their account: stays
that list them as a companion, your notes on them, shared expenses. The
contact itself goes. You see their plans again once they approve your
follow request, at the level they choose.
"""

from django.db import transaction

from .models import Event, Expense, KnownPerson, Person, Stay, Visibility

STAY_FIELDS = ("title", "start_date", "end_date", "date_precision", "category", "status")
EVENT_FIELDS = ("title", "start_date", "end_date", "date_precision", "category", "link")


def _copy(obj, fields, **extra):
    return {f: getattr(obj, f) for f in fields} | extra


@transaction.atomic
def hand_over(contact: Person, user) -> int:
    """Give a contact's plans to the account they signed up with. Returns the
    number of stays copied."""
    person = user.person
    copied = {}
    for stay in Stay.objects.filter(person=contact).select_related("place"):
        copied[stay.pk] = Stay.objects.create(
            person=person,
            place=stay.place,
            visibility=Visibility.PRIVATE,
            **_copy(stay, STAY_FIELDS),
        )
    for event in Event.objects.filter(person=contact):
        Event.objects.create(
            person=person,
            stay=copied.get(event.stay_id),
            place=event.place,
            visibility=Visibility.PRIVATE,
            **_copy(event, EVENT_FIELDS),
        )
    for stay in Stay.objects.filter(companions=contact):
        stay.companions.remove(contact)
        stay.companions.add(person)
    owner_known = KnownPerson.objects.filter(owner=contact.owner, person=contact)
    if KnownPerson.objects.filter(owner=contact.owner, person=person).exists():
        owner_known.delete()
    else:
        owner_known.update(person=person)
    Expense.objects.filter(paid_by=contact).update(paid_by=person)
    for field in ("split_with", "settled_with"):
        for expense in Expense.objects.filter(**{field: contact}):
            getattr(expense, field).remove(contact)
            getattr(expense, field).add(person)
    contact.delete()
    return len(copied)

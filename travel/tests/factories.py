from datetime import date

from django.contrib.auth import get_user_model
from django.utils import timezone

from travel.models import Follow, Person, Place, Stay


def make_user(username, password="pw-12345-test"):
    return get_user_model().objects.create_user(username=username, password=password)


def make_place(name="Brussels", lat=50.85, lng=4.35, country="BE"):
    return Place.objects.create(name=name, city=name, country=country, lat=lat, lng=lng)


def make_stay(person, place=None, start=date(2027, 1, 15), end=date(2027, 1, 22), **kw):
    return Stay.objects.create(
        person=person, place=place or make_place(), start_date=start, end_date=end, **kw
    )


def make_contact(owner, name="Liam"):
    return Person.objects.create(owner=owner, name=name)


def follow(follower, followed, level="details", approved=True):
    return Follow.objects.create(
        follower=follower,
        followed=followed,
        level=level,
        status=Follow.Status.APPROVED if approved else Follow.Status.REQUESTED,
        approved_at=timezone.now() if approved else None,
    )


def share(owner, viewer, level="details"):
    """`owner` lets `viewer` see their plans (viewer follows owner, approved)."""
    return follow(viewer, owner, level)

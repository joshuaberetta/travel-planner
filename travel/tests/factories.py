from datetime import date

from django.contrib.auth import get_user_model
from django.utils import timezone

from travel import switches
from travel.models import Follow, Person, Place, Stay


def make_user(username, password="pw-12345-test"):
    return get_user_model().objects.create_user(username=username, password=password)


def invite_to(user, *keys):
    """Open features that are by invitation (travel/switches.py)."""
    user.profile.invited = sorted({*user.profile.invited, *keys})
    user.profile.save(update_fields=["invited"])


def full_menu(user):
    """Everything in the menu, as accounts from before the switches have it."""
    user.profile.menu = dict.fromkeys(switches.CHOICES, True)
    user.profile.save(update_fields=["menu"])


def make_place(name="Brussels", lat=50.85, lng=4.35, country="BE"):
    return Place.objects.create(name=name, city=name, country=country, lat=lat, lng=lng)


def make_stay(person, place=None, start=date(2027, 1, 15), end=date(2027, 1, 22), **kw):
    return Stay.objects.create(
        person=person, place=place or make_place(), start_date=start, end_date=end, **kw
    )


def make_contact(owner, name="Lian"):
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


# --- Group trips (travel/group.py) -------------------------------------------


def make_group_trip(owner, title="Morocco", members=(), viewers=()):
    """A group trip organised by `owner`, with `members` and `viewers` joined."""
    from travel.models import Trip
    from travel.models_group import TripMember

    trip = Trip.objects.create(owner=owner, title=title, shared=True)
    now = timezone.now()
    rows = (
        [(owner, "organiser")] + [(u, "member") for u in members] + [(u, "viewer") for u in viewers]
    )
    for user, role in rows:
        TripMember.objects.create(
            trip=trip, user=user, role=role, status="joined", joined_at=now, invited_by=owner
        )
    return trip


def make_stop(trip, place=None, start=date(2027, 3, 6), end=date(2027, 3, 10), **kw):
    from travel.models_group import TripStop

    kw.setdefault("position", trip.stops.count())
    return TripStop.objects.create(
        trip=trip, place=place or make_place(), start_date=start, end_date=end, **kw
    )


def make_booking(owner, trip=None, kind="flight", **kw):
    from travel.models import Booking

    kw.setdefault("starts_at", timezone.now() + timezone.timedelta(days=40))
    kw.setdefault("start_tz", "UTC")
    return Booking.objects.create(owner=owner, trip=trip, kind=kind, **kw)

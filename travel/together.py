"""Travelled together: the places someone has been with other people.

Nothing is stored for this. It follows from what is already there:

- a group trip they are on: each stop that has started, with the others
  going to it;
- one of their own confirmed stays that has started, with its companions;
- someone else's stay that names them as a companion, if they may see who
  that person was with (Details level or above).

Only the person themselves sees the result: it is about their own travels.
"""

from django.utils import timezone

from . import access, countries, group
from .models import Status, Stay
from .models_group import TripMember, TripStop


def _who(person) -> dict:
    """A person as a key and a face. Users are keyed by account, so the same
    friend counts once whether they came from a trip or a stay."""
    user = person.user if person.user_id else None
    return {
        "key": f"u{person.user_id}" if user else f"p{person.pk}",
        "name": person.name,
        "colour": person.colour,
        "username": user.username if user else None,
    }


def _times(user, today):
    """(place, year, what it was, the people there) for each time together."""
    me = user.person
    own = (
        Stay.objects.filter(person=me, status=Status.CONFIRMED, start_date__lte=today)
        .exclude(companions=None)
        .select_related("place")
        .prefetch_related("companions__user")
    )
    for stay in own:
        yield stay.place, stay.start_date.year, stay.label, list(stay.companions.all())

    theirs = access.with_levels(
        user,
        access.visible_stays(user)
        .filter(
            pk__in=access.with_me(user).values("pk"),
            status=Status.CONFIRMED,
            start_date__lte=today,
        )
        .exclude(person=me)
        .select_related("person__user")
        .prefetch_related("companions__user"),
    )
    for stay in theirs:
        if stay.level < access.Level.DETAILS:
            continue
        others = [stay.person] + [c for c in access.along(user, stay) if c.pk != me.pk]
        yield stay.place, stay.start_date.year, stay.place.city or stay.place.name, others

    mine = TripMember.objects.filter(
        user=user, status=TripMember.Status.JOINED, trip__shared=True
    ).exclude(role=TripMember.Role.VIEWER)
    stops = (
        TripStop.objects.filter(trip__in=mine.values("trip"), start_date__lte=today)
        .select_related("trip", "place")
        .prefetch_related("people")
    )
    members: dict[int, list] = {}
    for stop in stops:
        if stop.trip_id not in members:
            members[stop.trip_id] = list(group.participants(stop.trip))
        going = group.going(stop, members[stop.trip_id])
        if not any(m.user_id == user.pk for m in going):
            continue
        others = [m.user.person for m in going if m.user_id and m.user_id != user.pk]
        yield stop.place, stop.start_date.year, stop.trip.title, others


def together(user, today=None) -> dict:
    """Places been with others, and the people, each with how much."""
    today = today or timezone.localdate()
    places: dict[tuple, dict] = {}
    people: dict[str, dict] = {}
    for place, year, label, others in _times(user, today):
        if not others:
            continue
        name = place.city or place.name
        row = places.setdefault(
            (name.casefold(), place.country),
            {
                "name": name,
                "country": place.country,
                "lat": place.lat,
                "lng": place.lng,
                "people": [],
                "times": [],
            },
        )
        when = {"year": year, "label": label}
        if when not in row["times"]:
            row["times"].append(when)
        for person in others:
            who = _who(person)
            people.setdefault(who["key"], {**who, "places": set(), "countries": set()})
            people[who["key"]]["places"].add((name.casefold(), place.country))
            if place.country:
                people[who["key"]]["countries"].add(place.country)
            if who["key"] not in row["people"]:
                row["people"].append(who["key"])
    rows = sorted(places.values(), key=lambda r: (countries.sort_key(r["country"]), r["name"]))
    for row in rows:
        row["times"].sort(key=lambda t: (-t["year"], t["label"]))
    return {
        "places": rows,
        "people": sorted(
            (
                {
                    **p,
                    "places": len(p["places"]),
                    "countries": len(p["countries"]),
                    "codes": sorted(p["countries"]),
                }
                for p in people.values()
            ),
            key=lambda p: (-p["places"], p["name"]),
        ),
        "countries": sorted({r["country"] for r in rows if r["country"]}),
    }

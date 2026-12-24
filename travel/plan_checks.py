"""Problems in someone's own plan: likely duplicates and clashing stays.

Assistants are the main way plans get written, so a second copy of a stay, or
two stays that can't both happen, should be said out loud rather than saved
quietly. Rules, kept simple:

- Two stays overlap when they share a night. Sharing only a travel day (one
  ends the day the other starts) is not an overlap.
- A likely duplicate: same person, overlapping, and the same place or within
  DUPLICATE_KM of it (a country-level place matches any place in that country).
- A clash: same person, overlapping, different places, unless the longer one
  is a base (BASE_NIGHTS or more) the shorter one fits inside: a weekend away
  from a base is normal.
"""

from datetime import date

from django.db.models import Q

from .geo import distance_km
from .models import Stay

DUPLICATE_KM = 50
BASE_NIGHTS = 21


def _shared_nights(a, b) -> int:
    start = max(a.start_date, b.start_date)
    end = min(a.end_date, b.end_date)
    return (end - start).days


def _country_level(place) -> bool:
    return not place.city and bool(place.country)


def same_place(a, b) -> bool:
    if a.pk == b.pk:
        return True
    if _country_level(a) or _country_level(b):
        return bool(a.country) and a.country == b.country
    return distance_km(a, b) <= DUPLICATE_KM


def _fits_in_base(a, b) -> bool:
    outer, inner = (a, b) if a.nights >= b.nights else (b, a)
    return (
        outer.nights >= BASE_NIGHTS
        and outer.start_date <= inner.start_date
        and inner.end_date <= outer.end_date
    )


def _row(stay) -> dict:
    return {
        "id": stay.pk,
        "title": stay.label,
        "place": stay.place.name,
        "start": stay.start_date.isoformat(),
        "end": stay.end_date.isoformat(),
        "status": stay.status,
    }


def compare(a, b) -> dict | None:
    """The problem between two stays of the same person, or None."""
    nights = _shared_nights(a, b)
    if nights <= 0:
        return None
    if same_place(a.place, b.place):
        kind = "possible_duplicate"
        hint = (
            "Same place and overlapping dates: probably the same stay twice. "
            "Keep one (update it) and delete the other, after asking the user."
        )
    elif _fits_in_base(a, b):
        return None
    else:
        kind = "clash"
        hint = (
            f"Both stays cover {nights} night(s) in different places. Ask the "
            "user which one holds, or shorten one."
        )
    return {"kind": kind, "shared_nights": nights, "stays": [_row(a), _row(b)], "hint": hint}


def _own_stays(person, start: date | None = None, end: date | None = None):
    # Their own, and the ones they are a companion on: a joint stay is theirs too.
    stays = (
        Stay.objects.filter(Q(person=person) | Q(companions=person))
        .distinct()
        .select_related("place")
    )
    if start:
        stays = stays.filter(end_date__gte=start)
    if end:
        stays = stays.filter(start_date__lte=end)
    return list(stays.order_by("start_date", "pk"))


def issues(person, start: date | None = None, end: date | None = None) -> list[dict]:
    """Every duplicate and clash among one person's stays, in date order."""
    stays = _own_stays(person, start, end)
    found = []
    for i, a in enumerate(stays):
        for b in stays[i + 1 :]:
            if b.start_date >= a.end_date:
                break  # sorted by start: nothing later can share a night with a
            problem = compare(a, b)
            if problem:
                found.append(problem)
    return found


def issues_for_stay(stay) -> list[dict]:
    """Problems between one stay and the person's other stays."""
    others = (
        Stay.objects.filter(Q(person_id=stay.person_id) | Q(companions=stay.person_id))
        .filter(start_date__lt=stay.end_date, end_date__gt=stay.start_date)
        .distinct()
        .select_related("place")
    )
    if stay.pk:
        others = others.exclude(pk=stay.pk)
    return [p for p in (compare(stay, o) for o in others) if p]

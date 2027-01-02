"""Overlap engine: when the viewer and someone they follow (or one of their
contacts) are in the same place at the same time, or nearly.

Only stays the viewer may see at Location level or above take part, so an
overlap never reveals more than the follow level allows. The other person
gets their own results from what *they* may see of the viewer.

Kinds (see Overlap.Kind):
- overlap: within the viewer's radius (default 50 km), dates overlap.
- near_dates: within the radius, the stays miss each other by 1-3 days.
- nearby: further than the radius but within NEARBY_KM, dates overlap.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from . import access
from .geo import distance_km
from .models import DatePrecision, Overlap, Status, Stay, Visibility

NEAR_MISS_DAYS = 3
NEARBY_KM = 150


def _linked_on(stay, other) -> bool:
    """Whether the other stay's person is on this one through its owner's
    contact linked to their account. Their name there is private to the owner,
    so this counts only where they may read who is on the stay."""
    level = getattr(stay, "level", access.Level.OWNER)
    if level < access.Level.DETAILS and stay.visibility != Visibility.PEOPLE:
        return False
    owner, user = stay.person.user_id, other.person.user_id
    return bool(owner and user) and any(
        c.linked_user_id == user and c.owner_id == owner for c in stay.companions.all()
    )


@dataclass(frozen=True)
class Found:
    my_stay: Stay
    their_stay: Stay
    kind: str
    start_date: date
    end_date: date
    distance_km: int
    possible: bool
    together: bool

    @property
    def key(self):
        return (self.my_stay.pk, self.their_stay.pk)

    @property
    def days(self) -> int:
        """Days in the overlap window (inclusive), or days apart for near misses."""
        if self.kind == Overlap.Kind.NEAR_DATES:
            return (self.end_date - self.start_date).days
        return (self.end_date - self.start_date).days + 1


def _is_rough(stay) -> bool:
    return stay.status != Status.CONFIRMED or stay.date_precision != DatePrecision.EXACT


def _radius(viewer) -> int:
    profile = getattr(viewer, "profile", None)
    return profile.overlap_radius_km if profile else 50


def compare(mine, theirs, radius_km: int) -> Found | None:
    """The overlap between two stays, or None."""
    km = distance_km(mine.place, theirs.place)
    start = max(mine.start_date, theirs.start_date)
    end = min(mine.end_date, theirs.end_date)
    if start <= end:
        if km <= radius_km:
            kind = Overlap.Kind.OVERLAP
        elif km <= NEARBY_KM:
            kind = Overlap.Kind.NEARBY
        else:
            return None
    else:
        # No shared day: `end` < `start`, and the gap runs from `end` to `start`.
        if km > radius_km or (start - end).days > NEAR_MISS_DAYS:
            return None
        kind = Overlap.Kind.NEAR_DATES
        start, end = end, start
    together = (
        _linked_on(mine, theirs)
        or _linked_on(theirs, mine)
        or theirs.person_id in {c.pk for c in mine.companions.all()}
        or mine.person_id in {c.pk for c in theirs.companions.all()}
        # Both are their owner's part of the same stop of a group trip.
        or (mine.trip_stop_id is not None and mine.trip_stop_id == theirs.trip_stop_id)
    )
    return Found(
        my_stay=mine,
        their_stay=theirs,
        kind=kind,
        start_date=start,
        end_date=end,
        distance_km=round(km),
        possible=_is_rough(mine) or _is_rough(theirs),
        together=together,
    )


# Under this, two places read as one: the same town, or its next-door suburb.
SAME_PLACE_KM = 15


def kind_text(overlap) -> str:
    """The overlap's kind in words. Within the viewer's "same place" reach but
    a drive apart, it is "close by", not "same place"."""
    km = overlap.distance_km
    if km is not None and km > SAME_PLACE_KM:
        if overlap.kind == Overlap.Kind.OVERLAP:
            return _("Close by, same time")
        if overlap.kind == Overlap.Kind.NEAR_DATES:
            return _("Close by, a few days apart")
    return overlap.get_kind_display()


def find_overlaps(viewer, today: date | None = None) -> list[Found]:
    """Overlaps between the viewer's own stays and the stays they may see
    (Location level or above) of people they follow, or of their own
    contacts (people without an account whose plans they keep), from today on."""
    if not viewer.is_authenticated:
        return []
    today = today or timezone.localdate()
    since = today - timedelta(days=NEAR_MISS_DAYS)
    radius = _radius(viewer)
    g = access.grants(viewer)
    base = Stay.objects.select_related("place", "person").prefetch_related("companions")
    mine = list(base.filter(person__user=viewer, end_date__gte=today))
    theirs = [
        s
        for s in access.with_levels(
            viewer,
            access.visible_stays(viewer, g)
            .filter(
                Q(person__user_id__in=list(g.follows)) | Q(person__owner=viewer),
                end_date__gte=since,
            )
            .prefetch_related("companions"),
            g,
        )
        if s.level >= access.Level.LOCATION
    ]
    found = []
    window = timedelta(days=NEAR_MISS_DAYS)
    for m in mine:
        for t in theirs:
            if t.start_date > m.end_date + window or t.end_date < m.start_date - window:
                continue
            hit = compare(m, t, radius)
            if hit is not None:
                found.append(hit)
    found = _one_per_person(found)
    found.sort(key=lambda f: (f.start_date, f.their_stay.person.name))
    return found


def _one_per_person(found: list[Found]) -> list[Found]:
    """A contact can be the viewer's private record of someone they follow.
    When a stay noted there and that person's own stay both cross the same
    stay of the viewer's on the same days, it is one meeting: theirs is kept,
    as the one they entered themselves."""
    own = {}  # (my stay, their account) -> the spans of their own stays
    for f in found:
        person = f.their_stay.person
        if person.user_id:
            own.setdefault((f.my_stay.pk, person.user_id), []).append(f.their_stay)
    kept = []
    for f in found:
        person = f.their_stay.person
        noted = f.their_stay
        same = own.get((f.my_stay.pk, person.linked_user_id), []) if person.owner_id else []
        if any(s.start_date <= noted.end_date and s.end_date >= noted.start_date for s in same):
            continue
        kept.append(f)
    return kept


_MATERIAL = ("kind", "start_date", "end_date", "possible")


@transaction.atomic
def sync(viewer, today: date | None = None) -> tuple[list[Overlap], list[Overlap]]:
    """Store the viewer's current overlaps. Returns (new, changed): rows found
    for the first time, and rows whose kind, window or certainty changed
    (their notified_at is cleared so they are announced again). Rows that no
    longer apply are deleted."""
    now = timezone.now()
    found = {f.key: f for f in find_overlaps(viewer, today)}
    existing = {(o.my_stay_id, o.their_stay_id): o for o in Overlap.objects.filter(viewer=viewer)}
    Overlap.objects.filter(pk__in=[o.pk for k, o in existing.items() if k not in found]).delete()
    new, changed = [], []
    for key, f in found.items():
        fields = {
            "kind": f.kind,
            "start_date": f.start_date,
            "end_date": f.end_date,
            "distance_km": f.distance_km,
            "possible": f.possible,
            "together": f.together,
        }
        row = existing.get(key)
        if row is None:
            new.append(
                Overlap.objects.create(
                    viewer=viewer, my_stay=f.my_stay, their_stay=f.their_stay, changed=now, **fields
                )
            )
            continue
        material = any(getattr(row, name) != fields[name] for name in _MATERIAL)
        # Opening the page runs this: write only what is different.
        differs = any(getattr(row, name) != value for name, value in fields.items())
        for name, value in fields.items():
            setattr(row, name, value)
        if material:
            row.changed = now
            row.notified_at = None
            changed.append(row)
        if differs or material:
            row.save()
    return new, changed


def current(viewer, today: date | None = None) -> list[Overlap]:
    """The viewer's overlaps as sync() would leave them, soonest first, with
    nothing stored: for a reader that has to leave everything as it was."""
    now = timezone.now()
    existing = {(o.my_stay_id, o.their_stay_id): o for o in Overlap.objects.filter(viewer=viewer)}
    rows = []
    for key, f in {f.key: f for f in find_overlaps(viewer, today)}.items():
        row = Overlap(
            viewer=viewer,
            my_stay=f.my_stay,
            their_stay=f.their_stay,
            kind=f.kind,
            start_date=f.start_date,
            end_date=f.end_date,
            distance_km=f.distance_km,
            possible=f.possible,
            together=f.together,
            changed=now,
        )
        old = existing.get(key)
        if old and all(getattr(old, name) == getattr(row, name) for name in _MATERIAL):
            row.changed = old.changed
        rows.append(row)
    return sorted(rows, key=lambda o: o.start_date)


def highlighted_stay_ids(viewer) -> set[int]:
    """Stays (both sides) in the viewer's stored overlaps, leaving out trips
    taken together and people who are only nearby. Used to highlight the
    timeline and map, and by the "only overlaps" filter."""
    if not viewer.is_authenticated:
        return set()
    ids = set()
    # "Nearby" is up to NEARBY_KM away: worth listing, but not "here".
    here = Overlap.objects.filter(viewer=viewer, together=False).exclude(kind=Overlap.Kind.NEARBY)
    for mine, theirs in here.values_list("my_stay_id", "their_stay_id"):
        ids.update((mine, theirs))
    return ids


def new_count(viewer) -> int:
    """Overlaps found or changed since the viewer last opened the overlaps page."""
    qs = Overlap.objects.filter(viewer=viewer, together=False)
    seen = getattr(getattr(viewer, "profile", None), "overlaps_seen_at", None)
    return qs.filter(changed__gt=seen).count() if seen else qs.count()

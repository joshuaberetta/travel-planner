"""Trips (D1): a private grouping of the user's own stays into one journey.

Only the owner ever sees a trip. Followers keep seeing each stay at their
level; nothing about the trip (its title, notes or which stays are in it)
reaches them. A trip's dates come from its stays, so there is nothing to
keep in step. Linking a stay goes through `services.save_stay`, so it is in
the audit log like any other change.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from . import access, services
from .models import Booking, Event, Stay, Trip


@dataclass
class Leg:
    stay: Stay
    events: list
    gap_before: int = 0  # free days between the previous stay's end and this start
    overlap_before: bool = False


@dataclass
class Summary:
    trip: Trip
    legs: list = field(default_factory=list)
    loose_events: list = field(default_factory=list)  # events on their own, not in a stay
    start: date | None = None
    end: date | None = None
    nights: int = 0
    approximate: bool = False
    places: list = field(default_factory=list)
    countries: list = field(default_factory=list)

    @property
    def is_past(self) -> bool:
        return self.end is not None and self.end < timezone.localdate()


def get_trip(user, pk) -> Trip:
    if not user.is_authenticated:
        raise services.NotFound(_("No such trip."))
    trip = Trip.objects.filter(owner=user, pot=False, **services.by_ref(pk)).first()
    if trip is None:
        raise services.NotFound(_("No such trip."))
    return trip


def _stays(user, trips):
    return (
        Stay.objects.filter(trip__in=trips, person__in=access.editable_people(user))
        .select_related("place", "person", "trip")
        .prefetch_related("events")
        .order_by("start_date", "end_date", "pk")
    )


def summarise(trip: Trip, stays, loose_events=()) -> Summary:
    summary = Summary(trip=trip, loose_events=list(loose_events))
    previous = None
    for stay in stays:
        leg = Leg(stay=stay, events=list(stay.events.all()))
        if previous is not None:
            leg.gap_before = max((stay.start_date - previous.end_date).days, 0)
            leg.overlap_before = stay.start_date < previous.end_date
        summary.legs.append(leg)
        previous = stay if previous is None or stay.end_date > previous.end_date else previous
    if summary.legs:
        stays = [leg.stay for leg in summary.legs]
        summary.start = min(s.start_date for s in stays)
        summary.end = max(s.end_date for s in stays)
        # Nights away, counting overlapping stays once (a base with side trips).
        nights = set()
        for s in stays:
            nights.update(s.start_date + timedelta(days=i) for i in range(s.nights))
        summary.nights = len(nights)
        summary.approximate = any(s.dates_are_approximate for s in stays)
        for s in stays:
            label = s.place.city or s.place.name
            if label not in summary.places:
                summary.places.append(label)
            if s.place.country and s.place.country not in summary.countries:
                summary.countries.append(s.place.country)
    if summary.loose_events:
        starts = [e.start_date for e in summary.loose_events]
        ends = [e.end_date for e in summary.loose_events]
        summary.start = min([summary.start, *starts] if summary.start else starts)
        summary.end = max([summary.end, *ends] if summary.end else ends)
    return summary


def _loose_events(user, trips):
    return (
        Event.objects.filter(
            trip__in=trips, stay__isnull=True, person__in=access.editable_people(user)
        )
        .select_related("place")
        .order_by("start_date", "pk")
    )


def trip_summary(user, trip: Trip) -> Summary:
    return summarise(trip, _stays(user, [trip]), _loose_events(user, [trip]))


def list_trips(user) -> tuple[list[Summary], list[Summary]]:
    """(upcoming, past). Upcoming runs soonest first and includes trips with
    no stays yet; past runs most recent first."""
    trips = list(Trip.objects.filter(owner=user, pot=False))
    by_trip = {t.pk: [] for t in trips}
    loose = {t.pk: [] for t in trips}
    for stay in _stays(user, trips):
        by_trip[stay.trip_id].append(stay)
    for event in _loose_events(user, trips):
        loose[event.trip_id].append(event)
    summaries = [summarise(t, by_trip[t.pk], loose[t.pk]) for t in trips]
    upcoming = sorted(
        (s for s in summaries if not s.is_past), key=lambda s: (s.start or date.max, s.trip.title)
    )
    past = sorted((s for s in summaries if s.is_past), key=lambda s: s.start, reverse=True)
    return upcoming, past


def candidates(user, trip: Trip):
    """Stays the user could put in this trip: their own (or their contacts'),
    not already in another trip. Newest first."""
    return (
        Stay.objects.filter(person__in=access.editable_people(user))
        .filter(Q(trip__isnull=True) | Q(trip=trip))
        .select_related("place", "person")
        .order_by("-start_date", "-pk")
    )


def loose_stays(user):
    """The user's own stays from today on that are in no trip, soonest first."""
    return (
        Stay.objects.filter(
            person__user=user, trip__isnull=True, end_date__gte=timezone.localdate()
        )
        .select_related("place", "person")
        .order_by("start_date", "pk")
    )


def save_trip(user, form) -> Trip:
    if not form.is_valid():
        raise services.ServiceError(_("Please fix the highlighted fields."), services._errors(form))
    trip = form.save(commit=False)
    if trip.pk is None:
        trip.owner = user
    elif trip.owner_id != user.pk:
        raise services.NotFound(_("No such trip."))
    from . import partners  # it imports the forms, which a few others read from here

    before = partners.trip_words(Trip.objects.get(pk=trip.pk)) if trip.pk else None
    trip.save()
    if before and trip.together.exists():
        partners.log_trip(user, trip, before)  # so the other can be told of it
    return trip


def set_stays(user, trip: Trip, stay_ids, channel: str = "web") -> tuple[int, int]:
    """Make exactly these stays the trip's stays. Returns (added, removed).
    Ids the user can't pick are ignored."""
    if trip.owner_id != user.pk:
        raise services.NotFound(_("No such trip."))
    wanted = {int(i) for i in stay_ids if str(i).isdecimal()}
    pickable = {s.pk: s for s in candidates(user, trip)}
    added = removed = 0
    with transaction.atomic():
        for pk, stay in pickable.items():
            if pk in wanted and stay.trip_id != trip.pk:
                services.save_stay(user, {"trip": trip.pk}, stay, channel)
                added += 1
            elif pk not in wanted and stay.trip_id == trip.pk:
                services.save_stay(user, {"trip": None}, stay, channel)
                removed += 1
    return added, removed


def delete_trip(user, trip: Trip) -> str:
    """Delete the trip; its stays stay, just no longer grouped."""
    if trip.owner_id != user.pk:
        raise services.NotFound(_("No such trip."))
    title = trip.title
    trip.delete()
    return title


def bookings(user, trip: Trip):
    """The trip's bookings: on the trip itself or on one of its stays."""
    return (
        Booking.objects.filter(owner=user)
        .filter(Q(trip=trip) | Q(stay__trip=trip))
        .select_related("stay", "trip")
    )

"""People I know, by place: who the owner knows near each of their upcoming
stays, and reminders to reach out. Strictly private to the owner."""

from dataclasses import dataclass
from datetime import date, timedelta

from django.utils import timezone
from django.utils.translation import gettext_lazy as _l

from . import access
from .geo import distance_km
from .models import KnownPerson, KnownPlace, ReachOut, Stay
from .overlaps import NEARBY_KM

ORDER = {"here": 0, "nearby": 1, "country": 2}
ACTIONS = [("snooze", _l("snooze a week")), ("skip", _l("not this trip")), ("met", _l("met them"))]


@dataclass
class Match:
    known: KnownPerson
    place: KnownPlace
    stay: Stay
    where: str  # here | nearby | country
    distance_km: int | None
    reach: ReachOut | None = None

    @property
    def lead_weeks(self) -> int:
        if self.known.lead_weeks is not None:
            return self.known.lead_weeks
        return self.known.owner.profile.reach_out_weeks

    @property
    def remind_on(self) -> date:
        return self.stay.start_date - timedelta(weeks=self.lead_weeks)

    @property
    def status(self) -> str:
        return self.reach.status if self.reach else ReachOut.Status.PENDING


def known_people(owner):
    """The owner's known people whose person they can still see (a contact,
    or someone they follow)."""
    visible = access.visible_people(owner).exclude(user=owner)
    return KnownPerson.objects.filter(owner=owner, person__in=visible)


def _compare(stay, kp: KnownPlace, radius_km: int):
    if kp.scope == KnownPlace.Scope.CITY:
        km = distance_km(stay.place, kp.place)
        if km <= radius_km:
            return "here", round(km)
        if km <= NEARBY_KM:
            return "nearby", round(km)
    if stay.place.country and stay.place.country == kp.place.country:
        return "country", None
    return None


def _sort_key(m: Match):
    return (ORDER[m.where], m.distance_km or 0, m.known.person.name)


def matches_for_stays(owner, stays) -> dict[int, list[Match]]:
    """{stay id: [Match]} for the given stays of the owner (best match per
    person, closest first). Muted people are left out."""
    stays = [s for s in stays if s.person.user_id == owner.pk]
    if not stays:
        return {}
    radius = owner.profile.overlap_radius_km
    places = list(
        KnownPlace.objects.filter(known__in=known_people(owner).filter(muted=False)).select_related(
            "known__person", "known__owner__profile", "place"
        )
    )
    reaches = {
        (r.known_id, r.stay_id): r
        for r in ReachOut.objects.filter(stay__in=stays, known__owner=owner)
    }
    result = {}
    for stay in stays:
        best: dict[int, Match] = {}
        for kp in places:
            hit = _compare(stay, kp, radius)
            if hit is None:
                continue
            where, km = hit
            current = best.get(kp.known_id)
            if current is None or ORDER[where] < ORDER[current.where]:
                best[kp.known_id] = Match(
                    kp.known, kp, stay, where, km, reaches.get((kp.known_id, stay.pk))
                )
        if best:
            result[stay.pk] = sorted(best.values(), key=_sort_key)
    return result


def upcoming(owner, today: date | None = None) -> dict[int, list[Match]]:
    today = today or timezone.localdate()
    stays = Stay.objects.filter(person__user=owner, end_date__gte=today).select_related(
        "place", "person"
    )
    return matches_for_stays(owner, list(stays))


def due(owner, today: date | None = None) -> list[Match]:
    """Matches to remind about now: pending, not muted, not snoozed, not yet
    reminded, and within the lead time before arrival."""
    today = today or timezone.localdate()
    out = []
    for matches in upcoming(owner, today).values():
        for m in matches:
            if m.lead_weeks == 0 or m.stay.start_date < today:
                continue
            r = m.reach
            if r and (r.status != ReachOut.Status.PENDING or r.reminded_at):
                continue
            if r and r.snooze_until and r.snooze_until > today:
                continue
            if m.remind_on <= today:
                out.append(m)
    return out


def record(match: Match, **fields) -> ReachOut:
    reach, _new = ReachOut.objects.update_or_create(
        known=match.known, stay=match.stay, defaults=fields
    )
    return reach

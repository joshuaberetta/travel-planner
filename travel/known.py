"""People I know, by place: who the owner knows near each of their upcoming
stays, and reminders to reach out. Strictly private to the owner."""

from dataclasses import dataclass
from datetime import date, timedelta

from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import access
from .dates import format_dates, months
from .geo import distance_km
from .models import KnownPerson, KnownPlace, ReachOut, Status, Stay
from .overlaps import NEARBY_KM

ORDER = {"here": 0, "nearby": 1, "country": 2}
# A stay this close to someone's city is "near" it in a message to them;
# further off, the message names where the owner is really staying.
DRAFT_NEAR_KM = 50
ACTIONS = [
    ("along", _l("They're coming with me")),
    ("snooze", _l("snooze a week")),
    ("skip", _l("not this trip")),
    ("met", _l("met them")),
]


@dataclass
class Match:
    known: KnownPerson
    place: KnownPlace
    stay: Stay
    where: str  # here | nearby | country
    distance_km: int | None
    reach: ReachOut | None = None
    # "" | "part" | "all": whether their own travel takes them away from this
    # base while the owner is there, as far as the owner can see.
    away: str = ""
    away_in: str = ""  # where they are instead, if one place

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


def people(owner):
    """Everyone the owner may keep notes on: their contacts and those they
    follow, never themselves."""
    return access.visible_people(owner).exclude(user=owner)


def known_people(owner):
    """The owner's known people whose person they can still see (a contact,
    or someone they follow)."""
    return KnownPerson.objects.filter(owner=owner, person__in=people(owner))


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


def travels(owner, people, start: date, end: date) -> dict[int, list[Stay]]:
    """{person id: their stays from start to end that the owner may see with
    the place}: a contact's as the owner noted them, a followed person's from
    Location level up. Ideas don't count as being anywhere."""
    stays = (
        access.visible_stays(owner)
        .filter(person__in=people, start_date__lte=end, end_date__gte=start)
        .exclude(status=Status.IDEA)
        .select_related("place")
    )
    out: dict[int, list[Stay]] = {}
    for s in access.with_levels(owner, stays):
        if s.level >= access.Level.LOCATION:
            out.setdefault(s.person_id, []).append(s)
    return out


def _elsewhere(stay, kp: KnownPlace) -> bool:
    """Whether a stay of theirs is away from this base."""
    if kp.scope == KnownPlace.Scope.COUNTRY:
        return stay.place.country != kp.place.country
    return distance_km(stay.place, kp.place) > NEARBY_KM


def away(kp: KnownPlace, theirs, start: date, end: date) -> tuple[str, str]:
    """("" | "part" | "all", where) for the days from start to end that this
    base covers."""
    start = max(start, kp.from_date) if kp.from_date else start
    end = min(end, kp.until_date) if kp.until_date else end
    gone = [s for s in theirs if _elsewhere(s, kp) and s.start_date <= end and s.end_date >= start]
    if not gone:
        return "", ""
    days = set()
    for s in gone:
        day = max(s.start_date, start)
        while day <= min(s.end_date, end):
            days.add(day)
            day += timedelta(days=1)
    places = {s.place.city or s.place.name for s in gone}
    where = places.pop() if len(places) == 1 else ""
    return ("all" if len(days) >= (end - start).days + 1 else "part"), where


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
    theirs = travels(
        owner,
        {kp.known.person_id for kp in places},
        min(s.start_date for s in stays),
        max(s.end_date for s in stays),
    )
    # Whoever comes along on a stay is with the owner already: nobody to reach out to.
    with_owner: dict[int, set[int]] = {}
    for stay_id, person_id in Stay.companions.through.objects.filter(
        stay__in=[s.pk for s in stays if s.pk]
    ).values_list("stay_id", "person_id"):
        with_owner.setdefault(stay_id, set()).add(person_id)
    result = {}
    for stay in stays:
        best: dict[int, Match] = {}
        for kp in places:
            if kp.known.person_id in with_owner.get(stay.pk, ()):
                continue
            # A base they have left, or not yet moved to, is no base then.
            if not kp.covers(stay.start_date, stay.end_date):
                continue
            hit = _compare(stay, kp, radius)
            if hit is None:
                continue
            where, km = hit
            current = best.get(kp.known_id)
            if current is None or ORDER[where] < ORDER[current.where]:
                gone, gone_to = away(
                    kp, theirs.get(kp.known.person_id, []), stay.start_date, stay.end_date
                )
                best[kp.known_id] = Match(
                    kp.known,
                    kp,
                    stay,
                    where,
                    km,
                    reaches.get((kp.known_id, stay.pk)),
                    gone,
                    gone_to,
                )
        if best:
            result[stay.pk] = sorted(best.values(), key=_sort_key)
    return result


def along(owner, stays) -> list[tuple[Stay, list[Match]]]:
    """Who is based at each stop of a route, in the order travelled. Works for
    ideas and past stays too."""
    stays = sorted(stays, key=lambda s: (s.start_date, s.end_date))
    found = matches_for_stays(owner, stays)
    return [(s, found.get(s.pk, [])) for s in stays]


def base_on(owner, person, day: date) -> list[KnownPlace]:
    """Where the owner has noted this person as based on a day."""
    places = KnownPlace.objects.filter(
        known__owner=owner, known__person=person, known__in=known_people(owner)
    ).select_related("place")
    return [kp for kp in places if kp.covers(day, day)]


def _said_dates(stay) -> str:
    """A stay's dates as someone would write them to a friend: no "~" or
    "(TBC)" for rough ones."""
    firm = format_dates(stay.start_date, stay.end_date)
    if stay.date_precision == "about":
        return _("around %(dates)s") % {"dates": firm}
    if stay.date_precision == "month":
        return _("some time in %(month)s") % {"month": months(stay.start_date, stay.end_date)}
    return firm


def draft(match: Match, ask_to_stay: bool = False) -> str:
    """A message for the owner to copy and send themselves. Nothing is sent
    from here."""
    stay = match.stay
    place = stay.place.city or stay.place.name
    values = {
        "name": match.known.person.name.split()[0],
        "place": place,
        "dates": _said_dates(stay),
    }
    # Staying in a small place near their city: name the city they know.
    theirs = match.place.place.city or match.place.place.name
    close = match.distance_km is not None and match.distance_km <= DRAFT_NEAR_KM
    if close and match.place.scope == KnownPlace.Scope.CITY and theirs != place:
        values["place"] = theirs
        text = _("Hi %(name)s, I'll be near %(place)s %(dates)s. Are you around? ") % values
    else:
        text = _("Hi %(name)s, I'll be in %(place)s %(dates)s. Are you around? ") % values
    if ask_to_stay:
        return text + _("Would there be any chance I could stay with you for a night or two?")
    return text + _("It would be great to meet up.")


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
            if m.lead_weeks == 0 or m.stay.start_date < today or m.away == "all":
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

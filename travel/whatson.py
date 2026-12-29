"""What's on where you are, and where you're going: events and meetups near
each of your upcoming stays, on the days you're there.

Events are shared and about places only. A meetup is one person's open
invitation: seen with their name by everyone looking at that city, or only by
their friends (people they follow, or who follow them, approved); never by
anyone either side has blocked. Saying "I'm in" shows your name to the host
and to the others who are in.

What is looked for, and when (`wanted`): each city someone will be in within
EVENTS_HORIZON_DAYS, month by month, searched again sooner the nearer the
stay is.
"""

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import urlparse

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.translation import gettext as _

from . import countries, wall
from .agent_rules import my_stays
from .geo import haversine_km
from .models import Follow, SiteLimits, Stay
from .models_whatson import Happening, HappeningGoing, HappeningReport, HappeningSearch
from .services import NotFound, ServiceError

log = logging.getLogger(__name__)

Kind = Happening.Kind
RADIUS_KM = 40
HOME_DAYS = 30  # at home, look this far ahead
MOST_PER_PLACE = 40
HIDE_AT = 3  # reports that take a traveller's entry off until someone looks
# How long a search stays fresh, by how many days away the stay is.
FRESH = ((14, 3), (60, 14), (10_000, 45))


def key(text: str) -> str:
    return " ".join(str(text or "").casefold().split())[:160]


def city_of(place) -> str:
    return place.city or place.name


def _short(value, most: int) -> str:
    return " ".join(str(value or "").split())[:most]


def _blocked(user) -> set[int]:
    return wall.unreachable_ids(user)


def friends(user) -> set[int]:
    """People the user follows or who follow them, approved."""
    rows = Follow.objects.filter(
        Q(follower=user) | Q(followed=user), status=Follow.Status.APPROVED
    ).values_list("follower_id", "followed_id")
    return {x for pair in rows for x in pair} - {user.pk}


def visible(user):
    """Everything this user may be shown."""
    found = Q(by=Happening.By.AGENT, hidden=False)
    others = Q(by=Happening.By.PERSON, hidden=False) & ~Q(added_by_id__in=_blocked(user))
    open_to = ~Q(kind=Kind.MEETUP) | Q(audience="everyone") | Q(added_by_id__in=friends(user))
    return Happening.objects.filter(found | Q(added_by=user) | (others & open_to))


def near(user, place, start: date, end: date) -> list[Happening]:
    """What's on around `place` between two days, for this user."""
    rows = (
        visible(user)
        .filter(country=place.country, starts__lte=end, ends__gte=start)
        .select_related("added_by__person")
        .annotate(people=Count("going", distinct=True))
    )
    city = key(city_of(place))
    return [
        h
        for h in rows
        if h.city_key == city or haversine_km(place.lat, place.lng, h.lat, h.lng) <= RADIUS_KM
    ]


def order(rows, liked) -> list[Happening]:
    """Featured first, then meetups and the kinds someone likes, then by day."""
    today = timezone.localdate()
    return sorted(
        rows,
        key=lambda h: (
            not featured(h, today),
            not (h.is_meetup or h.kind in liked),
            h.starts,
            h.title,
        ),
    )


def featured(h: Happening, today: date | None = None) -> bool:
    until = h.featured_until
    return bool(until and until >= (today or timezone.localdate()) and not h.is_meetup)


def likes(user) -> list[str]:
    return [k for k in user.profile.event_kinds if k in Kind.values]


def set_likes(user, kinds) -> list[str]:
    profile = user.profile
    profile.event_kinds = [k for k in Kind.values if k in set(kinds) and k != Kind.MEETUP]
    profile.save(update_fields=["event_kinds"])
    return profile.event_kinds


@dataclass
class Spot:
    """Somewhere the user is or will be, and for which days."""

    place: object
    start: date
    end: date
    stay: Stay | None = None

    @property
    def city(self) -> str:
        return city_of(self.place)


def spots(user, today: date | None = None) -> list[Spot]:
    """Upcoming stays within the horizon, soonest first; at home in between."""
    today = today or timezone.localdate()
    horizon = today + timedelta(days=settings.EVENTS_HORIZON_DAYS)
    out, seen = [], set()
    for stay in my_stays(user, today):
        if stay.start_date > horizon or not stay.place.country:
            continue
        where = (stay.place.country, key(city_of(stay.place)), stay.start_date, stay.end_date)
        if where in seen:
            continue
        seen.add(where)
        out.append(Spot(stay.place, max(stay.start_date, today), stay.end_date, stay))
    home = user.profile.home_base
    away_now = any(s.start <= today for s in out)
    if home and home.country and not away_now:
        until = min([s.start for s in out] + [today + timedelta(days=HOME_DAYS)])
        if until > today:
            out.insert(0, Spot(home, today, until))
    return out


def for_user(user, today: date | None = None) -> list[tuple[Spot, list[Happening]]]:
    liked = likes(user)
    return [
        (spot, order(near(user, spot.place, spot.start, spot.end), liked)[:MOST_PER_PLACE])
        for spot in spots(user, today)
    ]


def soon(user, today: date | None = None, days: int = 21, most: int = 3):
    """A few for the dashboard: where the user is now or will be within `days`."""
    today = today or timezone.localdate()
    out = []
    for spot, rows in for_user(user, today):
        if spot.start <= today + timedelta(days=days):
            out += [(spot, h) for h in rows if h.added_by_id != user.pk]
    return out[:most]


# --- Adding, joining, reporting ------------------------------------------------


def _link(raw) -> str:
    url = str(raw or "").strip()
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or len(url) > 500:
        raise ServiceError(_("A link starts with http:// or https://."))
    return url


def most_open(user) -> int:
    """How many events and meetups this person may have coming up: their own
    number if the back office gave them one, else the site's."""
    own = user.profile.events_open
    return own if own is not None else SiteLimits.now().events_open


def add(user, place, data: dict) -> Happening:
    """A traveller's own entry: an event they know of, or a meetup they host."""
    today = timezone.localdate()
    title, kind = _short(data.get("title"), 160), data.get("kind")
    starts, ends = data.get("starts"), data.get("ends") or data.get("starts")
    if len(title) < 3 or kind not in Kind.values or not starts:
        raise ServiceError(_("It needs a title, a kind and a day."))
    if place is None or not place.country:
        raise ServiceError(_("Choose the place from the list."))
    if ends < starts or ends < today or starts > today + timedelta(days=366):
        raise ServiceError(_("Choose days from today on, within a year."))
    url = _link(data.get("url"))
    if kind != Kind.MEETUP and not url:
        raise ServiceError(_("An event needs a link to where people can read about it."))
    mine = Happening.objects.filter(added_by=user, ends__gte=today)
    if mine.count() >= most_open(user):
        raise ServiceError(_("That's a lot coming up already. Wait until some have passed."))
    audience = data.get("audience")
    organiser = "" if kind == Kind.MEETUP else _short(data.get("organiser"), 120)
    # A provider's own events carry their name and count as theirs.
    provider = None if kind == Kind.MEETUP else getattr(user, "provider", None)
    try:
        with transaction.atomic():
            return Happening.objects.create(
                title=title,
                title_key=key(title),
                kind=kind,
                summary=_short(data.get("summary"), 400),
                venue=_short(data.get("venue"), 160) or (place.name if place.city else ""),
                city=city_of(place),
                city_key=key(city_of(place)),
                country=place.country,
                lat=round(place.lat, 3),
                lng=round(place.lng, 3),
                starts=starts,
                ends=ends,
                time=_short(data.get("time"), 60),
                price=_short(data.get("price"), 80),
                url=url,
                organiser=provider.name if provider else organiser,
                provider=provider,
                by=Happening.By.PERSON,
                added_by=user,
                audience=audience if audience in Happening.Audience.values else "everyone",
            )
    except IntegrityError:
        raise ServiceError(_("You've already added that one.")) from None


def _one(user, pk) -> Happening:
    try:
        return visible(user).get(pk=int(pk))
    except (Happening.DoesNotExist, TypeError, ValueError):
        raise NotFound(_("No such event.")) from None


def remove(user, pk) -> None:
    """Take your own entry off."""
    if not Happening.objects.filter(pk=_one(user, pk).pk, added_by=user).delete()[0]:
        raise NotFound(_("No such event."))


def join(user, pk, yes: bool = True) -> Happening:
    """Say you're in for a meetup, or that you're not after all."""
    h = _one(user, pk)
    if not h.is_meetup or h.added_by_id == user.pk:
        raise ServiceError(_("That isn't a meetup to join."))
    if yes:
        HappeningGoing.objects.get_or_create(happening=h, user=user)
    else:
        HappeningGoing.objects.filter(happening=h, user=user).delete()
    return h


def who(user, h: Happening) -> list[str]:
    """Names of those who are in: for the host and for those who are in."""
    rows = list(h.going.select_related("user__person"))
    if h.added_by_id != user.pk and user.pk not in {g.user_id for g in rows}:
        return []
    return [g.user.person.name for g in rows]


def report(user, pk) -> None:
    h = _one(user, pk)
    if h.added_by_id == user.pk:
        return
    HappeningReport.objects.get_or_create(happening=h, reporter=user)
    if h.by == Happening.By.PERSON and h.reports.count() >= HIDE_AT:
        Happening.objects.filter(pk=h.pk).update(hidden=True)
    log.warning("Happening %s was reported", h.pk)


# --- What to look for, and storing what was found ------------------------------


@dataclass
class Target:
    city: str
    country: str
    lat: float
    lng: float
    month: date
    days_away: int


def _months(start: date, end: date, most: int = 3):
    first = start.replace(day=1)
    for _n in range(most):
        if first > end:
            return
        yield first
        first = (first + timedelta(days=32)).replace(day=1)


def wanted(today: date | None = None, limit: int = 5) -> list[Target]:
    """City-months people will be in that haven't been searched lately, the
    nearest stays first."""
    if limit <= 0:
        return []
    today = today or timezone.localdate()
    horizon = today + timedelta(days=settings.EVENTS_HORIZON_DAYS)
    stays = (
        # Only real people's plans start a search: it costs, and all see what it finds.
        Stay.objects.filter(wall.real("person__user"), end_date__gte=today, start_date__lte=horizon)
        .exclude(place__country="")
        .select_related("place")
        .order_by("start_date")
    )
    searched = {
        (s.country, s.city_key, s.month): s.searched_at for s in HappeningSearch.objects.all()
    }
    now, out, seen = timezone.now(), [], set()
    for stay in stays:
        place, start = stay.place, max(stay.start_date, today)
        away = (start - today).days
        fresh_for = next(days for within, days in FRESH if away <= within)
        for month in _months(start, min(stay.end_date, horizon)):
            where = (place.country, key(city_of(place)), month)
            last = searched.get(where)
            if where in seen or (last and now - last < timedelta(days=fresh_for)):
                continue
            seen.add(where)
            out.append(Target(city_of(place), place.country, place.lat, place.lng, month, away))
            if len(out) >= limit:
                return out
    return out


def searches_this_month() -> int:
    start = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return HappeningSearch.objects.filter(searched_at__gte=start).count()


def _day(raw) -> date | None:
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def save_found(target: Target, items) -> int:
    """Store what a search found. Each needs a title, a day inside the month
    searched (or running into it), a kind and an http(s) link; anything else
    is left out. The same event found again is updated, not doubled."""
    month_end = (target.month + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    kept = 0
    for item in items or []:
        if not isinstance(item, dict):
            continue
        title = _short(item.get("title"), 160)
        starts, ends = _day(item.get("starts")), _day(item.get("ends"))
        kind = item.get("kind")
        try:
            url = _link(item.get("url"))
        except ServiceError:
            continue
        ends = ends if ends and starts and ends >= starts else starts
        if len(title) < 3 or not url or not starts or kind not in Kind.values:
            continue
        if kind == Kind.MEETUP or starts > month_end or ends < target.month:
            continue
        if (ends - starts).days > 120:  # a season or a permanent show, not an event
            continue
        Happening.objects.update_or_create(
            country=target.country,
            city_key=key(target.city),
            title_key=key(title),
            starts=starts,
            added_by=None,
            defaults={
                "title": title,
                "kind": kind,
                "summary": _short(item.get("summary"), 400),
                "venue": _short(item.get("venue"), 160),
                "city": target.city,
                "lat": target.lat,
                "lng": target.lng,
                "ends": ends,
                "time": _short(item.get("time"), 60),
                "price": _short(item.get("price"), 80),
                "url": url,
                "by": Happening.By.AGENT,
                "checked_at": timezone.now(),
            },
        )
        kept += 1
    return kept


def searched(target: Target, found: int, error: str = "") -> None:
    HappeningSearch.objects.update_or_create(
        country=target.country,
        city_key=key(target.city),
        month=target.month,
        defaults={
            "city": target.city,
            "searched_at": timezone.now(),
            "found": found,
            "error": error[:200],
        },
    )


def where(h: Happening) -> str:
    return f"{h.city}, {countries.name(h.country)}"


def export_for(user) -> dict:
    """The person's part of What's on, for the account export: what they put
    up, what they said they'd join and what they reported. For someone else's
    event, only what and when it is: not who else is going."""

    def line(h: Happening) -> dict:
        return {"title": h.title, "city": h.city, "country": h.country, "from": h.starts}

    added = Happening.objects.filter(added_by=user)
    going = HappeningGoing.objects.filter(user=user).select_related("happening")
    reports = HappeningReport.objects.filter(reporter=user).select_related("happening")
    return {
        "events_added": [
            line(h)
            | {
                "until": h.ends,
                "time": h.time,
                "kind": h.kind,
                "about": h.summary,
                "where": h.venue,
                "price": h.price,
                "link": h.url,
                "organised_by": h.organiser,
                "seen_by": h.audience,
                "hidden": h.hidden,
                "added": h.created,
            }
            for h in added
        ],
        "events_joining": [line(g.happening) | {"said": g.created} for g in going],
        "events_reported": [line(r.happening) | {"reported": r.created} for r in reports],
    }

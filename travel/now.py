"""Where people are right now: a city, for friends, and only by choice.

Off until someone switches it on (CurrentPlace.mode). Then:

- "plans": the confirmed stay they are in today, shown to each follower only
  if that follower may see where that stay is; between stays, their home
  base;
- "manual": a city they set, for a number of days, then it stops showing.

Seen by the people they let follow them at Location level or above, never
by someone either side has blocked. Only ever a city: coordinates are
rounded to about ten kilometres, and a device's position is turned into the
nearest city's name and then thrown away (`locate`).
"""

import logging
from datetime import timedelta

import requests
from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from . import access, countries, geocoding
from .geo import haversine_km
from .models import Follow, Place, Status, Stay
from .models_group import Block
from .models_social import CurrentPlace

log = logging.getLogger(__name__)

Mode = CurrentPlace.Mode
DEFAULT_DAYS, MAX_DAYS = 7, 30
NEAR_KM = 30


class NowError(Exception):
    pass


def setting(user) -> CurrentPlace:
    return CurrentPlace.objects.filter(user=user).first() or CurrentPlace(user=user)


def _spot(place, source: str, since=None, until=None, note: str = "") -> dict:
    return {
        "city": place.city or place.name,
        "country": place.country,
        "country_name": countries.name(place.country) if place.country else "",
        "lat": round(place.lat, 1),
        "lng": round(place.lng, 1),
        "source": source,  # stay, home or set
        "since": since.isoformat() if since else None,
        "until": until.isoformat() if until else None,
        "note": note,
    }


def _resolve(row: CurrentPlace, today, sees_stay) -> dict | None:
    """What `row` shows today. `sees_stay(stay)` says whether the viewer may
    know where that stay is."""
    if row.mode == Mode.MANUAL:
        if row.place is None or (row.until and row.until < today):
            return None
        since = timezone.localtime(row.set_at).date() if row.set_at else None
        return _spot(row.place, "set", since, row.until, row.note)
    if row.mode != Mode.PLANS:
        return None
    stays = list(
        Stay.objects.filter(
            person__user_id=row.user_id,
            status=Status.CONFIRMED,
            start_date__lte=today,
            end_date__gte=today,
        )
        .select_related("place")
        .order_by("-start_date")
    )
    for stay in stays:
        if sees_stay(stay):
            return _spot(stay.place, "stay", stay.start_date, stay.end_date, row.note)
    if stays:
        return None  # away, but not somewhere this viewer may know about
    home = row.user.profile.home_base
    return _spot(home, "home", note=row.note) if home else None


def mine(user, today=None) -> dict | None:
    """What the user's own setting comes to today, as they see it."""
    today = today or timezone.localdate()
    row = CurrentPlace.objects.filter(user=user).select_related("place", "user__profile").first()
    return _resolve(row, today, lambda stay: True) if row else None


def audience(user) -> int:
    """How many people would see it: followers at Location or above."""
    return (
        Follow.objects.filter(followed=user, status=Follow.Status.APPROVED)
        .exclude(level="busy")
        .count()
    )


def friends(viewer, today=None) -> list[dict]:
    """Where the people the viewer follows are, for those who show it."""
    today = today or timezone.localdate()
    g = access.grants(viewer)
    allowed = [uid for uid, level in g.follows.items() if level >= access.Level.LOCATION]
    if not allowed:
        return []
    blocks = Block.objects.filter(Q(blocker=viewer) | Q(blocked=viewer)).values_list(
        "blocker_id", "blocked_id"
    )
    blocked = {x for pair in blocks for x in pair}
    rows = (
        CurrentPlace.objects.filter(user_id__in=allowed)
        .exclude(mode=Mode.OFF)
        .select_related("place", "user__person", "user__profile__home_base")
    )
    out = []
    for row in rows:
        if row.user_id in blocked:
            continue

        def sees(stay, owner=row.user_id):
            level = g.stay_level(owner, stay.pk, stay.visibility, stay.status, stay.trip_id)
            return level >= access.Level.LOCATION

        spot = _resolve(row, today, sees)
        if spot:
            profile = row.user.profile
            out.append(
                {
                    "name": row.user.person.name,
                    "username": row.user.username,
                    "colour": row.user.person.colour,
                    "reach_out": profile.reach_out,
                    "email": row.user.email if profile.share_email else "",
                    **spot,
                }
            )
    return sorted(out, key=lambda r: r["name"].lower())


# --- Changes -----------------------------------------------------------------


def turn_off(user) -> CurrentPlace:
    row = setting(user)
    row.mode, row.place, row.note, row.set_at, row.until = Mode.OFF, None, "", None, None
    row.save()
    return row


def from_plans(user, note: str | None = None) -> CurrentPlace:
    row = setting(user)
    row.mode, row.place, row.until, row.set_at = Mode.PLANS, None, None, timezone.now()
    row.told_country = row.told_country or ""
    if note is not None:
        row.note = note.strip()[:120]
    row.save()
    return row


def set_city(user, place, days: int = DEFAULT_DAYS, note: str = "") -> CurrentPlace:
    if not 1 <= days <= MAX_DAYS:
        raise NowError(_("Show it for between 1 and %(most)s days.") % {"most": MAX_DAYS})
    row = setting(user)
    row.mode, row.place, row.note = Mode.MANUAL, place, (note or "").strip()[:120]
    row.set_at, row.until = timezone.now(), timezone.localdate() + timedelta(days=days - 1)
    row.told_country = row.told_country or ""
    row.save()
    return row


def _city_place(city: str, country: str, lat: float, lng: float) -> Place:
    """A Place that is the city itself, at rounded coordinates."""
    key = f"{country}:{city.casefold()}"[:80]
    place = Place.objects.filter(source="approx", source_id=key).first()
    return place or Place.objects.create(
        name=city[:200],
        city=city[:120],
        country=country[:2],
        lat=lat,
        lng=lng,
        source="approx",
        source_id=key,
    )


def locate(lat, lng) -> Place:
    """The city nearest a position, as a Place. The position is rounded
    before anything else happens and is not kept: what is stored is the
    city's name at the rounded point."""
    try:
        lat, lng = round(float(lat), 1), round(float(lng), 1)
    except (TypeError, ValueError):
        raise NowError(_("That position didn't come through.")) from None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise NowError(_("That position isn't on the map."))
    nearby = Place.objects.exclude(city="").filter(
        lat__range=(lat - 0.5, lat + 0.5), lng__range=(lng - 0.5, lng + 0.5)
    )
    best = min(nearby, key=lambda p: haversine_km(lat, lng, p.lat, p.lng), default=None)
    if best and haversine_km(lat, lng, best.lat, best.lng) <= NEAR_KM:
        return _city_place(best.city, best.country, lat, lng)
    url, params = settings.GEOCODER_REVERSE_URL, {"lat": lat, "lon": lng, "limit": 1, "lang": "en"}
    if settings.GEOAPIFY_API_KEY:
        url = geocoding.GEOAPIFY_REVERSE
        params |= {"type": "city", "format": "geojson", "apiKey": settings.GEOAPIFY_API_KEY}
    try:
        resp = requests.get(
            url,
            params=params,
            headers={"User-Agent": settings.GEOCODER_USER_AGENT},
            timeout=settings.GEOCODER_TIMEOUT,
        )
        resp.raise_for_status()
        props = (resp.json().get("features") or [{}])[0].get("properties", {})
    except (requests.RequestException, ValueError) as exc:
        # The name only: the exception's text holds the address asked, key and all.
        log.warning("reverse geocoder failed: %s", type(exc).__name__)
        props = {}
    city = props.get("city") or props.get("name") or props.get("county") or ""
    if not city:
        raise NowError(_("Couldn't tell which city that is. Search for it instead."))
    code = props.get("countrycode") or props.get("country_code") or ""
    return _city_place(city, code.upper(), lat, lng)


def export_for(user) -> dict:
    row = CurrentPlace.objects.filter(user=user).select_related("place").first()
    if row is None or row.mode == Mode.OFF:
        return {"shown": "off"}
    return {
        "shown": row.mode,
        "city": str(row.place) if row.place else "",
        "note": row.note,
        "until": row.until.isoformat() if row.until else None,
    }

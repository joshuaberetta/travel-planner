"""Place search: our own Places first, then a geocoder (OpenStreetMap data).

The geocoder is Geoapify when the server has a key for it (GEOAPIFY_API_KEY),
and the public Photon service otherwise. Answers are cached in the database
(GeocodeCache), so each distinct query reaches the service once. A failure is
never cached, and is told apart from "no such place" (LookupFailed).

Geoapify's free plan: 3,000 credits a day, one per request, five requests a
second, with "Powered by Geoapify" and the data's own attribution shown where
answers are (`credit`). Photon's fair-use terms ask for a descriptive
User-Agent and modest volume.
"""

import hashlib
import logging
import time
import unicodedata
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace

import requests
from django.conf import settings
from django.core.cache import cache
from django.db.models import F, Q

from . import countries
from .geo import haversine_km
from .models import GeocodeCache, Place

log = logging.getLogger(__name__)

MIN_QUERY_LENGTH = 2

# When the result is itself a settlement, its own name is the city. Photon's
# "city" for a city is often a district or municipality inside it (Addis
# Ababa -> "Arada", Cape Town -> "City of Cape Town").
SETTLEMENTS = {"city", "town", "village", "hamlet", "municipality", "locality"}


@dataclass
class PlaceResult:
    name: str
    city: str
    country: str
    lat: float
    lng: float
    source: str
    source_id: str = ""
    place_id: int | None = None  # set when it is already a saved Place
    detail: str = ""
    kind: str = ""  # what OpenStreetMap calls it: city, village, island, hotel...

    def as_dict(self):
        data = asdict(self)
        data.pop("kind")
        return data


def _normalise(query: str) -> str:
    return " ".join(query.lower().split())[:255]


def _from_photon_feature(feature: dict) -> PlaceResult | None:
    props = feature.get("properties", {})
    coords = feature.get("geometry", {}).get("coordinates") or []
    if len(coords) != 2 or not props.get("name"):
        return None
    if props.get("osm_key") == "place" and props.get("osm_value") in SETTLEMENTS:
        city = props["name"]
    else:
        city = props.get("city") or props.get("county") or ""
    country = (props.get("countrycode") or "").upper()[:2]
    detail = ", ".join(
        bit
        for bit in [city, props.get("state"), props.get("country")]
        if bit and bit != props["name"]
    )
    osm = f"{props.get('osm_type', '')}{props.get('osm_id', '')}"
    kind = props.get("osm_value") or "" if props.get("osm_key") in AREAS else "venue"
    return PlaceResult(
        kind=kind,
        name=props["name"],
        city=city if city != props["name"] else props["name"],
        country=country,
        lat=float(coords[1]),
        lng=float(coords[0]),
        source="photon",
        source_id=osm,
        detail=detail,
    )


# Geoapify says what level of the address a result is, not what the thing is.
GEOAPIFY_KINDS = {
    "city": "city",
    "county": "county",
    "state": "state",
    "country": "country",
    "district": "district",
    "suburb": "suburb",
}


def _from_geoapify_feature(feature: dict) -> PlaceResult | None:
    props = feature.get("properties", {})
    coords = feature.get("geometry", {}).get("coordinates") or []
    lat, lng = props.get("lat"), props.get("lon")
    if lat is None or lng is None:
        if len(coords) != 2:
            return None
        lng, lat = coords
    level = props.get("result_type") or ""
    kind = GEOAPIFY_KINDS.get(level, "venue")
    # An island is no level of an address: it shows in the category, or in
    # the map data's own tags where the answer carries them.
    raw = (props.get("datasource") or {}).get("raw") or {}
    tags = [str(raw.get("place") or ""), str(raw.get("natural") or "")]
    tags += str(props.get("category") or "").replace(".", " ").split()
    for tag in tags:
        if tag in ("island", "islet", "archipelago") or tag in WIDE:
            kind = tag
            break
    name = props.get("name") or (props.get(level) if kind != "venue" else "")
    name = name or props.get("address_line1") or ""
    if not name:
        return None
    city = name if kind == "city" else props.get("city") or props.get("county") or ""
    country = (props.get("country_code") or "").upper()[:2]
    detail = ", ".join(
        bit for bit in [city, props.get("state"), props.get("country")] if bit and bit != name
    )
    ident = str(props.get("place_id") or "")
    return PlaceResult(
        kind=kind,
        name=name[:200],
        city=city,
        country=country,
        lat=float(lat),
        lng=float(lng),
        source="geoapify",
        # Geoapify's ids are longer than the column: a digest is as stable.
        source_id=hashlib.sha1(ident.encode()).hexdigest() if ident else "",
        detail=detail,
    )


class LookupFailed(Exception):
    """The geocoder didn't answer (a limit, a timeout, a refusal): not the
    same as answering that there is no such place."""


# Why the geocoder failed during the lookup now running, for whoever asked.
_TROUBLE: ContextVar[list | None] = ContextVar("geocoder_trouble", default=None)
DOWN_KEY = "geocoder:down"
SINCE_KEY = "geocoder:failing_since"
# How long to leave it alone after a refusal: a limit, a block, a key refused.
PAUSES = {429: 60, 403: 120, 401: 600}
LONG_OUTAGE = 180  # seconds of failures after which "in a minute" is no longer true
PER_SECOND = 4  # Geoapify's free plan allows five requests a second

GEOAPIFY_SEARCH = "https://api.geoapify.com/v1/geocode/search"
GEOAPIFY_TYPING = "https://api.geoapify.com/v1/geocode/autocomplete"
GEOAPIFY_REVERSE = "https://api.geoapify.com/v1/geocode/reverse"
CREDITS = {
    "geoapify": {
        "text": "Powered by Geoapify",
        "url": "https://www.geoapify.com/",
        "data": "© OpenStreetMap contributors",
        "data_url": "https://www.openstreetmap.org/copyright",
    },
    "photon": {
        "text": "Search by Photon",
        "url": "https://photon.komoot.io/",
        "data": "© OpenStreetMap contributors",
        "data_url": "https://www.openstreetmap.org/copyright",
    },
}


def provider() -> str:
    """Geoapify when the server has a key for it; the public Photon service otherwise."""
    return "geoapify" if settings.GEOAPIFY_API_KEY else "photon"


def credit() -> dict:
    """Who to name, with a link, wherever the lookup's answers are shown."""
    return CREDITS[provider()]


def outage_is_long() -> bool:
    """The lookup has been failing for long enough that "try again in a
    minute" would mislead."""
    since = cache.get(SINCE_KEY)
    return bool(since) and time.time() - since >= LONG_OUTAGE


def _note(reason: str) -> None:
    trouble = _TROUBLE.get()
    if trouble is not None:
        trouble.append(reason)


def _allowance() -> None:
    """Keep inside Geoapify's free plan: a day's credits, and so many a
    second. Counted per server process unless the cache is shared."""
    day = f"geocoder:day:{time.strftime('%Y-%m-%d', time.gmtime())}"
    cache.add(day, 0, 90000)
    if cache.incr(day) > settings.GEOAPIFY_DAILY_LIMIT:
        raise LookupFailed("the day's allowance is used")
    for _try in range(3):
        now = time.time()
        second = f"geocoder:second:{int(now)}"
        cache.add(second, 0, 5)
        if cache.incr(second) <= PER_SECOND:
            return
        time.sleep(1 - now % 1)


def _fetch(params: dict, url: str = "") -> list:
    """The geocoder's features for one request. Tried twice when it times out
    or errs; after a refusal it is left alone for a while, so a burst of
    lookups doesn't keep knocking. Raises LookupFailed with the reason."""
    try:
        features = _fetch_once_or_twice(params, url or settings.GEOCODER_URL)
    except LookupFailed:
        cache.add(SINCE_KEY, time.time(), 6 * 3600)
        raise
    cache.delete(SINCE_KEY)
    return features


def _fetch_once_or_twice(params: dict, url: str) -> list:
    down = cache.get(DOWN_KEY)
    if down:
        raise LookupFailed(down)
    keyed = provider() == "geoapify"
    if keyed:
        _allowance()
        # The key goes in the request only: never in a log, a cache or a message.
        params = params | {"apiKey": settings.GEOAPIFY_API_KEY}
    reason = ""
    for attempt in (1, 2):
        status = 0
        try:
            resp = requests.get(
                url,
                params=params,
                headers={"User-Agent": settings.GEOCODER_USER_AGENT},
                timeout=settings.GEOCODER_TIMEOUT,
            )
        except requests.RequestException as exc:
            # The name only: the exception's text holds the address asked, key and all.
            reason = type(exc).__name__
        else:
            status = resp.status_code if isinstance(resp.status_code, int) else 200
            if status == 200:
                try:
                    return resp.json().get("features", [])
                except ValueError:
                    reason = "an answer that can't be read"
            else:
                reason = f"status {status}"
        # Not the query or the URL: a place someone typed is part of their plans.
        log.warning("geocoder (%s) failed: %s (try %s)", provider(), reason, attempt)
        if status in PAUSES:
            try:
                wait = int(resp.headers.get("Retry-After", ""))
            except (TypeError, ValueError):
                wait = PAUSES[status]
            cache.set(DOWN_KEY, reason, min(max(wait, 10), 600))
            break
        if 400 <= status < 500:
            break  # asking again won't change it
        if attempt == 1:
            time.sleep(settings.GEOCODER_RETRY_PAUSE)
    raise LookupFailed(reason)


def search_remote(
    query: str, limit: int = 6, near=None, areas: bool = False, typing: bool = False
) -> list[PlaceResult]:
    """The geocoder's answers for a query. With `near` (lat, lng) the search
    leans towards that point; those answers are cached apart, by the degree.
    `areas` asks for towns, districts and the like only; `typing` is a search
    box being typed in. Only an answer is cached, never a failure; a failure
    is noted for `find` and `search`, which say that the lookup failed, not
    that nothing matches."""
    key = _normalise(query)
    if len(key) < MIN_QUERY_LENGTH:
        return []
    geoapify = provider() == "geoapify"
    url = ""
    if geoapify:
        params = {"text": query, "limit": max(limit, 6), "lang": "en", "format": "geojson"}
        url = GEOAPIFY_TYPING if typing else GEOAPIFY_SEARCH
    else:
        params = {"q": query, "limit": max(limit, 6), "lang": "en"}
    tail = ""
    if near is not None:
        lat, lng = round(near[0]), round(near[1])
        tail += f" @{lat},{lng}"
        params |= {"bias": f"proximity:{lng},{lat}"} if geoapify else {"lat": lat, "lon": lng}
    elif limit > 6:
        tail += " #wide"
    if areas:
        tail += " #areas"
        params |= {"type": "locality"} if geoapify else {"osm_tag": "place"}
    if geoapify:
        # Another service's answers have another shape: kept apart.
        tail += " ~ga" + ("t" if typing else "")
    key = f"{key[: 255 - len(tail)]}{tail}"
    cached = GeocodeCache.objects.filter(query=key).first()
    if cached is not None:
        features = cached.results
    else:
        try:
            features = _fetch(params, url)
        except LookupFailed as exc:
            _note(str(exc))
            return []
        GeocodeCache.objects.update_or_create(query=key, defaults={"results": features})
    parse = _from_geoapify_feature if geoapify else _from_photon_feature
    results = [r for r in (parse(f) for f in features) if r]
    return results[:limit]


def used_place_ids(user, among=None) -> set[int]:
    """Places in this person's own plans, or those they keep for a contact."""
    from .models import Stay

    stays = Stay.objects.filter(Q(person__user=user) | Q(person__owner=user))
    if among is not None:
        stays = stays.filter(place_id__in=list(among))
    return set(stays.values_list("place_id", flat=True))


def search_local(query: str, limit: int = 5, user=None) -> list[PlaceResult]:
    """Saved places matching what was typed. Places are one list shared by
    everyone, and some are an address or a venue that one person used, so a
    search shows a person their own, and of the rest only towns and countries
    (a place that is its own town), found by name. Nobody can list what
    others have saved by typing a few letters."""
    query = query.strip()
    if len(query) < MIN_QUERY_LENGTH:
        return []
    towns = Place.objects.filter(name__icontains=query).filter(Q(city="") | Q(city=F("name")))
    places = towns
    if user is not None:
        own = Place.objects.filter(pk__in=used_place_ids(user)).filter(
            Q(name__icontains=query) | Q(city__icontains=query)
        )
        places = own | towns
    return [
        PlaceResult(
            name=p.name,
            city=p.city,
            country=p.country,
            lat=p.lat,
            lng=p.lng,
            source=p.source,
            source_id=p.source_id,
            place_id=p.pk,
            detail=", ".join(
                b
                for b in [p.city, str(countries.name(p.country)) if p.country else ""]
                if b and b != p.name
            ),
        )
        for p in places.distinct()[:limit]
    ]


# --- Choosing one place for a name someone typed -------------------------------

# OpenStreetMap keys whose things are areas on the map, not addresses or venues.
AREAS = {"place", "boundary", "natural"}
# Natural areas that cover ground, often across borders: one pin, in one country,
# says too much. Countries and states are not here: the map shows those whole.
WIDE = {
    "mountain_range", "desert", "continent", "sea", "ocean", "valley", "plateau",
    "peninsula", "glacier", "ridge", "strait", "bay", "cape",
}  # fmt: skip
# How much a kind of place is what someone means by a bare name: lower is likelier.
KIND_RANK = {
    "city": 0,
    "town": 1,
    "island": 1,
    "archipelago": 1,
    "country": 1,
    "state": 1,
    "region": 1,
    "province": 1,
    "county": 2,
    "district": 2,
    "administrative": 2,
    "village": 2,
    "municipality": 2,
    "islet": 3,
    "suburb": 3,
    "borough": 3,
    "quarter": 3,
    "neighbourhood": 3,
    "hamlet": 3,
    "locality": 3,
}
VENUE = 5
NEAR_KM = 1500  # "around the stays before and after"
BESIDE_KM = 500  # the next stop on the same journey
APART_KM = 100  # two places of one name further apart than this are two places
CLOSE_KM = 150  # the same place as a pair of coordinates


def plain(text: str) -> str:
    """Lower case, without accents or punctuation: Mérida and merida are one."""
    flat = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return " ".join("".join(c if c.isalnum() else " " for c in flat.lower()).split())


# Words spelt two ways for the same thing: a Thai island is Ko or Koh.
SAME_WORD = {"koh": "ko", "saint": "st", "mount": "mt"}
FAR_KM = 3000  # further than this from every stay around it: worth a look


def fold(text: str) -> str:
    """`plain`, with words that are spelt two ways brought to one."""
    return " ".join(SAME_WORD.get(w, w) for w in plain(text).split())


def squash(text: str) -> str:
    """`fold` without the spaces: "Koh Phangan" and "Ko Pha-ngan" are one."""
    return fold(text).replace(" ", "")


def respelt(name: str) -> str:
    """The name's other common spelling ("Koh Chang" -> "Ko Chang"), or ""."""
    swap = {"koh": "Ko", "ko": "Koh"}
    words = name.split()
    out = [swap.get(w.lower(), w) for w in words]
    return " ".join(out) if out != words else ""


@dataclass
class Found:
    """The place chosen for a name, and what else it could have been."""

    place: PlaceResult
    others: list[PlaceResult] = field(default_factory=list)
    doubts: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return describe(self.place)

    def check(self) -> dict | None:
        """What to show whoever asked, when the match should be looked at."""
        if not self.doubts:
            return None
        return {
            "found": self.label,
            "why": self.doubts,
            "others": [
                {
                    "place": describe(o),
                    "in": o.detail,
                    "country": o.country,
                    "lat": o.lat,
                    "lng": o.lng,
                }
                for o in self.others
            ],
            "hint": (
                "If this is the wrong place, give the place again with country (two "
                "letters), or with lat and lng."
            ),
        }


def describe(r: PlaceResult) -> str:
    bits = [r.name, r.city if r.city != r.name else "", countries.name(r.country)]
    return ", ".join(b for b in bits if b)


def _split(query: str) -> tuple[str, str]:
    """ "Mérida, Mexico" is Mérida, in MX. The name alone when no country ends it."""
    head, comma, tail = query.rpartition(",")
    code = countries.find(tail) if comma and head.strip() else None
    return (head.strip(), code) if code else (query.strip(), "")


def _local_exact(name: str) -> list[PlaceResult]:
    want = fold(name)
    if len(want) < MIN_QUERY_LENGTH:
        return []
    first = name.split()[0][:2]
    rows = Place.objects.filter(name__icontains=first) | Place.objects.filter(city__icontains=first)
    # Accents differ between what was typed and what was saved, so also by letters.
    rows = list(rows.distinct()[:200]) or []
    return [
        PlaceResult(
            name=p.name,
            city=p.city,
            country=p.country,
            lat=p.lat,
            lng=p.lng,
            source=p.source,
            source_id=p.source_id,
            place_id=p.pk,
            kind="saved",
        )
        for p in rows
        # By its own name only. Places are shared by everyone, and some are an
        # address or a venue one person used: typing a town must not list those.
        if want == fold(p.name)
    ]


def _score(r: PlaceResult, want: str, order: int, near) -> float:
    """Lower is likelier. A place saved before is weighed like any other: it
    was once somebody's match for the name, which doesn't make it this one."""
    score = KIND_RANK.get(r.kind, 2 if r.kind == "saved" else VENUE) + min(order, 7) * 0.1
    if squash(r.name) != squash(want):
        name = fold(r.name)
        score += 1 if name.startswith(want) or want.startswith(name) else 3
    if near:
        km = min(haversine_km(r.lat, r.lng, lat, lng) for lat, lng in near)
        # Within a band, the nearer of two wins: a little, so kind still counts.
        score += (-3 if km <= BESIDE_KM else -1.5 if km <= NEAR_KM else 1) + min(km, 2000) / 1000
    return score


def find(query: str, country: str = "", point=None, near=()) -> Found | None:
    """One place for a name, chosen with care: towns before venues, the
    country asked for, and places around `near` (the stays before and after)
    before the same name on another continent. `point` is (lat, lng) when
    whoever asks knows them. The answer says when it should be looked at."""
    name, in_query = _split(query)
    country = (country or in_query or "").upper()
    want = fold(name)
    if len(plain(name)) < MIN_QUERY_LENGTH:
        return None
    trouble: list = []
    token = _TROUBLE.set(trouble)
    try:
        found = _find(query, name, in_query, country, want, point, near)
    finally:
        _TROUBLE.reset(token)
    if trouble:
        if found is None and point is not None:
            # Whoever gives coordinates needs no lookup: their name, at their point.
            return Found(
                PlaceResult(
                    name=name[:200],
                    city="",
                    country=country,
                    lat=float(point[0]),
                    lng=float(point[1]),
                    source="manual",
                ),
                doubts=[
                    "The place lookup service wasn't answering, so this was saved under the "
                    "name and coordinates given, without a town"
                    + ("." if country else " or country.")
                ],
            )
        if found is None:
            # Not "no such place": nobody was there to say.
            raise LookupFailed(trouble[0])
        if found.place.source != "manual":
            later = "later" if outage_is_long() else "in a minute"
            found.doubts.append(
                "The place lookup service wasn't answering, so this was chosen from fewer "
                f"answers than usual. Try again {later} if it looks wrong."
            )
    return found


def _context_names(rows, want: str) -> list[str]:
    """Names of the town or district that venues called after the place sit
    in, where that is the place asked for in another spelling: a park named
    "Koh Phangan Public Park" is in "Ko Pha-ngan"."""
    out = []
    for r in rows:
        town = " ".join(w for w in r.city.split() if w.lower() not in {"district", "province"})
        if r.kind == "venue" and town and squash(town) == squash(want) and town not in out:
            out.append(town)
    return out[:1]


def _find(query, name, in_query, country, want, point, near) -> Found | None:
    # Each search keeps its own order: the third answer to the second spelling
    # is as good a guess as the third answer to the first.
    batches = [_local_exact(name), search_remote(query, limit=8)]
    if in_query and not any(r.country == country for r in batches[1]):
        batches.append(search_remote(name, limit=8))
    other = respelt(name)
    if other:
        batches.append(search_remote(other, limit=8))

    def settled() -> bool:
        """A town or an island of this name right by a stay: no need to ask more."""
        return any(
            r.kind != "venue"
            and squash(r.name) == squash(want)
            and any(haversine_km(r.lat, r.lng, lat, lng) <= BESIDE_KM / 2 for lat, lng in near)
            for b in batches
            for r in b
        )

    # Asked again leaning towards the stays around it (the island a ferry away
    # is far down the list of everything in the world with its name), in the
    # spelling maps use, and only while that could still change the answer:
    # every request counts against the public geocoder's fair use.
    lean = other if other and other.lower().startswith("ko ") else name
    asked = set()
    for spot in near[:2]:
        degree = (round(spot[0]), round(spot[1]))
        if degree in asked or settled():
            continue
        asked.add(degree)
        batches.append(search_remote(lean, limit=8, near=spot))

    def only_venues() -> bool:
        rows = [r for b in batches for r in b]
        return any(r.kind == "venue" and squash(want) in squash(r.name) for r in rows) and not any(
            r.kind != "venue" and squash(r.name) == squash(want) for r in rows
        )

    # Only venues carry the name (a park called after the island it is on):
    # look up the town or district they sit in, and then ask for places only.
    if only_venues():
        for town in _context_names([r for b in batches[1:] for r in b], want):
            batches.append(search_remote(town, limit=8))
    if only_venues():
        batches.append(search_remote(lean, limit=8, areas=True))
    if point is not None and not any(
        haversine_km(r.lat, r.lng, point[0], point[1]) <= CLOSE_KM for b in batches for r in b
    ):
        batches.append(search_remote(name, limit=8, near=point))
    kinds = {(r.source, r.source_id): r.kind for b in batches[1:] for r in b if r.source_id}
    seen, rows = set(), []
    for batch in batches:
        for order, r in enumerate(batch):
            key = (r.source, r.source_id) if r.source_id else (plain(r.name), round(r.lat, 1))
            if key in seen:
                continue
            seen.add(key)
            if r.place_id is not None:
                # A saved place the geocoder also knows is judged as what it is.
                r = replace(r, kind=kinds.get((r.source, r.source_id), "saved"))
            rows.append((r, order))
    if point is not None:
        close = [
            (haversine_km(r.lat, r.lng, point[0], point[1]), r)
            for r, _ in rows
            if not country or r.country == country
        ]
        close = sorted(((km, n, r) for n, (km, r) in enumerate(close) if km <= CLOSE_KM))
        named = [r for _km, _n, r in close if fold(r.name) == want]
        if named:
            return Found(named[0])
        if not close and not country:
            return None
        # Whoever gives coordinates knows the spot: keep their name for it, at
        # their point, and take only the country (and town) from what is nearby.
        beside = close[0][2] if close else None
        return Found(
            PlaceResult(
                name=name[:200],
                city=(beside.city if beside and beside.city != beside.name else ""),
                country=country or beside.country,
                lat=float(point[0]),
                lng=float(point[1]),
                source="manual",
            )
        )
    if country:
        there = [(r, order) for r, order in rows if r.country == country]
        if not there:
            return None
        rows = there
    if not rows:
        return None
    scored = sorted(((_score(r, want, order, near)), n, r) for n, (r, order) in enumerate(rows))
    best_score, _n, best = scored[0]
    others = [r for _s, _n, r in scored[1:5]]
    doubts = []
    if squash(best.name) != squash(want) and want not in fold(best.name):
        doubts.append(f"The name found, “{best.name}”, is not the name given, “{name}”.")
    if best.kind == "venue":
        doubts.append("This is a venue or an address, not a town or an island.")
    if best.kind in WIDE:
        doubts.append(
            f"“{best.name}” is a region or a natural area, not one spot: it would be "
            f"pinned at a single point{' in ' + best.country if best.country else ''}. "
            "Name the places in it, or give it as a region where the tool takes one."
        )
    if near:
        km = min(haversine_km(best.lat, best.lng, lat, lng) for lat, lng in near)
        if km > FAR_KM:
            doubts.append(
                f"This is about {round(km, -2):,.0f} km from the stays before and after it."
            )
    # Another place of the same name, somewhere else: always said, however sure
    # the choice looks. With a country given, only the ones in that country.
    twins = [
        r
        for _s, _n, r in scored[1:]
        if squash(r.name) == squash(want)
        and r.kind != "venue"
        and haversine_km(r.lat, r.lng, best.lat, best.lng) > APART_KM
    ]
    abroad = sorted({r.country for r in twins if r.country and r.country != best.country})
    if abroad:
        names = ", ".join(sorted(countries.name(c) for c in abroad))
        doubts.append(f"Places with this name are also in: {names}.")
    at_home = [r for r in twins if r.country == best.country]
    if at_home:
        where = countries.name(best.country) if best.country else "the same country"
        doubts.append(
            f"{where} has {len(at_home) + 1} places with this name: this one is "
            f"{describe(best)}{' (' + best.detail + ')' if best.detail else ''}; "
            "others has the rest, with lat and lng to give if one of them is meant."
        )
    if twins:
        others = twins[:4] + [r for r in others if r not in twins][: 4 - len(twins[:4])]
    return Found(best, others, doubts)


def search(query: str) -> list[PlaceResult]:
    return search_checked(query)[0]


FEW = 3  # fewer towns and areas than this for what was typed: ask more widely


def _wider(query: str, found: list[PlaceResult]) -> list[PlaceResult]:
    """The answers to what was typed, and more when they are few. A name typed
    exactly, accents and all, can come back as the one place spelt that way
    (Mérida in Spain, Montréal in France), hiding the one that was meant. So
    a thin answer is filled from the full search and from the name spelt
    plainly ("Koh Chang" as "ko chang"), towns and areas before venues."""
    areas = [r for r in found if r.kind != "venue"]
    if len(areas) < FEW and len(plain(query)) >= 4:
        more = search_remote(query, limit=8)
        spelt = fold(query)
        if spelt != _normalise(query):
            more += search_remote(spelt, typing=True)
        seen = {(r.source, r.source_id) for r in found if r.source_id}
        for r in more:
            if not r.source_id or (r.source, r.source_id) not in seen:
                seen.add((r.source, r.source_id))
                found = [*found, r]
    return sorted(found, key=lambda r: r.kind == "venue")


def search_checked(query: str, user=None) -> tuple[list[PlaceResult], bool]:
    """Places for what was typed, saved ones first, and whether the lookup
    service failed (so "nothing found" isn't said when nobody answered)."""
    local = search_local(query, user=user)
    seen = {(r.source, r.source_id) for r in local if r.source_id}
    trouble: list = []
    token = _TROUBLE.set(trouble)
    try:
        found = _wider(query, search_remote(query, typing=True))
        remote = [r for r in found if (r.source, r.source_id) not in seen]
    finally:
        _TROUBLE.reset(token)
    # The same town can come back twice (a saved copy, or as town and as
    # district): two rows that read the same and sit together are one.
    rows: list[PlaceResult] = []
    for r in local + remote:
        if not any(_same_place(r, kept) for kept in rows):
            rows.append(r)
    return rows, bool(trouble)


# A town's centre differs by source (the town, its district, its saved copy).
SAME_TOWN_KM = 25
SAME_WORDS_KM = 120  # a province's middle can be far from the city it is named after
SAME_VENUE_KM = 5  # two rows that read the same can't be told apart anyway


def _is_town(r: PlaceResult) -> bool:
    if r.place_id:  # a saved place has no kind: a town is its own city
        return not r.city or r.city.casefold() == r.name.casefold()
    return r.kind != "venue"


def _same_place(a: PlaceResult, b: PlaceResult) -> bool:
    """Whether two results are one place to the person reading the list: two
    towns of one name in one country close together, or two venues that read
    the same on the same spot."""
    if a.name.casefold() != b.name.casefold() or (
        a.country and b.country and a.country != b.country
    ):
        return False
    km = haversine_km(a.lat, a.lng, b.lat, b.lng)
    same_words = (a.detail or "").casefold() == (b.detail or "").casefold()
    if same_words and (_is_town(a) or _is_town(b)) and km <= SAME_WORDS_KM:
        # A city and the province named after it read the same and can't be
        # told apart in a list: the first, the more exact one, stands for both.
        return True
    if _is_town(a) or _is_town(b):
        # A town and whatever else carries its name there (its district, its
        # station, a saved copy with fewer words after it) is the town.
        return km <= SAME_TOWN_KM
    return (a.detail or "").casefold() == (b.detail or "").casefold() and km <= SAME_VENUE_KM


def get_or_create_place(data: dict) -> Place:
    """Turn a chosen search result (from the form's hidden fields) into a Place,
    reusing an existing one with the same source id or the same name nearby."""
    if data.get("place_id"):
        place = Place.objects.filter(pk=data["place_id"]).first()
        if place:
            return place
    if data.get("source") and data.get("source_id"):
        place = Place.objects.filter(source=data["source"], source_id=data["source_id"]).first()
        if place:
            return place
    lat, lng = round(float(data["lat"]), 4), round(float(data["lng"]), 4)
    place = Place.objects.filter(
        name__iexact=data["name"],
        lat__range=(lat - 0.01, lat + 0.01),
        lng__range=(lng - 0.01, lng + 0.01),
    ).first()
    if place:
        return place
    return Place.objects.create(
        name=data["name"][:200],
        city=(data.get("city") or "")[:120],
        country=(data.get("country") or "").upper()[:2],
        lat=lat,
        lng=lng,
        source=(data.get("source") or "manual")[:40],
        source_id=(data.get("source_id") or "")[:80],
    )

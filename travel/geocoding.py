"""Place search: our own Places first, then Photon (OpenStreetMap data).

Answers from the public geocoder are cached in the database (GeocodeCache),
so each distinct query reaches the service once. A failure is never cached,
and is told apart from "no such place" (LookupFailed). Photon's fair-use terms ask
for a descriptive User-Agent and modest volume; a handful of users typing in a
search box (debounced) stays well inside that.
"""

import logging
import time
import unicodedata
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace

import requests
from django.conf import settings
from django.core.cache import cache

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


class LookupFailed(Exception):
    """The geocoder didn't answer (a limit, a timeout, a refusal): not the
    same as answering that there is no such place."""


# Why the geocoder failed during the lookup now running, for whoever asked.
_TROUBLE: ContextVar[list | None] = ContextVar("geocoder_trouble", default=None)
DOWN_KEY = "geocoder:down"
PAUSES = {429: 60, 403: 120}  # how long to leave it alone after a refusal


def _note(reason: str) -> None:
    trouble = _TROUBLE.get()
    if trouble is not None:
        trouble.append(reason)


def _fetch(params: dict) -> list:
    """The geocoder's features for one request. Tried twice when it times out
    or errs; after a refusal it is left alone for a while, so a burst of
    lookups doesn't keep knocking. Raises LookupFailed with the reason."""
    down = cache.get(DOWN_KEY)
    if down:
        raise LookupFailed(down)
    reason = ""
    for attempt in (1, 2):
        status = 0
        try:
            resp = requests.get(
                settings.GEOCODER_URL,
                params=params,
                headers={"User-Agent": settings.GEOCODER_USER_AGENT},
                timeout=settings.GEOCODER_TIMEOUT,
            )
        except requests.RequestException as exc:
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
        log.warning("geocoder failed: %s (try %s)", reason, attempt)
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


def search_remote(query: str, limit: int = 6, near=None) -> list[PlaceResult]:
    """Photon's answers for a query. With `near` (lat, lng) the search leans
    towards that point; those answers are cached apart, by the degree. Only
    an answer is cached, never a failure; a failure is noted for `find` and
    `search`, which say that the lookup failed, not that nothing matches."""
    key = _normalise(query)
    if len(key) < MIN_QUERY_LENGTH:
        return []
    params = {"q": query, "limit": max(limit, 6), "lang": "en"}
    if near is not None:
        lat, lng = round(near[0]), round(near[1])
        key = f"{key[:235]} @{lat},{lng}"
        params |= {"lat": lat, "lon": lng}
    elif limit > 6:
        key = f"{key[:245]} #wide"
    cached = GeocodeCache.objects.filter(query=key).first()
    if cached is not None:
        features = cached.results
    else:
        try:
            features = _fetch(params)
        except LookupFailed as exc:
            _note(str(exc))
            return []
        GeocodeCache.objects.update_or_create(query=key, defaults={"results": features})
    results = [r for r in (_from_photon_feature(f) for f in features) if r]
    return results[:limit]


def search_local(query: str, limit: int = 5) -> list[PlaceResult]:
    query = query.strip()
    if len(query) < MIN_QUERY_LENGTH:
        return []
    places = Place.objects.filter(name__icontains=query) | Place.objects.filter(
        city__icontains=query
    )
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
            detail=", ".join(b for b in [p.city, p.country] if b and b != p.name),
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
        if want in (fold(p.name), fold(p.city))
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
        if found is None:
            # Not "no such place": nobody was there to say.
            raise LookupFailed(trouble[0])
        if found.place.source != "manual":
            found.doubts.append(
                "The place lookup service wasn't answering, so this was chosen from fewer "
                "answers than usual. Try again in a minute if it looks wrong."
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
    if not any(r.kind != "venue" and squash(r.name) == squash(want) for b in batches for r in b):
        for town in _context_names([r for b in batches[1:] for r in b], want):
            batches.append(search_remote(town, limit=8))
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


def search_checked(query: str) -> tuple[list[PlaceResult], bool]:
    """Places for what was typed, saved ones first, and whether the lookup
    service failed (so "nothing found" isn't said when nobody answered)."""
    local = search_local(query)
    seen = {(r.source, r.source_id) for r in local if r.source_id}
    trouble: list = []
    token = _TROUBLE.set(trouble)
    try:
        remote = [r for r in search_remote(query) if (r.source, r.source_id) not in seen]
    finally:
        _TROUBLE.reset(token)
    return local + remote, bool(trouble)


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

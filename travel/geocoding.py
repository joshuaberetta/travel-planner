"""Place search: our own Places first, then Photon (OpenStreetMap data).

Answers from the public geocoder are cached in the database (GeocodeCache),
so each distinct query reaches the service once. Photon's fair-use terms ask
for a descriptive User-Agent and modest volume; a handful of users typing in a
search box (debounced) stays well inside that.
"""

import logging
from dataclasses import asdict, dataclass

import requests
from django.conf import settings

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

    def as_dict(self):
        return asdict(self)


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
    return PlaceResult(
        name=props["name"],
        city=city if city != props["name"] else props["name"],
        country=country,
        lat=float(coords[1]),
        lng=float(coords[0]),
        source="photon",
        source_id=osm,
        detail=detail,
    )


def search_remote(query: str, limit: int = 6) -> list[PlaceResult]:
    key = _normalise(query)
    if len(key) < MIN_QUERY_LENGTH:
        return []
    cached = GeocodeCache.objects.filter(query=key).first()
    if cached is not None:
        features = cached.results
    else:
        try:
            resp = requests.get(
                settings.GEOCODER_URL,
                params={"q": query, "limit": limit, "lang": "en"},
                headers={"User-Agent": settings.GEOCODER_USER_AGENT},
                timeout=settings.GEOCODER_TIMEOUT,
            )
            resp.raise_for_status()
            features = resp.json().get("features", [])
        except (requests.RequestException, ValueError) as exc:
            # Not the query or the URL: a place someone typed is part of their plans.
            log.warning("geocoder failed: %s", type(exc).__name__)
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


def search(query: str) -> list[PlaceResult]:
    local = search_local(query)
    seen = {(r.source, r.source_id) for r in local if r.source_id}
    remote = [r for r in search_remote(query) if (r.source, r.source_id) not in seen]
    return local + remote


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

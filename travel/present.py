"""Turn stays and events into data for a viewer, trimmed to their level.

Used by the JSON feed (map, timeline) and, later, the MCP server and emails,
so every channel shows the same amount.
"""

from datetime import timedelta

from django.urls import reverse
from django.utils.translation import gettext as _

from .access import Level
from .dates import format_dates
from .models import DatePrecision

HIDDEN_CATEGORY = "hidden"


# At Location level only the city should be knowable, but a Place can be a
# venue or an address. Round to 0.1 degree (about 10 km) and use the city name.
COARSE_DIGITS = 1


def place_dict(place, coarse: bool = False):
    if place is None:
        return None
    if coarse:
        return {
            "name": place.city or place.name,
            "city": place.city,
            "country": place.country,
            "lat": round(place.lat, COARSE_DIGITS),
            "lng": round(place.lng, COARSE_DIGITS),
        }
    return {
        "name": place.name,
        "city": place.city,
        "country": place.country,
        "lat": place.lat,
        "lng": place.lng,
    }


def place_label(place) -> str:
    if place is None:
        return ""
    name = place.city or place.name
    return f"{name}, {place.country}" if place.country else name


def _dates(obj) -> dict:
    return {
        "start": obj.start_date.isoformat(),
        "end": obj.end_date.isoformat(),
        # vis-timeline treats `end` as exclusive; a stay ending on the 22nd
        # should fill the 22nd.
        "end_exclusive": (obj.end_date + timedelta(days=1)).isoformat(),
        "date_precision": obj.date_precision,
        "dates_label": format_dates(obj.start_date, obj.end_date, obj.date_precision),
    }


def stay_dict(stay, level: Level, highlighted: set | frozenset) -> dict | None:
    """`highlighted` is the viewer's overlaps.highlighted_stay_ids(). It has no
    default, so a caller can't forget it and report no overlap."""
    if level <= Level.NONE:
        return None
    data = {"id": stay.pk, "person": stay.person_id, "level": level.name.lower(), **_dates(stay)}
    if stay.date_precision == DatePrecision.EXACT:
        # Said outright, as "until the 10th" is read both ways.
        data["nights"] = (stay.end_date - stay.start_date).days
        data["leaves_on"] = data["end"]
    if level == Level.BUSY:
        data.update(title=_("Away"), place=None, category=HIDDEN_CATEGORY, status=None, url=None)
    elif level == Level.LOCATION:
        data.update(
            title=place_label(stay.place),
            place=place_dict(stay.place, coarse=True),
            category=HIDDEN_CATEGORY,
            status=stay.status,
            url=reverse("travel:stay_detail", args=[stay.code]),
        )
    else:
        data.update(
            title=stay.label,
            place=place_dict(stay.place),
            category=stay.category,
            status=stay.status,
            url=reverse("travel:stay_detail", args=[stay.code]),
        )
    data["editable"] = level == Level.OWNER
    if level == Level.OWNER:
        data["visibility"] = stay.visibility
    if level == Level.OWNER and stay.external_ref:
        # Their own reference for it, so an assistant can tell it is already there.
        data["external_ref"] = stay.external_ref
    data["overlap"] = level >= Level.LOCATION and stay.pk in highlighted
    return data


def event_dict(event, level: Level) -> dict | None:
    if level < Level.DETAILS:
        return None
    data = {
        "id": event.pk,
        "person": event.person_id,
        "stay": event.stay_id,
        "title": event.title,
        "place": place_dict(event.effective_place),
        **_dates(event),
        "category": event.category,
        "status": event.stay.status if event.stay_id else "confirmed",
        "url": reverse("travel:event_detail", args=[event.code]),
    }
    if level == Level.OWNER:
        # An event in a stay is seen by whoever sees the stay.
        data["visibility"] = (event.stay or event).visibility
        if event.stay_id:
            data["only_me"] = event.only_me
    return data

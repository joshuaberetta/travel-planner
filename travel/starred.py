"""Starred places: one's own tips, seen as a list and on a map, grouped into
named lists that can be shared by link.

A starred place is a Tip (travel/tips.py): somewhere the owner has been, or
somewhere they were told about. What a shared link shows is decided here and
nowhere else (`public`): the place, the note written for friends and its
links. Never the private note, who recommended it, or anything about the
owner's trips, dates or whereabouts.
"""

import re
import secrets
from urllib.parse import quote

from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from . import countries, tips
from .models_social import PlaceList, Tip
from .tips import TipError

MAX_LISTS = 50
# Where a pasted map link says the spot is: "@41.39,2.16", "!3d41.39!4d2.16",
# "?q=41.39,2.16", "mlat=41.39&mlon=2.16".
SPOTS = (
    re.compile(r"!3d(-?\d{1,2}\.\d+)!4d(-?\d{1,3}\.\d+)"),
    re.compile(r"@(-?\d{1,2}\.\d+),(-?\d{1,3}\.\d+)"),
    re.compile(r"[?&](?:q|query|ll|center)=(-?\d{1,2}\.\d+)(?:,|%2C)(-?\d{1,3}\.\d+)"),
    re.compile(r"mlat=(-?\d{1,2}\.\d+)&mlon=(-?\d{1,3}\.\d+)"),
)


def spot_in(link: str):
    """(lat, lng) when a map link carries them, else None. Short links don't."""
    for pattern in SPOTS:
        found = pattern.search(link or "")
        if found:
            lat, lng = float(found[1]), float(found[2])
            if -90 <= lat <= 90 and -180 <= lng <= 180:
                return round(lat, 6), round(lng, 6)
    return None


def map_link(tip: Tip) -> str:
    """Somewhere to open the place on a map: its own link, else its spot."""
    if tip.link:
        return tip.link
    if tip.lat is not None and tip.lng is not None:
        return f"https://www.google.com/maps/search/?api=1&query={tip.lat},{tip.lng}"
    where = ", ".join(p for p in (tip.title, tip.city, countries.name(tip.country)) if p)
    return f"https://www.google.com/maps/search/?api=1&query={quote(where)}"


def save(user, data: dict, pk=None) -> Tip:
    """Add a starred place, or change one. A map link that carries the spot
    fills in the pin when none is given."""
    data = dict(data)
    if data.get("lat") in ("", None) and data.get("lng") in ("", None):
        spot = spot_in(data.get("link", ""))
        if spot:
            data["lat"], data["lng"] = spot
        elif pk is not None:
            data.pop("lat", None), data.pop("lng", None)
    lists = data.pop("lists", None)
    with transaction.atomic():
        if pk is None:
            tip = tips.add_tip(user, **data)
        else:
            tip = tips.edit_tip(user, pk, **data)
        if lists is not None:
            mine = PlaceList.objects.filter(owner=user, pk__in=[int(x) for x in lists])
            tip.lists.set(mine)
    return tip


def places(user):
    return Tip.objects.filter(author=user).prefetch_related("lists").order_by("-created")


def place_dict(tip: Tip) -> dict:
    """A starred place as its owner sees it."""
    return {
        "id": tip.pk,
        "title": tip.title,
        "city": tip.city,
        "country": tip.country,
        "country_name": countries.name(tip.country),
        "kind": tip.kind,
        "kind_label": str(tips.KINDS[tip.kind]),
        "note": tip.body,
        "link": tip.link,
        "map_link": map_link(tip),
        "lat": tip.lat,
        "lng": tip.lng,
        "been": tip.been,
        "recommended_by": tip.recommended_by,
        "private_note": tip.private_note,
        "lists": [x.pk for x in tip.lists.all()],
    }


# --- Lists ---------------------------------------------------------------------


def lists(user):
    return PlaceList.objects.filter(owner=user).prefetch_related("places")


def get_list(user, pk) -> PlaceList:
    found = PlaceList.objects.filter(owner=user, pk=pk).first()
    if found is None:
        raise TipError(_("No such list of yours."))
    return found


def _name(name) -> str:
    name = " ".join(str(name or "").split())[:80]
    if not name:
        raise TipError(_("Give the list a name."))
    return name


def save_list(user, name=None, intro=None, pk=None) -> PlaceList:
    if pk is None:
        if PlaceList.objects.filter(owner=user).count() >= MAX_LISTS:
            raise TipError(_("That's a lot of lists. Remove one first."))
        found = PlaceList(owner=user, name=_name(name))
    else:
        found = get_list(user, pk)
        if name is not None:
            found.name = _name(name)
    if intro is not None:
        found.intro = " ".join(str(intro or "").split())[:300]
    try:
        with transaction.atomic():
            found.save()
    except IntegrityError:
        raise TipError(_("You already have a list with that name.")) from None
    return found


def delete_list(user, pk) -> str:
    """Remove a list. Its places stay starred."""
    found = get_list(user, pk)
    name = found.name
    found.delete()
    return name


def change_places(user, pk, add=(), remove=()) -> PlaceList:
    found = get_list(user, pk)
    mine = Tip.objects.filter(author=user)
    wanted = [int(x) for x in add]
    adding = list(mine.filter(pk__in=wanted))
    if len(adding) != len(set(wanted)):
        raise TipError(_("One of those isn't a starred place of yours."))
    found.places.add(*adding)
    found.places.remove(*mine.filter(pk__in=[int(x) for x in remove]))
    return found


def share(user, pk) -> PlaceList:
    """Make the list's link, or replace it: an old link stops working."""
    found = get_list(user, pk)
    found.token, found.shared_at = secrets.token_urlsafe(24), timezone.now()
    found.save(update_fields=["token", "shared_at"])
    return found


def unshare(user, pk) -> PlaceList:
    found = get_list(user, pk)
    found.token, found.shared_at = None, None
    found.save(update_fields=["token", "shared_at"])
    return found


def link_of(found: PlaceList) -> str:
    return reverse("travel:starred_shared", args=[found.token]) if found.token else ""


def list_dict(found: PlaceList) -> dict:
    return {
        "id": found.pk,
        "name": found.name,
        "intro": found.intro,
        "count": len(found.places.all()),
        "shared": bool(found.token),
        "link": link_of(found),
    }


def public(token: str) -> dict | None:
    """What anyone with the link reads. Field by field on purpose: nothing
    that isn't named here can reach the page."""
    if not token or len(token) < 20:
        return None
    found = PlaceList.objects.filter(token=token).select_related("owner__person").first()
    if found is None:
        return None
    return {
        "name": found.name,
        "intro": found.intro,
        "by": found.owner.person.name,
        "places": [
            {
                "id": n,
                "title": tip.title,
                "city": tip.city,
                "country": tip.country,
                "country_name": countries.name(tip.country),
                "kind": tip.kind,
                "kind_label": str(tips.KINDS[tip.kind]),
                "note": tip.body,
                "link": tip.link,
                "map_link": map_link(tip),
                "lat": tip.lat,
                "lng": tip.lng,
                "been": tip.been,
            }
            for n, tip in enumerate(found.places.order_by("city", "title"), 1)
        ],
    }

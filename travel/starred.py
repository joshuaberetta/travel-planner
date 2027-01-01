"""Starred places: one's own tips, seen as a list and on a map, grouped into
named lists that can be shared by link.

A starred place is a Tip (travel/tips.py): somewhere the owner has been, or
somewhere they were told about. What a shared link shows is decided here and
nowhere else (`public`): the place, the note written for friends and its
links. Never the private note, who recommended it, or anything about the
owner's trips, dates or whereabouts.
"""

import base64
import re
import secrets
import struct
from urllib.parse import quote, unquote_plus

from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from . import countries, tips, wall
from .models_social import PlaceList, Spot, Tip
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


# Google's own id for the place, in a link to it.
PLACE_ID = re.compile(r"(?:query_place_id=|place_id:|place_id%3A|!19s)([A-Za-z0-9_-]{10,255})")
# The place as a computer's address bar has it: two numbers, which make up the id.
NUMBERS = re.compile(
    r"(?:!1s|[?&]ftid=)0x([0-9a-f]{1,16})(?::|%3A)0x([0-9a-f]{1,16})(?=[!?&#/]|$)", re.IGNORECASE
)
LONGEST_LINK = 200


def place_id_in(link: str) -> str:
    """Google's id for the place when a link to Google Maps carries it."""
    if not GOOGLE_MAPS.match(link or ""):
        return ""
    found = PLACE_ID.search(link)
    if found and not _cut_off(link, found):
        return found[1]
    # A way there has such numbers for each stop, and none is the place.
    found = NUMBERS.search(link) if "/maps/dir" not in link else None
    if found and not _cut_off(link, found):
        a, b = int(found[1], 16), int(found[2], 16)
        if a and b:  # 0x0 is what Google writes when it has only half
            raw = b"\x0a\x12\x09" + struct.pack("<Q", a) + b"\x11" + struct.pack("<Q", b)
            return base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return ""


def _cut_off(link: str, found) -> bool:
    """Long links used to be kept up to their 200th character, so what stands
    at the very end of one may be only a part."""
    return len(link) == LONGEST_LINK and found.end() == len(link)


def short_link(link: str) -> str:
    """A Google Maps link as copied from a computer is often too long to keep.
    What makes it so is not needed once its spot and id are read. With an id
    it becomes a link that opens that place."""
    if len(link) <= LONGEST_LINK or not GOOGLE_MAPS.match(link):
        return link
    google_id, named = place_id_in(link), re.search(r"/maps/place/([^/?@]+)", link)
    if google_id and named:
        # The name is there to be read: the id decides what opens.
        name = unquote_plus(named[1])
        while len(short := maps_search(name, google_id)) > LONGEST_LINK and name:
            name = name[:-1]
        if name.strip():
            return short
    short = re.split(r"/data=|\?", link)[0]
    if "/maps/place/" in short and len(short) <= LONGEST_LINK:
        return short
    spot = spot_in(link)
    if not spot:
        return link
    return maps_search(f"{spot[0]},{spot[1]}", google_id)


# Google Maps reads "market from the gate" as a way to go, not as a name.
BRACKETS = re.compile(r"\s*(?:\([^()]*\)|\[[^\[\]]*\]|（[^（）]*）)")
FROM, TO = r"from|depuis|desde|من", r"to|vers|jusqu['’]|hasta|hacia|إلى"
# After a comma or a dash it is never part of the name, so the short words count there too.
SET_OFF = re.compile(
    rf"\s*(?:[,;:،؛]|\s[-–—])\s*(?:(?:{FROM}|{TO}|de|du|des|del|à|au|aux|al)\s|jusqu['’]|à\s)",
    re.IGNORECASE,
)
WAY = re.compile(rf"\s(?:{FROM})\s(?=.*\s(?:{TO})\s)", re.IGNORECASE)
LOOSE = re.compile(rf"\s(?:{FROM}|{TO})\s")
HOLDS_WAY = re.compile(rf"(?:^|\s)(?:(?:{FROM}|{TO})(?:\s|$)|jusqu['’])", re.IGNORECASE)
NOT_A_WAY = {"next", "close", "up", "how", "near", "back"}  # "next to the station"


def search_name(title: str) -> str:
    """A place's name as Google Maps should search for it: without what is in
    brackets, and without where it runs from or to. "Farm to Table" is a name."""
    name = " ".join(BRACKETS.sub(" ", title).split()) or title.strip()
    found = SET_OFF.search(name)
    if found and found.start():
        name = name[: found.start()]
    found = WAY.search(name)
    if found and len(name[: found.start()].split()) > 1:
        name = name[: found.start()]
    for found in LOOSE.finditer(name):
        # Described rather than named: "night market from the gate", not "Love from Above".
        before = name[: found.start()].split()
        if len(before) > 1 and before[-1][0].islower() and before[-1].lower() not in NOT_A_WAY:
            name = name[: found.start()]
            break
    return name.strip(" ,;:،؛-–—") or title.strip()


def maps_search(where: str, google_id: str = "") -> str:
    """An address as a link that opens in maps, the phone's own app included.
    With Google's id for the place it opens that one, whatever else has the name."""
    link = f"https://www.google.com/maps/search/?api=1&query={quote(where)}"
    return f"{link}&query_place_id={google_id}" if google_id else link


GOOGLE_MAPS = re.compile(
    r"https?://(?:(?:www\.)?google\.[a-z.]{2,6}/maps\b|maps\.google\.[a-z.]{2,6}(?:/|\?|$)"
    r"|maps\.app\.goo\.gl/|goo\.gl/maps/)",
    re.IGNORECASE,
)
# A link to a bare spot: Google shows its numbers there, not the place.
BARE_SPOT = re.compile(
    r"(?:[?&](?:q|query|ll|center)=|/maps/(?:search/|place/|@))"
    r"-?\d{1,2}(?:\.\d+)?(?:,|%2C)(?:\+|%20)*-?\d{1,3}(?:\.\d+)?(?:[/&?#,]|$)",
    re.IGNORECASE,
)
# What maps apps call a spot nobody named: searching for it finds nothing.
UNNAMED = {
    "dropped pin", "pinned location", "unnamed road", "repère placé", "lieu épinglé",
    "chemin sans nom", "marcador", "marcador colocado", "ubicación marcada", "calle sin nombre",
    "دبوس تم إدراجه", "موقع محدد", "طريق بدون اسم",
}  # fmt: skip


def _only_named(link: str) -> bool:
    """A link to a place by its name alone, which Google opens as an empty page."""
    return bool(GOOGLE_MAPS.match(link or "")) and "/maps/place/" in link and "data=" not in link


def spare_link(tip: Tip) -> bool:
    """Not worth showing beside "Open in maps", which goes there or does better."""
    google = bool(GOOGLE_MAPS.match(tip.link or ""))
    known = tip.google_place_id or place_id_in(tip.link)
    return bare_spot(tip.link) or _only_named(tip.link) or (google and bool(known))


def bare_spot(link: str) -> bool:
    """A link that says no more than the pin does."""
    return bool(BARE_SPOT.search(link or "") or SPOTS[3].search(link or ""))


def map_link(tip: Tip) -> str:
    """Opens the place itself in Google Maps: the owner's own link to it there,
    else a search by its name, and by its spot only when it has no real name."""
    google_id = tip.google_place_id or place_id_in(tip.link)
    if GOOGLE_MAPS.match(tip.link) and not BARE_SPOT.search(tip.link):
        # Google's id is surer than a link that names the place, and a link cut
        # off or without its data opens nothing.
        broken = _only_named(tip.link) or len(tip.link) == LONGEST_LINK
        if "/maps/place/" not in tip.link or not (google_id or broken):
            return tip.link
    named = any(c.isalpha() for c in tip.title) and tip.title.strip().lower() not in UNNAMED
    title = tip.title if google_id else search_name(tip.title)
    if not google_id and HOLDS_WAY.search(title):
        # In quotes it is read as a name, and not as a way from one place to another.
        title = f'"{title.replace(chr(34), " ").strip()}"'
    where = ", ".join(p for p in (title, tip.city, countries.name(tip.country)) if p)
    if not named and tip.lat is not None and tip.lng is not None:
        where = f"{tip.lat},{tip.lng}"
    return maps_search(where, google_id)


def save(user, data: dict, pk=None) -> Tip:
    """Add a starred place, or change one. A map link that carries the spot
    fills in the pin when none is given, and Google's id for the place too."""
    data = dict(data)
    link = str(data.get("link") or "").strip()
    if link:
        if found := place_id_in(link):
            data.setdefault("google_place_id", found)
        data["link"] = short_link(link)
    if pk is not None and "link" in data and "google_place_id" not in data:
        # Another link: the id that came with the old one goes with it.
        old = Tip.objects.filter(pk=pk, author=user).first()
        if old and old.google_place_id and old.link != data["link"]:
            if place_id_in(old.link) == old.google_place_id:
                data["google_place_id"] = ""
    if data.get("lat") in ("", None) and data.get("lng") in ("", None):
        spot = spot_in(link)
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


def mine(user) -> set[int]:
    """The ids of the places the user has starred: for "you have this"."""
    return set(
        Tip.objects.filter(author=user, spot__isnull=False).values_list("spot_id", flat=True)
    )


def from_friend(user, pk) -> Tip:
    """Someone else's tip the user may read, to save for themselves."""
    found = tips.visible(user).exclude(author=user).filter(pk=pk).first()
    if found is None:
        raise TipError(_("No such tip."))
    return found


def from_link(token: str, code: str) -> Tip:
    """A place on a list shared by link, by the code the page gives it."""
    found = None
    if token and len(token) >= 20 and code:
        found = Tip.objects.filter(wall.real("author"), lists__token=token, spot__code=code).first()
    if found is None:
        raise TipError(_("That place is no longer on the list."))
    return found


def save_from(user, source: Tip) -> tuple[Tip, bool]:
    """Star for yourself a place someone else has, in one go. What comes
    across is the place: its name, where it is, its kind and link. Their
    words, private note and who told them stay theirs. It starts as
    somewhere you want to go, with their name as who recommended it, which
    only you see. Having it already is not an error: (yours, False)."""
    if source.author_id == user.pk:
        return source, False
    if source.spot_id:
        have = Tip.objects.filter(author=user, spot_id=source.spot_id).first()
        if have is not None:
            return have, False
    with transaction.atomic():
        if source.spot_id is None:  # from before places were shared
            source.spot = Spot.objects.create(**tips._spot_details(source))
            source.save(update_fields=["spot"])
        made = tips.add_tip(
            user,
            country=source.country,
            title=source.title,
            kind=source.kind,
            city=source.city,
            link=source.link,
            lat=source.lat,
            lng=source.lng,
            google_place_id=source.google_place_id,
            been=False,
            recommended_by=source.author.person.name,
            spot=source.spot,
        )
    return made, True


def also(user, own) -> dict[int, list[str]]:
    """For the user's places: the friends who recommend the same one, by
    place. Only tips the user may already read count, so starring a place
    tells nobody anything; there is no count of the rest."""
    spots = {t.spot_id: t.pk for t in own if t.spot_id}
    out: dict[int, list[str]] = {}
    if not spots:
        return out
    theirs = tips.visible(user).exclude(author=user).filter(spot_id__in=spots)
    for tip in theirs.select_related("author__person"):
        out.setdefault(spots[tip.spot_id], []).append(tip.author.person.name)
    return {pk: sorted(set(names)) for pk, names in out.items()}


def places(user):
    return (
        Tip.objects.filter(author=user).prefetch_related("lists", "adventures").order_by("-created")
    )


def place_dict(tip: Tip, also=()) -> dict:
    """A starred place as its owner sees it. `also`: friends who recommend it."""
    return {
        # Not the one already named as who recommended it.
        "also": [name for name in also if name != tip.recommended_by],
        "id": tip.pk,
        "title": tip.title,
        "city": tip.city,
        "country": tip.country,
        "country_name": countries.name(tip.country),
        "kind": tip.kind,
        "kind_label": str(tips.KINDS[tip.kind]),
        "note": tip.body,
        "link": tip.link,
        "bare_link": spare_link(tip),
        "map_link": map_link(tip),
        "google_place_id": tip.google_place_id,
        "lat": tip.lat,
        "lng": tip.lng,
        "been": tip.been,
        "recommended_by": tip.recommended_by,
        "private_note": tip.private_note,
        "lists": [x.pk for x in tip.lists.all()],
        # The owner's own adventures it is linked to: theirs alone.
        "adventures": [
            {
                "id": a.code,
                "title": a.title,
                "url": reverse("travel:adventure_detail", args=[a.code]),
            }
            for a in tip.adventures.all()
            if a.owner_id == tip.author_id
        ],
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
    if found is None or wall.is_test(found.owner):
        return None  # anyone may open a link, so a made-up account's goes nowhere
    return {
        "name": found.name,
        "intro": found.intro,
        "by": found.owner.person.name,
        "places": [
            {
                "id": n,
                "spot": tip.spot.code if tip.spot_id else "",
                "title": tip.title,
                "city": tip.city,
                "country": tip.country,
                "country_name": countries.name(tip.country),
                "kind": tip.kind,
                "kind_label": str(tips.KINDS[tip.kind]),
                "note": tip.body,
                "link": "" if spare_link(tip) else tip.link,
                "map_link": map_link(tip),
                "lat": tip.lat,
                "lng": tip.lng,
                "been": tip.been,
            }
            for n, tip in enumerate(
                found.places.select_related("spot").order_by("city", "title"), 1
            )
        ],
    }


def export_for(user) -> list[dict]:
    """The person's lists, for the account export: the places in full are
    under "tips". Whether a list has a link, never the link itself."""
    return [
        {
            "name": found.name,
            "intro": found.intro,
            "shared_by_link": bool(found.token),
            "created": found.created,
            "places": [
                {"name": t.title, "city": t.city, "country": t.country} for t in found.places.all()
            ],
        }
        for found in lists(user)
    ]

"""Travel history: where someone has been, what share of the world that is,
and how it compares with a friend's.

A country counts when it was ticked by hand, when a city in it was added,
or when one of the person's own confirmed stays there has started. The
last kind isn't stored: it follows the plans, so a trip taken shows up here
by itself.

Sharing is off until switched on (Profile.history_sharing). Switched on,
the people the owner lets follow them see the countries and cities, never
the notes or years."""

import re
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from . import capitals, countries
from .areas import KM2
from .models import Follow, Profile, Status, Stay
from .models_history import VisitedCity, VisitedCountry

LIVED, VISITED = VisitedCountry.Status.LIVED, VisitedCountry.Status.VISITED
MAX_CITIES = 2000
# The land that can be ticked, without Antarctica: nobody's holiday should need it.
LAND = sum(km2 for code, km2 in KM2.items() if countries.listed(code) and code != "AQ")


class HistoryError(Exception):
    pass


@dataclass
class Been:
    code: str
    status: str = VISITED
    year: int | None = None
    note: str = ""
    added: bool = False  # ticked by hand, so it can be unticked
    from_plans: bool = False
    cities: list = field(default_factory=list)  # names


def _past_stays(user):
    return Stay.objects.filter(
        person__user=user, status=Status.CONFIRMED, start_date__lte=timezone.localdate()
    ).select_related("place")


def countries_of(user) -> dict[str, Been]:
    out: dict[str, Been] = {}
    for row in VisitedCountry.objects.filter(user=user):
        if row.country in countries.ALL:
            out[row.country] = Been(row.country, row.status, row.year, row.note, added=True)
    for city in cities_of(user):
        code = city["country"]
        if code in countries.ALL:
            been = out.setdefault(code, Been(code))
            been.from_plans = been.from_plans or city["from_plans"]
            if city["name"] not in been.cities:
                been.cities.append(city["name"])
    # "United Kingdom", ticked before it was counted as four countries, stands
    # only until one of the four is known.
    for whole in set(out) - countries.tidy(out):
        del out[whole]
    return out


def cities_of(user) -> list[dict]:
    """Cities added by hand and the places of stays already begun, once each."""
    seen: dict[int, dict] = {}
    for row in VisitedCity.objects.filter(user=user).select_related("place"):
        seen[row.place_id] = _city(row.place, row.pk, False)
    for stay in _past_stays(user):
        seen.setdefault(stay.place_id, _city(stay.place, None, True))
    return sorted(seen.values(), key=lambda c: (countries.sort_key(c["country"]), c["name"]))


def _city(place, pk, from_plans) -> dict:
    return {
        "id": pk,
        "name": place.city or place.name,
        "country": countries.part_at(place.country, place.lat, place.lng),
        "lat": place.lat,
        "lng": place.lng,
        "from_plans": from_plans,
    }


def codes_of(user) -> set[str]:
    return set(countries_of(user))


# --- Numbers -----------------------------------------------------------------


def stats(codes) -> dict:
    """How much of the world a set of country codes is."""
    codes = countries.tidy(codes)
    sovereign = {c for c in codes if countries.ALL[c].sovereign}
    by = []
    for key, label in countries.CONTINENTS.items():
        here = {c for c in codes if countries.ALL[c].continent == key}
        total = countries.PER_CONTINENT[key]
        if total or here:
            by.append(
                {
                    "key": key,
                    "name": label,
                    "been": len(here & sovereign),
                    "total": total,
                    "places": len(here),
                }
            )
    return {
        "places": len(codes),  # countries and territories
        "countries": len(sovereign),
        "territories": len(codes) - len(sovereign),
        "world": countries.WORLD,
        "percent": round(100 * len(sovereign) / countries.WORLD),
        "continents": sum(1 for row in by if row["places"]),
        "by_continent": by,
    }


def extent(user) -> dict:
    """The share of the world's land in the countries someone has been to, so
    Brazil counts for more than Luxembourg, and how many capitals they've seen."""
    codes = countries.tidy(codes_of(user))
    seen = {c["country"] for c in cities_of(user) if capitals.capital_of(c["country"], c["name"])}
    return {
        "land_percent": round(100 * sum(KM2.get(c, 0) for c in codes if c != "AQ") / LAND, 2),
        "capital_cities": len(seen),
    }


def compare(mine, theirs) -> dict:
    """Two people's countries side by side: what they share, what each could
    show the other, and how much of the world they cover between them."""
    mine, theirs = countries.tidy(mine), countries.tidy(theirs)
    both, either = mine & theirs, mine | theirs
    return {
        "both": sorted(both),
        "only_mine": sorted(mine - theirs),
        "only_theirs": sorted(theirs - mine),
        # Of everywhere either has been, the share both have: 100 is the same list.
        "alike": round(100 * len(both) / len(either)) if either else 0,
        "together": stats(either),
    }


# --- Who sees it -------------------------------------------------------------


def shares(user) -> bool:
    return user.profile.history_sharing == Profile.HistorySharing.FOLLOWERS


def can_see(viewer, owner) -> bool:
    if viewer.pk == owner.pk:
        return True
    return (
        shares(owner)
        and Follow.objects.filter(
            follower=viewer, followed=owner, status=Follow.Status.APPROVED
        ).exists()
    )


def friends(user) -> list[dict]:
    """Everyone whose history this person may see, compared with their own."""
    mine = codes_of(user)
    follows = Follow.objects.filter(
        follower=user,
        status=Follow.Status.APPROVED,
        followed__profile__history_sharing=Profile.HistorySharing.FOLLOWERS,
    ).select_related("followed__person")
    rows = []
    for f in follows:
        theirs = codes_of(f.followed)
        if not theirs:
            continue
        c = compare(mine, theirs)
        rows.append(
            {
                "user": f.followed,
                "count": stats(theirs)["places"],
                "both": len(c["both"]),
                "new_to_me": len(c["only_theirs"]),
                "alike": c["alike"],
                "together": c["together"]["countries"],
                "together_percent": c["together"]["percent"],
            }
        )
    return sorted(rows, key=lambda r: (-r["alike"], -r["both"], r["user"].username))


def waiting(user) -> int:
    """How many people this person follows keep their history to themselves
    or have none: said on the page so an empty list makes sense."""
    total = Follow.objects.filter(follower=user, status=Follow.Status.APPROVED).count()
    return total - len(friends(user))


# --- Changes -----------------------------------------------------------------


def _check(code: str) -> str:
    code = (code or "").strip().upper()
    if code not in countries.ALL:
        raise HistoryError(_("That isn't a country or territory we know."))
    return code


@transaction.atomic
def set_countries(user, codes) -> tuple[int, int]:
    """Make the hand-ticked list exactly `codes`. Returns (added, removed).
    Countries that come from plans or cities stay whatever is sent."""
    wanted = countries.tidy(_check(c) for c in codes)
    have = set(VisitedCountry.objects.filter(user=user).values_list("country", flat=True))
    VisitedCountry.objects.filter(user=user, country__in=have - wanted).delete()
    VisitedCountry.objects.bulk_create(
        [VisitedCountry(user=user, country=c) for c in sorted(wanted - have)]
    )
    return len(wanted - have), len(have - wanted)


def describe(user, code, status=None, year=None, note=None, lower=True) -> VisitedCountry:
    """Say more about one country: lived there, the first year, a note."""
    code = _check(code)
    row, _new = VisitedCountry.objects.get_or_create(user=user, country=code)
    if _new and countries.iso(code) != code:
        # One of the four is known now: the old "United Kingdom" tick has done its work.
        VisitedCountry.objects.filter(user=user, country=countries.iso(code)).delete()
    if status is not None:
        if status not in VisitedCountry.Status.values:
            raise HistoryError(_("Pick visited or lived there."))
        # Having lived somewhere outlasts a later "visited": only `lower` takes it back.
        if lower or _new or status == VisitedCountry.Status.LIVED:
            row.status = status
    if year is not None:
        year = year or None
        if year and not 1900 <= year <= timezone.localdate().year:
            raise HistoryError(_("That year doesn't look right."))
        row.year = year
    if note is not None:
        row.note = note.strip()[:200]
    row.save()
    return row


def remove(user, code):
    VisitedCountry.objects.filter(user=user, country=_check(code)).delete()


_SPLIT = re.compile(r"[\n;]+|,(?![^(]*\))")  # commas inside (brackets) belong to a note
_ENTRY = re.compile(r"^(.*?)\s*\((.+)\)\s*$")


@transaction.atomic
def import_text(user, text: str) -> tuple[list[str], list[str]]:
    """Add countries from a pasted list: one a line or comma-separated, by
    name or code, each optionally with a note in brackets ("Sweden
    (Stockholm)"). Returns (codes added or already there, lines not
    understood)."""
    found, unknown = [], []
    for raw in _SPLIT.split(text or ""):
        entry = raw.strip().lstrip("-*•· ").strip()
        if not entry:
            continue
        match = _ENTRY.match(entry)
        name, note = (match.group(1), match.group(2)) if match else (entry, "")
        code = countries.find_history(name)
        if code is None or not countries.listed(code):
            unknown.append(entry[:60])
            continue
        row, made = VisitedCountry.objects.get_or_create(user=user, country=code)
        if note and not row.note:
            row.note = note.strip()[:200]
            row.save(update_fields=["note"])
        found.append(code)
    return found, unknown[:20]


def add_city(user, place) -> VisitedCity:
    if VisitedCity.objects.filter(user=user).count() >= MAX_CITIES:
        raise HistoryError(_("That's a lot of cities. Remove one before adding more."))
    row, _new = VisitedCity.objects.get_or_create(user=user, place=place)
    return row


def remove_city(user, pk):
    VisitedCity.objects.filter(user=user, pk=pk).delete()


def set_sharing(user, on: bool):
    choices = Profile.HistorySharing
    Profile.objects.filter(user=user).update(
        history_sharing=choices.FOLLOWERS if on else choices.PRIVATE
    )
    user.profile.history_sharing = choices.FOLLOWERS if on else choices.PRIVATE


# --- Export ------------------------------------------------------------------


def export_for(user) -> dict:
    return {
        "shared_with_followers": shares(user),
        "countries": [
            {
                "country": b.code,
                "name": countries.name(b.code),
                "status": b.status,
                "year": b.year,
                "note": b.note,
                "from_plans": b.from_plans,
            }
            for b in countries_of(user).values()
        ],
        "cities": [
            {"name": c["name"], "country": c["country"]}
            for c in cities_of(user)
            if not c["from_plans"]
        ],
    }

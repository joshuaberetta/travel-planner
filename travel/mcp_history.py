"""Connector tools for travel history: where the user has been.

An assistant can read the list and the numbers, add or remove countries and
cities, and compare with a friend who shares theirs. Whether the user's own
list is shared stays a choice made in the web app.
"""

from django.contrib.auth import get_user_model

from . import countries, history, leaderboard
from .geocoding import get_or_create_place
from .mcp import DRY_RUN, INVALID_PARAMS, RpcError, Tool, _int, _place_or_error, _schema, _text
from .models_history import VisitedCountry
from .pages import url
from .services import ServiceError, preview


def _names(codes) -> list[str]:
    return sorted(countries.name(c) for c in codes)


def _get(user, arguments: dict, channel: str = "mcp") -> dict:
    been = history.countries_of(user)
    return {
        "numbers": history.stats(been),
        "countries": [
            {
                "country": countries.name(b.code),
                "code": b.code,
                "continent": countries.CONTINENTS[countries.ALL[b.code].continent],
                "status": b.status,
                "first_year": b.year,
                "note": b.note,
                "cities": b.cities,
                "from_plans": b.from_plans,
            }
            for b in sorted(been.values(), key=lambda b: countries.name(b.code))
        ],
        "shared_with_followers": history.shares(user),
        "friends": [
            {
                "name": row["user"].person.name,
                "username": row["user"].username,
                "places": row["count"],
                "in_common": row["both"],
                "new_to_you": row["new_to_me"],
                "alike_percent": row["alike"],
                "world_percent_together": row["together_percent"],
            }
            for row in history.friends(user)
        ],
        "url": url("history"),
        "hint": (
            "Countries from the user's own past stays count by themselves (from_plans). "
            "The world is 198 countries: the 195, with the United Kingdom counted as "
            "England, Scotland, Wales and Northern Ireland. Territories are listed but "
            "not in the percentage. get_leaderboard has the share of the world's land. "
            "Sharing the list is switched on or off in the web app."
        ),
    }


def _leaderboard(user, arguments: dict, channel: str = "mcp") -> dict:
    found = leaderboard.board(user)
    return {
        "you": {
            row["key"]: {
                "value": row["value"],
                "among_friends": row["friends"],
                "among_all_travellers": row["all"],
                "standing": row["tier_label"],
            }
            for row in found["metrics"]
        },
        "badge": found["badge"]["text"] if found["badge"] else "",
        "friends": [
            {
                "name": row["user"].person.name,
                "you": row["me"],
                "world_percent": row["world"],
                "countries": row["countries"],
                "continents": row["continents"],
                "capitals": row["capitals"],
                "lived": row["lived"],
            }
            for row in sorted(found["people"], key=lambda r: (-r["world"], -r["countries"]))
        ],
        "travellers_counted": found["field"],
        "url": url("leaderboard"),
        "hint": (
            "world is the share of the world's land (without Antarctica) in the countries "
            "the user has been to. friends are the user and the people who share their "
            "history with them. Everyone else is only counted: a position among all "
            f"travellers is given once there are {leaderboard.MIN_FIELD} of them, never a name."
        ),
    }


def _compare(user, arguments: dict, channel: str = "mcp") -> dict:
    name = _text(arguments, "username").lstrip("@")
    other = get_user_model().objects.filter(username__iexact=name).first() if name else None
    if other is None or other.pk == user.pk or not history.can_see(user, other):
        raise RpcError(
            INVALID_PARAMS,
            "No shared travel history for that username (see friends in get_travel_history)",
        )
    c = history.compare(history.codes_of(user), history.codes_of(other))
    return {
        "with": other.person.name,
        "alike_percent": c["alike"],
        "both": _names(c["both"]),
        "only_you": _names(c["only_mine"]),
        "only_them": _names(c["only_theirs"]),
        "together": c["together"],
        "url": url("history_compare", other.username),
    }


def _code(text: str, whole=False) -> str:
    code = countries.find_history(text)
    if code is None:
        raise ServiceError("Unknown country", {"countries": [f"Don't know a country {text!r}."]})
    if not countries.listed(code) and not whole:
        parts = ", ".join(countries.name(c) for c in countries.SPLIT[code])
        raise ServiceError(
            "Which part?",
            {"countries": [f"{countries.name(code)} is counted as its countries here: {parts}."]},
        )
    return code


def _add(user, arguments: dict, channel: str = "mcp") -> dict:
    listed = arguments.get("countries") or []
    cities = arguments.get("cities") or []
    if not isinstance(listed, list) or not isinstance(cities, list) or not (listed or cities):
        raise RpcError(INVALID_PARAMS, "Give countries and/or cities, each a list of names")
    if len(listed) > 250 or len(cities) > 50:
        raise RpcError(INVALID_PARAMS, "At most 250 countries and 50 cities at a time")
    status = _text(arguments, "status") or None
    year = _int(arguments, "first_year")
    note = arguments.get("note")
    if (year or isinstance(note, str)) and len(listed) != 1:
        raise RpcError(INVALID_PARAMS, "first_year and note go with exactly one country")

    def run():
        try:
            given = [(str(c), _code(str(c))) for c in listed]
            codes = list(dict.fromkeys(code for _name, code in given))
            # "England" and "Wales" are one entry here: say so instead of listing it twice.
            merged = {}
            for name, code in given:
                if name.strip().casefold() not in (
                    countries.name(code).casefold(),
                    code.casefold(),
                ):
                    merged.setdefault(countries.name(code), []).append(name.strip())
            kept = []
            for code in codes:
                before = VisitedCountry.objects.filter(user=user, country=code).first()
                was_lived = before is not None and before.status == VisitedCountry.Status.LIVED
                history.describe(
                    user, code, status, year, note if isinstance(note, str) else None, lower=False
                )
                if was_lived and status == VisitedCountry.Status.VISITED:
                    kept.append(countries.name(code))
            added = []
            for query in cities:
                found = _place_or_error(str(query))
                place = get_or_create_place(
                    {
                        "place_id": found.place_id,
                        "name": found.name,
                        "city": found.city,
                        "country": found.country,
                        "lat": found.lat,
                        "lng": found.lng,
                        "source": found.source,
                        "source_id": found.source_id,
                    }
                )
                history.add_city(user, place)
                added.append(f"{place.city or place.name}, {countries.name(place.country)}")
        except history.HistoryError as exc:
            raise ServiceError(str(exc), {"__all__": [str(exc)]}) from exc
        return {
            "dry_run": bool(arguments.get("dry_run")),
            "countries": _names(codes),
            "counted_as": {name: sorted(set(parts)) for name, parts in merged.items()},
            "kept_as_lived": sorted(kept),
            "cities": added,
            "numbers": history.stats(history.codes_of(user)),
            "url": url("history"),
        }

    return preview(run) if arguments.get("dry_run") else run()


def _remove(user, arguments: dict, channel: str = "mcp") -> dict:
    country, city = _text(arguments, "country"), _text(arguments, "city")
    if bool(country) == bool(city):
        raise RpcError(INVALID_PARAMS, "Give a country or a city, one of them")

    def run():
        note = ""
        if country:
            code = _code(country, whole=True)
            if not VisitedCountry.objects.filter(user=user, country=code).exists():
                why = "isn't on the list"
                if code in history.codes_of(user):
                    why = "comes from a past stay or a city, so it stays while that does"
                raise ServiceError("Not removed", {"country": [f"{countries.name(code)} {why}."]})
            history.remove(user, code)
            gone = countries.name(code)
            if code in history.codes_of(user):
                note = (
                    f"The tick is gone, but {gone} is still counted: a past stay or an "
                    "added city there keeps it on the list. Remove the city too if the "
                    "user has not been."
                )
        else:
            mine = [
                c
                for c in history.cities_of(user)
                if c["id"] is not None and c["name"].lower() == city.lower()
            ]
            if not mine:
                raise ServiceError("Not removed", {"city": [f"No added city called {city!r}."]})
            history.remove_city(user, mine[0]["id"])
            gone = mine[0]["name"]
        return {
            "dry_run": bool(arguments.get("dry_run")),
            "removed": gone,
            **({"note": note} if note else {}),
            "numbers": history.stats(history.codes_of(user)),
        }

    return preview(run) if arguments.get("dry_run") else run()


NAMES = {"type": "array", "items": {"type": "string"}}

TOOLS = [
    Tool(
        name="get_travel_history",
        title="Where the user has been",
        description=(
            "The countries, territories and cities the user has been to, how much of "
            "the world that is (by continent too), and how it compares with each "
            "friend who shares theirs."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_get,
        read_only=True,
    ),
    Tool(
        name="get_leaderboard",
        title="How much of the world the user has covered",
        description=(
            "The user's travel standing: share of the world's land covered, and countries, "
            "continents, capital cities and countries lived in, each with their position "
            "among friends who share their history and, without names, among all travellers."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_leaderboard,
        read_only=True,
    ),
    Tool(
        name="compare_travel_history",
        title="Compare where the user and a friend have been",
        description=(
            "Side by side with someone the user follows who shares their history: "
            "countries both have been to, those only one has, how alike the lists are, "
            "and how much of the world they cover together."
        ),
        input_schema=_schema({"username": {"type": "string"}}, ("username",)),
        scope="read",
        run=_compare,
        read_only=True,
    ),
    Tool(
        name="add_visited",
        title="Add places the user has been",
        description=(
            "Add countries or territories (by name or two-letter code) and cities to "
            "the user's travel history. A city adds its country. status says whether "
            "they visited or lived there; first_year and note go with a single "
            "country. Adding one already there changes nothing but what is given."
        ),
        input_schema=_schema(
            {
                "countries": NAMES,
                "cities": NAMES,
                "status": {"type": "string", "enum": list(VisitedCountry.Status.values)},
                "first_year": {"type": "integer"},
                "note": {"type": "string"},
                "dry_run": DRY_RUN,
            }
        ),
        scope="write",
        read_only=False,
        run=_add,
        destructive=True,
    ),
    Tool(
        name="remove_visited",
        title="Remove a place from the user's travel history",
        description=(
            "Take a country or an added city off the list. A country that comes from "
            "one of the user's past stays stays for as long as that stay does."
        ),
        input_schema=_schema(
            {"country": {"type": "string"}, "city": {"type": "string"}, "dry_run": DRY_RUN}
        ),
        scope="write",
        read_only=False,
        destructive=True,
        run=_remove,
    ),
]

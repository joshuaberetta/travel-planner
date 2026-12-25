"""The leaderboard: how much of the world someone has covered, set beside
their friends and, without names, beside everyone on the site.

Five numbers come from travel history: the share of the world's land in the
countries they've been to (so Brazil counts for more than Luxembourg), and
how many countries, continents, capital cities and countries lived in.

Who sees what: the board with names is the person and the people who share
their history with them, which they could already look at. Everyone else is
only counted. A place "among all travellers" is a position and the size of
the field, shown once the field is big enough that it says nothing about
any one person."""

from dataclasses import asdict, dataclass
from math import ceil

from django.core.cache import cache
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import capitals, countries, history, wall
from .areas import KM2
from .models import Status, Stay
from .models_history import VisitedCity, VisitedCountry

# The land that can be ticked, without Antarctica: nobody's holiday should need it.
LAND = sum(km2 for code, km2 in KM2.items() if countries.listed(code) and code != "AQ")
MIN_FIELD = 20  # below this many travellers, a place among them could point at someone
CACHE_KEY, CACHE_SECONDS = "leaderboard:scores:v1", 600

METRICS = {
    "world": _l("World covered"),
    "countries": _l("Countries"),
    "continents": _l("Continents"),
    "capitals": _l("Capital cities"),
    "lived": _l("Countries lived in"),
}


@dataclass(frozen=True)
class Score:
    world: float = 0.0  # percent of the world's land
    countries: int = 0
    continents: int = 0
    capitals: int = 0
    lived: int = 0

    @property
    def any(self) -> bool:
        return self.countries > 0 or self.world > 0

    def of(self, metric: str):
        return getattr(self, metric)


def score_of(codes, lived=(), cities=()) -> Score:
    """`codes`: history codes; `lived`: those lived in; `cities`: (code, name)."""
    codes = countries.tidy(codes)
    lived = countries.tidy(lived) & codes
    km2 = sum(KM2.get(c, 0) for c in codes if c != "AQ")
    # An old "United Kingdom" tick: one country, somewhere in it.
    counted = {c for c in codes if countries.ALL[c].sovereign}
    return Score(
        world=round(100 * km2 / LAND, 2),
        countries=len(counted),
        continents=len({countries.ALL[c].continent for c in codes}),
        capitals=len({code for code, name in cities if capitals.capital_of(code, name)}),
        lived=len(lived & counted),
    )


def score(user) -> Score:
    been = history.countries_of(user)
    return score_of(
        been,
        [c for c, b in been.items() if b.status == VisitedCountry.Status.LIVED],
        [(c["country"], c["name"]) for c in history.cities_of(user)],
    )


def _everyone() -> dict[int, Score]:
    """Every traveller's score, from three queries."""
    codes: dict[int, set] = {}
    lived: dict[int, set] = {}
    cities: dict[int, list] = {}
    for user, code, status in VisitedCountry.objects.values_list("user_id", "country", "status"):
        if code in countries.ALL:
            codes.setdefault(user, set()).add(code)
            if status == VisitedCountry.Status.LIVED:
                lived.setdefault(user, set()).add(code)
    seen = [
        (row.user_id, row.place)
        for row in VisitedCity.objects.select_related("place").only("user_id", "place")
    ] + [
        (stay.person.user_id, stay.place)
        for stay in Stay.objects.filter(
            person__user__isnull=False,
            status=Status.CONFIRMED,
            start_date__lte=timezone.localdate(),
        ).select_related("place", "person")
    ]
    for user, place in seen:
        code = countries.part_at(place.country, place.lat, place.lng)
        if code in countries.ALL:
            codes.setdefault(user, set()).add(code)
            cities.setdefault(user, []).append((code, place.city or place.name))
    out = {u: score_of(c, lived.get(u, ()), cities.get(u, ())) for u, c in codes.items()}
    return {u: s for u, s in out.items() if s.any}


def everyone(fresh=False) -> dict[int, Score]:
    found = None if fresh else cache.get(CACHE_KEY)
    if found is None:
        found = {u: asdict(s) for u, s in _everyone().items()}
        cache.set(CACHE_KEY, found, CACHE_SECONDS)
    return {int(u): Score(**s) for u, s in found.items()}


def place(value, others) -> tuple[int, int]:
    """(position, field): first is 1, and people level with each other share
    the better position."""
    others = list(others)
    return 1 + sum(1 for v in others if v > value), len(others)


def tier(position: int, field: int) -> str:
    """The best thing to say about a position: "top5", "top10", "top10pc",
    "top25pc" or nothing. Small fields say nothing."""
    if field < MIN_FIELD:
        return ""
    if position <= 5:
        return "top5"
    if position <= 10:
        return "top10"
    share = ceil(100 * position / field)
    return "top10pc" if share <= 10 else "top25pc" if share <= 25 else ""


TIERS = {
    "top5": _l("Top 5"),
    "top10": _l("Top 10"),
    "top10pc": _l("Top 10%"),
    "top25pc": _l("Top quarter"),
}
_ORDER = list(TIERS)


def show(metric: str, value) -> str:
    if metric != "world":
        return str(value)
    if 0 < value < 0.1:
        return "<0.1%"
    return f"{round(value, 1):g}%"


def board(user) -> dict:
    """What the page and an assistant show: the person's numbers, where each
    puts them, and the people they can see, ranked."""
    mine = score(user)
    # Made-up accounts and real people are ranked apart, each among their own.
    apart = wall.other_side_ids(user)
    field = {u: s for u, s in everyone().items() if u not in apart}
    field[user.pk] = mine  # their own is fresh, whatever the cache holds
    people = [(user, mine)] + [(row["user"], score(row["user"])) for row in history.friends(user)]
    people = [(u, s) for u, s in people if s.any or u.pk == user.pk]
    metrics, best = [], None
    for key, label in METRICS.items():
        value = mine.of(key)
        position, size = place(value, [s.of(key) for s in field.values()])
        among, friends = place(value, [s.of(key) for _u, s in people])
        named = tier(position, size) if value else ""
        row = {
            "key": key,
            "label": str(label),
            "value": value,
            "shown": show(key, value),
            "all": {"position": position, "of": size} if size >= MIN_FIELD and value else None,
            "friends": {"position": among, "of": friends} if friends > 1 and value else None,
            "tier": named,
            "tier_label": str(TIERS[named]) if named else "",
        }
        metrics.append(row)
        if named and (best is None or _ORDER.index(named) < _ORDER.index(best["tier"])):
            best = row
    return {
        "score": asdict(mine),
        "metrics": metrics,
        "badge": (
            {
                "metric": best["key"],
                "tier": best["tier"],
                "text": _("%(tier)s for %(what)s")
                % {"tier": best["tier_label"], "what": _HEADLINES[best["key"]]},
            }
            if best
            else None
        ),
        "field": len(field) if len(field) >= MIN_FIELD else None,
        "min_field": MIN_FIELD,
        "people": [
            {"user": u, "me": u.pk == user.pk, **asdict(s), "world_shown": show("world", s.world)}
            for u, s in people
        ],
        "totals": {"countries": countries.WORLD, "capitals": capitals.TOTAL, "continents": 7},
    }


_HEADLINES = {
    "world": _l("world covered"),
    "countries": _l("countries visited"),
    "continents": _l("continents visited"),
    "capitals": _l("capital cities"),
    "lived": _l("countries lived in"),
}

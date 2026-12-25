"""Demand: where travellers on here are heading, and when, as totals.

Built from the stays people with accounts have planned from today on.
Every figure is a count of travellers, and any group smaller than
INSIGHTS_MIN_GROUP is left out altogether, so no row can be traced to a
person. No names, dates of a single trip or exact places leave here: the
finest grain is a city in a month.

For the owner's own use (where to look for providers, what to research).
The privacy policy says data isn't sold; it would have to say otherwise,
and people be told, before any of this is given to someone else.
"""

from datetime import timedelta
from statistics import median

from django.conf import settings
from django.utils import timezone

from . import countries, wall
from .models import DemandWeek, Stay

MONTHS = 6


def _month(day) -> str:
    return f"{day.year}-{day.month:02d}"


def _months(today, n: int) -> list[str]:
    out, year, month = [], today.year, today.month
    for _ in range(n):
        out.append(f"{year}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def demand(now=None, months: int = MONTHS, least: int | None = None) -> dict:
    now = now or timezone.now()
    today = now.date()
    least = max(2, settings.INSIGHTS_MIN_GROUP if least is None else least)
    span = _months(today, months)
    stays = (
        Stay.objects.filter(
            wall.real("person__user"),
            person__user__isnull=False,
            person__user__is_active=True,
            end_date__gte=today,
            start_date__lt=today + timedelta(days=31 * months),
        )
        .exclude(place__country="")
        .select_related("place", "person__user__profile__home_base")
    )
    everyone: set[int] = set()
    by_country: dict[str, dict] = {}
    by_city: dict[tuple[str, str], set[int]] = {}
    flows: dict[tuple[str, str], set[int]] = {}
    for s in stays:
        who, place = s.person.user_id, s.place
        everyone.add(who)
        c = by_country.setdefault(
            place.country, {"who": set(), "months": {}, "nights": [], "lead": []}
        )
        c["who"].add(who)
        start = max(s.start_date, today)
        if _month(start) in span:
            c["months"].setdefault(_month(start), set()).add(who)
        c["nights"].append(max((s.end_date - s.start_date).days, 1))
        c["lead"].append(max((s.start_date - s.created.date()).days, 0))
        city = place.city or place.name
        by_city.setdefault((place.country, city), set()).add(who)
        home = getattr(s.person.user.profile, "home_base", None)
        if home and home.country and home.country != place.country:
            flows.setdefault((home.country, place.country), set()).add(who)

    before = _before(today)
    hidden = 0
    rows = []
    for code, c in by_country.items():
        n = len(c["who"])
        if n < least:
            hidden += 1
            continue
        per_month = {}
        for m in span:
            k = len(c["months"].get(m, ()))
            per_month[m] = k if k >= least else None  # too few to show
        was = before.get(code)
        rows.append(
            {
                "country": code,
                "name": countries.name(code),
                "travellers": n,
                "months": per_month,
                "nights": round(median(c["nights"])),
                "lead_days": round(median(c["lead"])),
                "change": n - was if was is not None else None,
            }
        )
    rows.sort(key=lambda r: (-r["travellers"], r["name"]))
    cities = [
        {"city": city, "country": code, "name": countries.name(code), "travellers": len(who)}
        for (code, city), who in by_city.items()
        if len(who) >= least
    ]
    cities.sort(key=lambda r: (-r["travellers"], r["city"]))
    routes = [
        {"from": countries.name(a), "to": countries.name(b), "travellers": len(who)}
        for (a, b), who in flows.items()
        if len(who) >= least
    ]
    routes.sort(key=lambda r: (-r["travellers"], r["from"], r["to"]))
    return {
        "as_of": today.isoformat(),
        "least": least,
        "months": span,
        "travellers": len(everyone) if len(everyone) >= least else None,
        "countries": rows,
        "cities": cities[:40],
        "routes": routes[:40],
        "hidden_countries": hidden,
    }


def _before(today) -> dict[str, int]:
    """Travellers per country as kept about four weeks ago, if anything was."""
    row = DemandWeek.objects.filter(week__lte=today - timedelta(days=21)).order_by("-week").first()
    return (row.figures.get("countries") or {}) if row else {}


def keep(now=None) -> DemandWeek:
    """Store this week's totals per country (only those large enough to show)."""
    now = now or timezone.now()
    monday = now.date() - timedelta(days=now.weekday())
    d = demand(now)
    figures = {
        "travellers": d["travellers"],
        "countries": {r["country"]: r["travellers"] for r in d["countries"]},
    }
    row, _made = DemandWeek.objects.update_or_create(week=monday, defaults={"figures": figures})
    return row


def csv_rows(d: dict) -> list[list]:
    head = ["country", "travellers", "change_4_weeks", "median_nights", "median_lead_days"]
    out = [head + d["months"]]
    for r in d["countries"]:
        out.append(
            [
                r["name"],
                r["travellers"],
                "" if r["change"] is None else r["change"],
                r["nights"],
                r["lead_days"],
                *[("" if r["months"][m] is None else r["months"][m]) for m in d["months"]],
            ]
        )
    return out

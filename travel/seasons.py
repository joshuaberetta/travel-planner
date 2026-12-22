"""The season bank: what each month is like at well-known destinations, and
suggestions drawn from it.

    suggest(user, start, end, ...)   places that suit a stretch of dates
    start_decision / add_option      put suggestions into an undecided plan
    save_research(data, by)          sourced notes from the agent or an assistant
    picks(month)                     a few places for the newsletter

Scoring is plain arithmetic over the notes, shown with its reasons; nothing
here calls a model. The notes are about places, never about people.
"""

from calendar import month_name
from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone

from . import countries, decide, findings, history, tips
from .models import Place
from .models_decide import Decision, Option, OptionStop
from .models_seasons import Destination, SeasonNote
from .seasons_data import STARTER
from .services import ServiceError

TAGS = {
    "city": "Cities",
    "beach": "Beaches",
    "islands": "Islands",
    "hiking": "Hiking",
    "mountains": "Mountains",
    "nature": "Nature",
    "wildlife": "Wildlife",
    "food": "Food",
    "wine": "Wine",
    "culture": "Culture",
    "history": "History",
    "surf": "Surf",
    "diving": "Diving",
    "winter-sports": "Snow",
    "road-trip": "Road trips",
    "no-car": "Easy without a car",
    "walkable": "Walkable",
    "remote-work": "Good for working remotely",
    "nightlife": "Nightlife",
}
# Words in someone's interests or priorities that point at a tag.
HINTS = {
    "car": "no-car", "train": "no-car", "public transport": "no-car", "walk": "walkable",
    "hik": "hiking", "trek": "hiking", "climb": "mountains", "mountain": "mountains",
    "beach": "beach", "sea": "beach", "swim": "beach", "island": "islands", "surf": "surf",
    "div": "diving", "snorkel": "diving", "ski": "winter-sports", "snow": "winter-sports",
    "food": "food", "eat": "food", "restaurant": "food", "wine": "wine", "museum": "culture",
    "art": "culture", "culture": "culture", "histor": "history", "wildlife": "wildlife",
    "safari": "wildlife", "animal": "wildlife", "nature": "nature", "outdoors": "nature",
    "co-work": "remote-work", "cowork": "remote-work", "wifi": "remote-work",
    "remote": "remote-work", "work": "remote-work", "city": "city", "nightlife": "nightlife",
    "road trip": "road-trip", "drive": "road-trip",
}  # fmt: skip
CHEAP_WORDS = ("budget", "cheap", "cost", "afford", "price")
QUIET_WORDS = ("quiet", "crowd", "tourist", "off-season", "low season", "peaceful")

_RATING = {"B": "best", "G": "good", "F": "fair", "A": "avoid"}
_CROWDS = {"q": "quiet", "m": "moderate", "b": "busy"}
_PRICES = {"l": "low", "u": "usual", "h": "high"}
POINTS = {"best": 3.0, "good": 2.0, "fair": 0.5, "avoid": -3.0}
MAX_PICKS = 4
STALE_DAYS = 365


def load_starter(destination=Destination, note=SeasonNote) -> int:
    """Add the starter destinations that are not there yet. Never changes one
    that exists, so researched notes are safe. Takes the model classes so a
    migration can call it."""
    made = 0
    have = set(destination.objects.values_list("name", flat=True))
    for row in STARTER:
        name, country, kind, lat, lng, cost, tags, pitch, climate, ratings, crowds, prices, hi = row
        if name in have:
            continue
        d = destination.objects.create(
            name=name, country=country, kind=kind, lat=lat, lng=lng, cost=cost,
            tags=tags, pitch=pitch, climate=climate, researched_by="starter",
        )  # fmt: skip
        note.objects.bulk_create(
            note(
                destination=d,
                month=m,
                rating=_RATING[ratings[m - 1]],
                crowds=_CROWDS[crowds[m - 1]],
                prices=_PRICES[prices[m - 1]],
                highlight=hi.get(m, ""),
            )
            for m in range(1, 13)
        )
        made += 1
    return made


# --- Reading -------------------------------------------------------------------


def month_days(start: date, end: date) -> dict[int, int]:
    """How many days of start..end fall in each month of the year."""
    if end < start:
        start, end = end, start
    end = min(end, start + timedelta(days=366))
    out: dict[int, int] = {}
    day = start
    while day <= end:
        out[day.month] = out.get(day.month, 0) + 1
        day += timedelta(days=1)
    return out


def wishes(user, decision: Decision | None = None) -> dict:
    """What we know someone likes, from their travel details and priorities:
    tags, and whether cost or quiet matters to them."""
    words = []
    profile = getattr(user, "profile", None)
    if profile is not None:
        words += [profile.interests or "", getattr(profile, "travel_style", "") or ""]
    priorities = decide.priorities_of(decision) if decision else decide.standing(user)
    words += [f"{p.label} {p.note}" for p in priorities if p.weight != "nice"]
    text = " ".join(words).lower()
    tags = sorted({tag for word, tag in HINTS.items() if word in text})
    return {
        "tags": tags,
        "cheap": any(w in text for w in CHEAP_WORDS),
        "quiet": any(w in text for w in QUIET_WORDS),
    }


def note_dict(n: SeasonNote) -> dict:
    return {
        "month": n.month,
        "month_name": month_name[n.month],
        "rating": n.rating,
        "rating_label": n.get_rating_display(),
        "crowds": n.crowds,
        "prices": n.prices,
        "weather": n.weather,
        "highlight": n.highlight,
    }


def destination_dict(d: Destination, months=None) -> dict:
    notes = sorted(d.months.all(), key=lambda n: n.month)
    return {
        "id": d.pk,
        "name": d.name,
        "country": d.country,
        "country_name": countries.name(d.country),
        "kind": d.kind,
        "lat": d.lat,
        "lng": d.lng,
        "pitch": d.pitch,
        "climate": d.climate,
        "tags": [{"key": t, "label": TAGS[t]} for t in d.tags if t in TAGS],
        "cost": d.cost,
        "cost_label": d.get_cost_display(),
        "year": [n.rating for n in notes],
        "months": [note_dict(n) for n in notes if months is None or n.month in months],
        "sources": d.sources,
        "checked": d.checked_at.date().isoformat() if d.checked_at else None,
        "researched_by": d.get_researched_by_display(),
    }


def all_destinations():
    return Destination.objects.prefetch_related("months")


def find(ref) -> Destination:
    """By id or name."""
    qs = all_destinations()
    d = None
    if str(ref).isdigit():
        d = qs.filter(pk=int(ref)).first()
    if d is None:
        d = qs.filter(name__iexact=str(ref).strip()).first()
    if d is None:
        d = qs.filter(name__icontains=str(ref).strip()).first() if str(ref).strip() else None
    if d is None:
        raise ServiceError("No such destination in the season bank.")
    return d


# --- Suggesting ----------------------------------------------------------------


def _join(words) -> str:
    words = list(words)
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def score(d: Destination, days: dict[int, int], tags=(), cheap=False, quiet=False) -> dict | None:
    """How well a destination suits the dates and wishes, with reasons. None
    if any sizeable part of the stretch falls in a month better avoided."""
    notes = {n.month: n for n in d.months.all()}
    total = sum(days.values())
    if not total or any(m not in notes for m in days):
        return None
    if any(notes[m].rating == "avoid" and n >= min(7, total) for m, n in days.items()):
        return None
    season = sum(POINTS[notes[m].rating] * n for m, n in days.items()) / total
    main = max(days, key=lambda m: days[m])
    note = notes[main]
    months = _join(month_name[m] for m in days)
    be = "is" if len(days) == 1 else "are"
    reasons = []
    if season >= 2.5:
        reasons.append(f"{months} {be} the best time of year to go")
    elif season >= 1.5:
        reasons.append(f"{months} {be} a good time to go")
    else:
        reasons.append(f"{months} {be} fine, with drawbacks")
    points = season * 2
    matched = [t for t in tags if t in d.tags]
    if matched:
        points += min(len(matched), 4) * 0.8
        reasons.append("matches what you like: " + _join(TAGS[t].lower() for t in matched[:4]))
    crowd = sum(
        {"quiet": 1, "moderate": 0, "busy": -1}[notes[m].crowds] * n for m, n in days.items()
    )
    crowd /= total
    if crowd >= 0.5:
        reasons.append("quiet then")
    elif crowd <= -0.5:
        reasons.append("busy then: book ahead")
    points += crowd * (1.5 if quiet else 0.3)
    price = sum({"low": 1, "usual": 0, "high": -1}[notes[m].prices] * n for m, n in days.items())
    price /= total
    if price >= 0.5:
        reasons.append("prices lower than usual")
    elif price <= -0.5:
        reasons.append("prices at their highest")
    level = {"budget": 1, "middle": 0, "pricey": -1}[d.cost]
    points += (price * 0.7 + level) * (1.2 if cheap else 0.2)
    if cheap and level == 1:
        reasons.append("easy on the budget")
    highlights = [notes[m].highlight for m in days if notes[m].highlight]
    return {
        "points": round(points, 2),
        "reasons": reasons,
        "highlight": highlights[0] if highlights else "",
        "weather": note.weather,
        "rating": note.rating,
    }


def _friends(row: dict, known: dict | None) -> tuple[list[str], int]:
    """Count what friends know of the country: someone to ask is worth a
    little, tips already written a little more. Adds the reason to `row`."""
    if not known:
        return [], 0
    names, count = known["friends"], known["tips"]
    if names:
        row["points"] = round(row["points"] + 0.4, 2)
        have = "has" if len(names) == 1 else "have"
        row["reasons"].append(f"{_join(names[:3])} {have} been: ask for tips")
    if count:
        row["points"] = round(row["points"] + 0.3, 2)
        row["reasons"].append(f"{count} {'tip' if count == 1 else 'tips'} from friends")
    return names, count


def suggest(
    user, start: date, end: date, tags=None, cheap=None, quiet=None, new_only=False,
    decision: Decision | None = None, limit: int = 6,
) -> dict:  # fmt: skip
    """Places that suit start..end. Wishes not given are read from the user's
    travel details and priorities. Countries they have been to are marked, or
    left out with new_only."""
    known = wishes(user, decision)
    tags = [t for t in (tags if tags is not None else known["tags"]) if t in TAGS]
    cheap = known["cheap"] if cheap is None else bool(cheap)
    quiet = known["quiet"] if quiet is None else bool(quiet)
    days = month_days(start, end)
    been = history.codes_of(user)
    known_by = tips.for_suggestions(user)
    rows = []
    for d in all_destinations():
        if new_only and d.country in been:
            continue
        s = score(d, days, tags, cheap, quiet)
        if s is None:
            continue
        row = {**destination_dict(d, set(days)), **s, "been": d.country in been}
        row["friends"], row["tips"] = _friends(row, known_by.get(d.country))
        rows.append(row)
    rows.sort(key=lambda r: (-r["points"], r["name"]))
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "months": [month_name[m] for m in days],
        "wishes": {"tags": tags, "cheap": cheap, "quiet": quiet},
        "places": rows[: max(1, min(limit, 20))],
        "total": len(rows),
    }


# --- Into an undecided plan ----------------------------------------------------


def place_of(d: Destination) -> Place:
    if d.place_id:
        return d.place
    place = Place.objects.filter(name=d.name, country=d.country).first() or Place.objects.create(
        name=d.name, country=d.country, lat=d.lat, lng=d.lng, source="seasons"
    )
    d.place = place
    d.save(update_fields=["place"])
    return place


def _why(d: Destination, decision: Decision) -> str:
    s = score(d, month_days(decision.start_date, decision.end_date))
    bits = [d.pitch]
    if s:
        bits.append("Suggested because " + "; ".join(s["reasons"]) + ".")
        if s["highlight"]:
            bits.append(s["highlight"])
    if not d.checked_at:
        bits.append("From starter notes, not yet checked against sources.")
    return " ".join(bits)[:2000]


def add_option(user, decision: Decision, d: Destination, by="you", channel="web") -> Option:
    """One suggested place as an option to weigh: a route of one stop."""
    if decision.options.count() >= decide.MAX_OPTIONS:
        raise ServiceError(f"{decide.MAX_OPTIONS} options is the most.")
    if decision.options.filter(title__iexact=d.name).exists():
        raise ServiceError(f"{d.name} is already an option here.")
    with transaction.atomic():
        option = Option.objects.create(
            decision=decision,
            title=d.name[:120],
            notes=_why(d, decision),
            position=decision.options.count(),
            added_via=channel[:40],
        )
        OptionStop.objects.create(option=option, place=place_of(d), position=0)
        decide.record(decision, f"Added the suggested option “{option.title}”", by)
    return option


def start_decision(user, start: date, end: date, picks, by="you", channel="web") -> Decision:
    """A new undecided plan for start..end with the chosen places as options."""
    picks = list(picks)[:MAX_PICKS]
    if not picks:
        raise ServiceError("Choose at least one place.")
    if end < start:
        raise ServiceError("The end is before the start.")
    months = [month_name[m] for m in month_days(start, end)]
    title = (months[0] if len(months) == 1 else f"{months[0]} to {months[-1]}") + ": where?"
    with transaction.atomic():
        decision = Decision.objects.create(owner=user, title=title, start_date=start, end_date=end)
        for p in decide.standing(user):
            p.pk = None
            p.decision = decision
            p.save()
        decide.record(decision, "Started from suggestions", by)
        for d in picks:
            add_option(user, decision, d, by, channel)
    return decision


def gaps(user, today: date | None = None, least: int = 10, within: int = 365) -> list[dict]:
    """Open stretches between the user's coming stays, the nearest first."""
    from .agent_rules import my_stays

    today = today or timezone.localdate()
    stays = [s for s in my_stays(user) if s.end_date and s.end_date >= today and s.start_date]
    stays.sort(key=lambda s: s.start_date)
    out = []
    for a, b in zip(stays, stays[1:], strict=False):
        nights = (b.start_date - a.end_date).days
        if nights >= least and (a.end_date - today).days <= within:
            out.append(
                {
                    "start": a.end_date.isoformat(),
                    "end": b.start_date.isoformat(),
                    "nights": nights,
                    "after": a.place.name if a.place_id else "",
                    "before": b.place.name if b.place_id else "",
                }
            )
    return out[:4]


# --- Research ------------------------------------------------------------------


def stale(limit: int = 10) -> list[Destination]:
    """Destinations most in need of research: never checked, then oldest."""
    cutoff = timezone.now() - timedelta(days=STALE_DAYS)
    never = list(Destination.objects.filter(checked_at__isnull=True)[:limit])
    old = Destination.objects.filter(checked_at__lt=cutoff).order_by("checked_at")
    return never + list(old[: max(0, limit - len(never))])


def _short(value, most: int) -> str:
    return " ".join(str(value or "").split())[:most]


def save_research(data: dict, by: str) -> Destination:
    """Store sourced notes on a destination: new, or replacing what is there.
    Needs at least one http(s) source, and the notes must be the writer's own
    words, not copied text."""
    sources = findings.clean_sources(data.get("sources"))
    if not sources:
        raise ServiceError("Season notes need at least one http(s) source.")
    name = _short(data.get("name"), 120)
    existing = Destination.objects.filter(name__iexact=name).first() if name else None
    country = str(data.get("country") or (existing.country if existing else "")).strip().upper()
    if not name or country not in countries.ALL:
        raise ServiceError("A destination needs a name and a two-letter country code.")
    pitch = _short(data.get("pitch"), 400) or (existing.pitch if existing else "")
    if len(pitch) < 20:
        raise ServiceError("Say in a sentence or two why someone would go (pitch).")
    months = data.get("months") or []
    seen = {}
    for m in months:
        try:
            number = int(m.get("month"))
        except (TypeError, ValueError, AttributeError):
            raise ServiceError("Each month needs a number from 1 to 12.") from None
        if not 1 <= number <= 12 or m.get("rating") not in SeasonNote.Rating.values:
            raise ServiceError("Each month needs a number from 1 to 12 and a rating.")
        seen[number] = m
    if existing is None and len(seen) < 12:
        raise ServiceError("A new destination needs notes for all twelve months.")
    try:
        lat = float(data["lat"]) if data.get("lat") is not None else existing.lat
        lng = float(data["lng"]) if data.get("lng") is not None else existing.lng
    except (AttributeError, TypeError, ValueError):
        raise ServiceError("A new destination needs lat and lng.") from None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ServiceError("lat or lng is out of range.")
    tags = data.get("tags")
    with transaction.atomic():
        d = existing or Destination(name=name)
        d.country, d.lat, d.lng, d.pitch = country, lat, lng, pitch
        if data.get("climate"):
            d.climate = _short(data["climate"], 400)
        if isinstance(tags, list):
            d.tags = [t for t in tags if t in TAGS]
        if data.get("cost") in Destination.Cost.values:
            d.cost = data["cost"]
        if data.get("kind") in Destination.Kind.values:
            d.kind = data["kind"]
        d.sources = sources
        d.researched_by = by
        d.checked_at = timezone.now()
        d.save()
        for number, m in seen.items():
            crowds = m.get("crowds")
            prices = m.get("prices")
            SeasonNote.objects.update_or_create(
                destination=d,
                month=number,
                defaults={
                    "rating": m["rating"],
                    "crowds": crowds if crowds in SeasonNote.Crowds.values else "moderate",
                    "prices": prices if prices in SeasonNote.Prices.values else "usual",
                    "weather": _short(m.get("weather"), 200),
                    "highlight": _short(m.get("highlight"), 300),
                },
            )
    return find(d.pk)


# --- Newsletter ----------------------------------------------------------------


def picks(month: int, count: int = 3, skip=()) -> list[dict]:
    """A few places at their best in a month, for the newsletter: different
    countries, favouring the quiet and the cheap, turning over week by week."""
    days = {month: 30}
    rows = []
    for d in all_destinations():
        if d.pk in skip:
            continue
        s = score(d, days, quiet=True, cheap=True)
        if s and s["rating"] in ("best", "good"):
            rows.append({**destination_dict(d, {month}), **s})
    rows.sort(key=lambda r: (-r["points"], r["name"]))
    out, countries = [], set()
    for r in rows:
        if r["country"] not in countries:
            out.append(r)
            countries.add(r["country"])
        if len(out) == count:
            break
    return out

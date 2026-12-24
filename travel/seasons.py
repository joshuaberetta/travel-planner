"""The season bank: what each month is like at well-known destinations, and
suggestions drawn from it.

    suggest(user, start, end, ...)   places that suit a stretch of dates
    start_decision / add_option      put suggestions into an undecided plan
    save_research(data, by)          sourced notes from the agent or an assistant
    picks(month)                     a few places for the newsletter

Scoring is plain arithmetic over the notes, shown with its reasons; nothing
here calls a model. The notes are about places, never about people.
"""

from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import ngettext

from . import countries, decide, findings, history, tips
from .dates import month
from .language import listed
from .models import Place
from .models_decide import Decision, Option, OptionStop
from .models_seasons import Destination, SeasonNote
from .seasons_data import STARTER
from .services import ServiceError

TAGS = {
    "city": _l("Cities"),
    "beach": _l("Beaches"),
    "islands": _l("Islands"),
    "hiking": _l("Hiking"),
    "mountains": _l("Mountains"),
    "nature": _l("Nature"),
    "wildlife": _l("Wildlife"),
    "food": _l("Food"),
    "wine": _l("Wine"),
    "culture": _l("Culture"),
    "history": _l("History"),
    "surf": _l("Surf"),
    "diving": _l("Diving"),
    "winter-sports": _l("Snow"),
    "road-trip": _l("Road trips"),
    "no-car": _l("Easy without a car"),
    "walkable": _l("Walkable"),
    "remote-work": _l("Good for working remotely"),
    "nightlife": _l("Nightlife"),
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
    # French, Spanish and Arabic
    "voiture": "no-car", "coche": "no-car", "سيارة": "no-car", "قطار": "no-car",
    "à pied": "walkable", "a pie": "walkable", "سيرًا": "walkable", "المشي": "walkable",
    "randonn": "hiking", "senderis": "hiking", "تنزه": "hiking", "montagne": "mountains",
    "montaña": "mountains", "جبل": "mountains", "جبال": "mountains", "plage": "beach",
    "playa": "beach", "شاطئ": "beach", "شواطئ": "beach", "cuisine": "food", "gastronom": "food",
    "comida": "food", "comer bien": "food", "طعام": "food", "travail": "remote-work",
    "trabaj": "remote-work", "عمل عن بعد": "remote-work", "العمل عن بُعد": "remote-work",
    "musée": "culture", "museo": "culture", "ثقافة": "culture", "متاحف": "culture",
}  # fmt: skip
CHEAP_WORDS = (
    "budget", "cheap", "cost", "afford", "price", "pas cher", "bon marché", "coût", "barato",
    "precio", "económic", "رخيص", "تكلفة", "ميزانية",
)  # fmt: skip
QUIET_WORDS = (
    "quiet", "crowd", "tourist", "off-season", "low season", "peaceful",
    "calme", "touriste", "tranquil", "turista", "هادئ", "هدوء", "سياح",
)  # fmt: skip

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
        "month_name": month(n.month),
        "rating": n.rating,
        "rating_label": n.get_rating_display(),
        "crowds": n.crowds,
        "prices": n.prices,
        "weather": say(n.weather),
        "highlight": say(n.highlight),
    }


def destination_dict(d: Destination, months=None) -> dict:
    notes = sorted(d.months.all(), key=lambda n: n.month)
    return {
        "id": d.pk,
        "name": say(d.name),
        "country": d.country,
        "country_name": countries.name(d.country),
        "kind": d.kind,
        "lat": d.lat,
        "lng": d.lng,
        "pitch": say(d.pitch),
        "climate": say(d.climate),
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
        raise ServiceError(_("No such destination in the season bank."))
    return d


# --- Suggesting ----------------------------------------------------------------


def say(text: str) -> str:
    """A note from the season bank in the reader's language. The starter notes
    are translated; ones researched since stay as they were written."""
    return _(text) if text else ""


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
    months = listed(month(m) for m in days)
    several = len(days)
    reasons = []
    if season >= 2.5:
        reasons.append(
            ngettext(
                "%(months)s is the best time of year to go",
                "%(months)s are the best time of year to go",
                several,
            )
            % {"months": months}
        )
    elif season >= 1.5:
        reasons.append(
            ngettext("%(months)s is a good time to go", "%(months)s are a good time to go", several)
            % {"months": months}
        )
    else:
        reasons.append(
            ngettext(
                "%(months)s is fine, with drawbacks",
                "%(months)s are fine, with drawbacks",
                several,
            )
            % {"months": months}
        )
    points = season * 2
    matched = [t for t in tags if t in d.tags]
    if matched:
        points += min(len(matched), 4) * 0.8
        reasons.append(
            _("matches what you like: %(things)s")
            % {"things": listed(TAGS[t].lower() for t in matched[:4])}
        )
    crowd = sum(
        {"quiet": 1, "moderate": 0, "busy": -1}[notes[m].crowds] * n for m, n in days.items()
    )
    crowd /= total
    if crowd >= 0.5:
        reasons.append(_("quiet then"))
    elif crowd <= -0.5:
        reasons.append(_("busy then: book ahead"))
    points += crowd * (1.5 if quiet else 0.3)
    price = sum({"low": 1, "usual": 0, "high": -1}[notes[m].prices] * n for m, n in days.items())
    price /= total
    if price >= 0.5:
        reasons.append(_("prices lower than usual"))
    elif price <= -0.5:
        reasons.append(_("prices at their highest"))
    level = {"budget": 1, "middle": 0, "pricey": -1}[d.cost]
    points += (price * 0.7 + level) * (1.2 if cheap else 0.2)
    if cheap and level == 1:
        reasons.append(_("easy on the budget"))
    highlights = [notes[m].highlight for m in days if notes[m].highlight]
    return {
        "points": round(points, 2),
        "reasons": reasons,
        "highlight": say(highlights[0]) if highlights else "",
        "weather": say(note.weather),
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
        row["reasons"].append(
            ngettext(
                "%(names)s has been: ask for tips",
                "%(names)s have been: ask for tips",
                len(names),
            )
            % {"names": listed(names[:3])}
        )
    if count:
        row["points"] = round(row["points"] + 0.3, 2)
        row["reasons"].append(
            ngettext("%(count)s tip from friends", "%(count)s tips from friends", count)
            % {"count": count}
        )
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
        "months": [month(m) for m in days],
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
    bits = [say(d.pitch)]
    if s:
        bits.append(_("Suggested because %(reasons)s.") % {"reasons": "; ".join(s["reasons"])})
        if s["highlight"]:
            bits.append(s["highlight"])
    if not d.checked_at:
        bits.append(_("From starter notes, not yet checked against sources."))
    return " ".join(bits)[:2000]


def add_option(user, decision: Decision, d: Destination, by="you", channel="web") -> Option:
    """One suggested place as an option to weigh: a route of one stop."""
    if decision.options.count() >= decide.MAX_OPTIONS:
        raise ServiceError(_("%(max)s options is the most.") % {"max": decide.MAX_OPTIONS})
    if decision.options.filter(title__in=[d.name, say(d.name)]).exists():
        raise ServiceError(_("%(name)s is already an option here.") % {"name": say(d.name)})
    with transaction.atomic():
        option = Option.objects.create(
            decision=decision,
            title=say(d.name)[:120],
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
        raise ServiceError(_("Choose at least one place."))
    if end < start:
        raise ServiceError(_("The end is before the start."))
    months = [month(m) for m in month_days(start, end)]
    title = (
        _("%(month)s: where?") % {"month": months[0]}
        if len(months) == 1
        else _("%(first)s to %(last)s: where?") % {"first": months[0], "last": months[-1]}
    )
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
    # `a` is the stay that covers furthest so far: a week away from a long base
    # stay leaves no gap, because the base still runs.
    a = stays[0] if stays else None
    for b in stays[1:]:
        if b.end_date <= a.end_date:
            continue  # inside what `a` already covers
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
        a = b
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

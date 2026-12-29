"""Guides (milestone M, parts 1 and 2).

Two things, both shown to the traveller and nothing kept from them:

- **Travel style**: a few plain sentences worked out from their own past
  stays, events and bookings, by counting, not by a model. It is computed
  when shown and never stored; what they write themselves in their travel
  details comes first.
- **Place guide**: a short guidebook chapter on a city in a season: how the
  place works, a little history, customs, phrases, food, neighbourhoods and
  day trips, with sources. It is about the place and never about the
  person, so one guide serves everyone going there in that season
  (`PlaceGuide`), like a place brief. Writing one that doesn't exist yet
  uses the research agent, from the asker's monthly budget.
"""

import logging
from collections import Counter
from datetime import date, timedelta
from statistics import median

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import ngettext

from . import agent, billing, countries, findings, jobs, wall
from .agent_rules import my_stays
from .dates import write as show_date
from .language import current
from .models import AgentRun, Booking, Event, GuideRequest, PlaceGuide

log = logging.getLogger(__name__)

STALE = timedelta(minutes=6)  # a request still "working" after this was lost
MAX_TEXT = 3600  # asked for: 2,400
MAX_SOURCES = 12
MAX_PHRASES = 24

SEASONS = {
    "dec-feb": _l("December to February"),
    "mar-may": _l("March to May"),
    "jun-aug": _l("June to August"),
    "sep-nov": _l("September to November"),
}
SECTIONS = [
    ("how", _l("How the place works")),
    ("season", _l("This time of year")),
    ("history", _l("A little history")),
    ("customs", _l("Customs and manners")),
    ("food", _l("Food to look for")),
    ("areas", _l("Neighbourhoods")),
    ("trips", _l("Day trips")),
]
LANGUAGES = {"en": "English", "fr": "French", "es": "Spanish", "ar": "Arabic"}

SYSTEM = """You write one chapter of a travel guidebook: a single city in a single season, \
for independent travellers. It is shared by everyone going there, so write about the \
place, not about any person.

Rules:
- Search the web and rely on official and well-established sources. Give the pages you \
used as sources, at most twelve, exactly as the search returned their addresses, and for \
each the parts it backs up. Every part with a price, a rule, a tax or an opening time \
needs at least one source: search for those parts too.
- Never invent opening hours, prices, phone numbers or addresses. Where those matter, \
say what to look up and name the official source.
- No booking links, no advertising, no superlatives you can't support.
- Each section is two to four short paragraphs, under 2,400 characters, no headings. \
**Bold** a place or dish worth remembering, and use a list (lines starting with "- ") \
only for three or more things of one kind. Say something specific to this city and this \
season, not what is true anywhere.
- Phrases: about twenty that a visitor really uses there, in the main local language, \
each with its meaning and how to say it written for a speaker of the guide's language. \
If the local language is the guide's language, give local expressions worth knowing.
- Write the whole guide in the language you are asked for.
Record the chapter with record_guide."""

GUIDE_TOOL = {
    "name": "record_guide",
    "description": "Save the finished chapter.",
    "input_schema": {
        "type": "object",
        "properties": {
            "how": {"type": "string", "description": "Getting around, money, daily rhythm."},
            "season": {"type": "string", "description": "Weather, crowds, what is on or shut."},
            "history": {"type": "string"},
            "customs": {"type": "string", "description": "Manners, dress, tipping, taboos."},
            "food": {"type": "string", "description": "Dishes and where that kind of food is."},
            "areas": {"type": "string", "description": "Neighbourhoods and who each suits."},
            "trips": {"type": "string", "description": "Day trips and how to get there."},
            "phrase_language": {"type": "string"},
            "phrases": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "phrase": {"type": "string"},
                        "meaning": {"type": "string"},
                        "say": {"type": "string"},
                    },
                    "required": ["phrase", "meaning"],
                },
            },
            "sources": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "url": {"type": "string"},
                        "parts": {
                            "type": "array",
                            "items": {"type": "string", "enum": [k for k, _name in SECTIONS]},
                        },
                    },
                    "required": ["url", "parts"],
                },
            },
        },
        "required": ["how", "season", "history", "customs", "food", "areas", "sources"],
    },
}


class GuideError(Exception):
    pass


# --- Travel style ----------------------------------------------------------------


def style_facts(user, today: date | None = None) -> dict:
    """Counts from the person's own past stays, events and bookings."""
    today = today or timezone.localdate()
    stays = [s for s in my_stays(user) if s.end_date < today]
    nights = [max((s.end_date - s.start_date).days, 1) for s in stays]
    places = Counter((s.place.city or s.place.name, s.place.country) for s in stays)
    lands = Counter(s.place.country for s in stays if s.place.country)
    continents = Counter(countries.ALL[c].continent for c in lands.elements() if c in countries.ALL)
    kinds = Counter(
        Booking.objects.filter(owner=user, starts_at__date__lt=today).values_list("kind", flat=True)
    )
    categories = Counter(s.category for s in stays)
    years = {s.start_date.year for s in stays}
    return {
        "stays": len(stays),
        "nights": int(median(nights)) if nights else 0,
        "longest": max(nights, default=0),
        "countries": len(lands),
        "per_year": round(len(stays) / len(years), 1) if years else 0,
        "returns": [(city, n) for (city, _c), n in places.most_common(3) if n >= 2 and city],
        "top_country": lands.most_common(1)[0] if lands else None,
        "top_continent": continents.most_common(1)[0] if continents else None,
        "work": categories.get("work", 0),
        "events": Event.objects.filter(person=user.person, start_date__lt=today).count(),
        "by_train": kinds.get("train", 0) + kinds.get("bus", 0),
        "by_air": kinds.get("flight", 0),
    }


def style(user, today: date | None = None) -> dict:
    """The travel style card: the person's own words first, then what their
    history shows, each line with the count behind it."""
    facts = style_facts(user, today)
    lines = []
    n = facts["stays"]
    if n >= 3:
        if facts["nights"] >= 21:
            pace = _("You settle in: a typical stay is about %(n)s nights.")
        elif facts["nights"] >= 6:
            pace = _("You take your time: a typical stay is about %(n)s nights.")
        else:
            pace = _("You move quickly: a typical stay is about %(n)s nights.")
        lines.append(pace % {"n": facts["nights"]})
        lines.append(
            ngettext(
                "%(stays)s past stays in %(count)s country, about %(rate)s a year.",
                "%(stays)s past stays in %(count)s countries, about %(rate)s a year.",
                facts["countries"],
            )
            % {"stays": n, "count": facts["countries"], "rate": facts["per_year"]}
        )
        if facts["returns"]:
            city, times = facts["returns"][0]
            lines.append(
                _("You go back to places you like: %(city)s %(n)s times.")
                % {"city": city, "n": times}
            )
        elif facts["countries"] >= max(3, n * 0.7):
            lines.append(_("You rarely repeat a place: nearly every stay is somewhere new."))
        if facts["top_continent"] and facts["top_continent"][1] >= n * 0.7:
            where = countries.CONTINENTS.get(facts["top_continent"][0], "")
            if where:
                lines.append(_("Most of your travel is in %(continent)s.") % {"continent": where})
        if facts["work"] >= n * 0.4:
            lines.append(_("A good share of it is for work."))
        moved = facts["by_train"] + facts["by_air"]
        if moved >= 4 and facts["by_train"] >= moved * 0.5:
            lines.append(_("You often go by train or bus rather than fly."))
        if facts["events"] >= 3:
            lines.append(_("You plan around events: conferences, weddings, courses."))
    profile = user.profile
    return {
        "own": profile.travel_style,
        "interests": profile.interests,
        "lines": lines,
        "enough": n >= 3,
        "stays": n,
    }


# --- Place guides ----------------------------------------------------------------


def season_of(day: date) -> str:
    return ("dec-feb", "mar-may", "jun-aug", "sep-nov")[(day.month % 12) // 3]


def _language() -> str:
    code = current()
    return code if code in LANGUAGES else "en"


def key_for(stay) -> tuple[str, str, str] | None:
    """(country, city, season) for a stay, or None if its place has no city
    or country to write about."""
    place = stay.place
    city = (place.city or place.name or "").strip()
    if not place.country or not city:
        return None
    return place.country.upper(), city[:120], season_of(stay.start_date)


def find(
    country: str, city: str, season: str, language: str | None = None, user=None
) -> PlaceGuide | None:
    """The guide in this language, or else the English one. `user` is who
    reads it: a test account also finds what its own side had written."""
    found = (
        wall.content(PlaceGuide, user)
        .filter(country=country.upper(), city_key=city.strip().casefold(), season=season)
        .order_by("for_test")
    )
    wanted = language or _language()
    by_language = {g.language: g for g in found}
    return by_language.get(wanted) or by_language.get("en")


def stale(guide: PlaceGuide) -> bool:
    return guide.checked_at < timezone.now() - timedelta(days=settings.GUIDE_DAYS)


def blocked(user) -> str:
    """Why this person can't have a guide written now, or ""."""
    if not agent.configured():
        return _("Guides can't be written on this server yet.")
    if not billing.has_feature(user, "agent"):
        return _("Writing a guide is part of Plus and Max.")
    return agent.over_limit(user)


def _text(raw, most: int = MAX_TEXT) -> str:
    return findings.whole(raw, most)


def _sources(raw) -> list[dict]:
    """The sources, each with the parts of the guide it backs up, if it says."""
    parts = {}
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and isinstance(item.get("parts"), list):
            named = [key for key, _label in SECTIONS if key in item["parts"]]
            parts[str(item.get("url", "")).strip()] = named
    return [
        {**s, "parts": parts[s["url"]]} if s["url"] in parts else s
        for s in findings.clean_sources(raw, MAX_SOURCES)
    ]


def unbacked(guide: PlaceGuide) -> set[str]:
    """The parts no source backs up. Nothing for a guide written before the
    sources said which part they are for."""
    said = [s["parts"] for s in guide.sources if "parts" in s]
    if not said:
        return set()
    return {key for key in guide.sections if not any(key in parts for parts in said)}


def clean(data: dict) -> dict | None:
    """What the model recorded, cut to size; None if it isn't a guide: too
    little text, or no source."""
    sections = {key: _text(data.get(key)) for key, _label in SECTIONS}
    sections = {k: v for k, v in sections.items() if len(v) >= 80}
    sources = _sources(data.get("sources"))
    if len(sections) < 4 or not sources:
        return None
    phrases = []
    for item in data.get("phrases") or []:
        if not isinstance(item, dict):
            continue
        phrase, meaning = _text(item.get("phrase"), 120), _text(item.get("meaning"), 160)
        if phrase and meaning:
            phrases.append(
                {"phrase": phrase, "meaning": meaning, "say": _text(item.get("say"), 160)}
            )
        if len(phrases) == MAX_PHRASES:
            break
    return {
        "sections": sections,
        "phrases": phrases,
        "phrase_language": _text(data.get("phrase_language"), 60),
        "sources": sources,
    }


def can_replace(user, guide: PlaceGuide) -> bool:
    """A recent guide is left alone, except by whoever wrote it and by the
    people who run the site: a mistake in a new guide shouldn't have to stay
    public until the guide is old."""
    return (
        stale(guide) or guide.written_by_id == user.pk or bool(user.is_superuser or user.is_staff)
    )


def save(
    country, city, season, language, data: dict, by: str, writer=None, for_test=False
) -> PlaceGuide | None:
    """Store a shared guide if it passes the checks. `for_test` keeps it among
    the made-up accounts."""
    country, city = str(country).strip().upper(), str(city or "").strip()[:120]
    if not agent.COUNTRY.match(country) or not city or season not in SEASONS:
        return None
    if language not in LANGUAGES:
        return None
    kept = clean(data)
    if kept is None:
        return None
    key = {"country": country, "season": season, "language": language, "for_test": for_test}
    guide = PlaceGuide.all_rows.filter(city_key=city.casefold(), **key).first() or PlaceGuide(**key)
    guide.city = city
    guide.sections, guide.phrases = kept["sections"], kept["phrases"]
    guide.phrase_language, guide.sources = kept["phrase_language"], kept["sources"]
    guide.checked_at, guide.researched_by = timezone.now(), by
    guide.written_by = writer
    guide.save()
    return guide


def _settle(user) -> None:
    working = GuideRequest.objects.filter(user=user, status=GuideRequest.Status.WORKING)
    for row, restarted in agent.lost(working, "created", STALE):
        row.status = GuideRequest.Status.FAILED
        row.error = agent.RESTARTED if restarted else agent.TOO_LONG
        row.save(update_fields=["status", "error"])


def working(user, country, city, season) -> GuideRequest | None:
    _settle(user)
    return GuideRequest.objects.filter(
        user=user,
        country=country,
        city__iexact=city,
        season=season,
        status=GuideRequest.Status.WORKING,
    ).first()


def request(user, stay) -> GuideRequest:
    """Ask for the guide for a stay's place and season to be written."""
    key = key_for(stay)
    if key is None:
        raise GuideError(_("This stay's place has no city to write a guide about."))
    country, city, season = key
    language = _language()
    existing = find(country, city, season, language, user)
    if existing and existing.language == language and not stale(existing):
        raise GuideError(_("This guide is already written."))
    reason = blocked(user)
    if reason:
        raise GuideError(reason)
    _settle(user)
    if GuideRequest.objects.filter(user=user, status=GuideRequest.Status.WORKING).exists():
        raise GuideError(_("Another guide is still being written. Try again in a minute."))
    try:
        run = agent.book(user, AgentRun.Purpose.GUIDE)
    except agent.AgentError as e:
        raise GuideError(str(e)) from None
    row = GuideRequest.objects.create(
        user=user, country=country, city=city, season=season, language=language, run=run
    )
    launch(row.pk)
    return row


def launch(pk: int) -> None:
    jobs.launch(f"guide-{pk}", lambda: write(pk))


def prompt_for(row: GuideRequest) -> str:
    land = countries.ALL[row.country].name if row.country in countries.ALL else row.country
    place = f"{row.city}, {land}"
    months = {
        "dec-feb": "December to February",
        "mar-may": "March to May",
        "jun-aug": "June to August",
        "sep-nov": "September to November",
    }[row.season]
    return (
        f"Write the chapter for {place}, for visits from {months}.\n"
        f"Write it in {LANGUAGES[row.language]}."
    )


def write(pk: int) -> GuideRequest:
    row = GuideRequest.objects.select_related("user__profile").get(pk=pk)
    with wall.background(row.user):
        return _write(row)


def _write(row: GuideRequest) -> GuideRequest:
    row.run = run = row.run or agent.start(row.user, AgentRun.Purpose.GUIDE)
    row.save(update_fields=["run"])
    try:
        data = agent.call(prompt_for(row), run, system=SYSTEM, tool=GUIDE_TOOL)
        guide = save(
            row.country,
            row.city,
            row.season,
            row.language,
            data,
            PlaceGuide.By.AGENT,
            for_test=wall.is_test(row.user),
        )
        if guide is None:
            raise agent.AgentError("The guide came back without enough text or sources.")
        run.status, row.status = AgentRun.Status.OK, GuideRequest.Status.DONE
    except Exception as exc:
        log.exception("guide request=%s failed", row.pk)
        run.status, run.error = AgentRun.Status.FAILED, str(exc)[:500]
        row.status = GuideRequest.Status.FAILED
        row.error = _("The guide couldn't be written this time. Try again later.")
    agent.finish(run)
    row.save()
    return row


# --- For the pages ---------------------------------------------------------------


def guide_dict(guide: PlaceGuide) -> dict:
    general = unbacked(guide)
    return {
        "city": guide.city,
        "country": countries.name(guide.country),
        "season": str(SEASONS.get(guide.season, guide.season)),
        "language": guide.language,
        "sections": [
            {
                "key": key,
                "title": str(label),
                "text": guide.sections[key],
                "general": key in general,  # no source: what is generally known
            }
            for key, label in SECTIONS
            if guide.sections.get(key)
        ],
        "phrases": guide.phrases,
        "phrase_language": guide.phrase_language,
        "sources": guide.sources,
        "checked": show_date(guide.checked_at.date(), "j M Y"),
        "stale": stale(guide),
    }


def for_stay(user, stay) -> dict:
    """Everything the guide page for a stay shows."""
    key = key_for(stay)
    if key is None:
        return {"guide": None, "possible": False, "working": False, "blocked": "", "failed": ""}
    country, city, season = key
    guide = find(country, city, season, user=user)
    busy = working(user, country, city, season)
    last = GuideRequest.objects.filter(
        user=user, country=country, city__iexact=city, season=season
    ).first()
    return {
        "guide": guide_dict(guide) if guide else None,
        "possible": True,
        "place": f"{city}, {countries.name(country)}",
        "season": str(SEASONS[season]),
        "other_language": bool(guide) and guide.language != _language(),
        "working": busy is not None,
        "blocked": "" if busy else blocked(user),
        "failed": last.error if last and last.status == GuideRequest.Status.FAILED else "",
    }


def shelf(user, today: date | None = None) -> list[dict]:
    """The person's coming stays, each with whether its guide is written."""
    today = today or timezone.localdate()
    rows, seen = [], set()
    for stay in my_stays(user, today)[:40]:
        key = key_for(stay)
        if key is None or key in seen:
            continue
        seen.add(key)
        country, city, season = key
        rows.append(
            {
                "code": stay.code,
                "place": f"{city}, {countries.name(country)}",
                "season": str(SEASONS[season]),
                "start": show_date(stay.start_date, "j M Y"),
                "written": find(country, city, season, user=user) is not None,
            }
        )
    return rows

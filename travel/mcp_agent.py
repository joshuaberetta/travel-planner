"""Connector tools for the to-do list and place briefs (milestone G).

The user's own Claude can do the research the app's agent would do, on the
user's own plan: read the list and the cached briefs, look things up, and
save findings and missing briefs back. Briefs are shared by every user, so
they must be about the place only, with sources; a fresh one isn't
overwritten.
"""

import json
from datetime import date, timedelta

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from . import agent, agent_rules, findings, services, stayprefs, trips, wall
from .mcp import DATE, Tool, _schema
from .models import Finding, PlaceBrief

SOURCES = {
    "type": "array",
    "items": _schema(
        {"title": {"type": "string"}, "url": {"type": "string", "description": "http(s) link"}},
        ("title", "url"),
    ),
    "maxItems": findings.MAX_SOURCES,
}
PLACE = {
    "country": {"type": "string", "description": "Two-letter country code, e.g. GE"},
    "city": {"type": "string", "description": "City name; leave out for the country brief"},
}


def _brief_dict(b: PlaceBrief) -> dict:
    return {
        "country": b.country,
        "city": b.city,
        "summary": b.summary,
        "on_the_side": b.on_the_side,
        "sources": b.sources,
        "checked_at": b.checked_at.isoformat(),
        "researched_by": b.researched_by,
    }


SHORT = 8000  # characters of the to-do list the app's own assistant reads


def _next_trip(user, today) -> tuple[set, object]:
    """The stays of the next trip (or the one stay), and its trip if it has one."""
    ahead = agent.my_stays(user, today)
    first = next((s for s in ahead if s.start_date > today), None) or next(iter(ahead), None)
    if first is None:
        return set(), None
    if first.trip_id is None:
        return {first.pk}, None
    return {s.pk for s in ahead if s.trip_id == first.trip_id}, first.trip


def first_todo(user, most: int = 5) -> dict:
    """What the overview says of the to-do list: its first open items, those of
    the next trip before others, each with the address that opens it. Looking
    around saves nothing, so the rules aren't run again here, as `list_todo` does."""
    whole = _short_todo(user)
    keep = ("id", "title", "url", "due")
    items = [{k: i[k] for k in keep} for i in whole["items"][:most]]
    return {"items": items, "open": findings.open_for(user).count(), "all_url": whole["all_url"]}


def _short_todo(user) -> dict:
    """The open list for the app's own assistant: what is to do and by when, the
    next trip first. Texts and sources come one item at a time, by its id."""
    stays, trip = _next_trip(user, timezone.localdate())
    rows = list(findings.open_for(user))

    def next_up(f) -> bool:
        return f.stay_id in stays or bool(trip and f.trip_id == trip.pk)

    rows.sort(key=lambda f: not next_up(f))  # keeps urgent first within each
    items, size, left = [], 0, 0
    for f in rows:
        item = {
            "id": f.pk,
            "title": f.title,
            "url": reverse("travel:todo_detail", args=[f.code]),
            "due": f.due.isoformat() if f.due else None,
            "urgency": f.urgency,
            "next_trip": next_up(f),
        }
        if f.stay_id and not next_up(f):
            item["for"] = f.stay.label
        size += len(json.dumps(item, ensure_ascii=False))
        if size > SHORT and not next_up(f):
            left += 1
            continue
        items.append(item)
    out = {"items": items, "all_url": reverse("travel:todo")}
    if left:
        out["not_listed"] = f"{left} more, for later trips. They are on the page at all_url."
    return out


def _list_todo(user, arguments: dict, channel: str = "mcp") -> dict:
    agent_rules.sync(user)
    if arguments.get("id"):
        finding = Finding.objects.filter(user=user, pk=arguments["id"]).first()
        if finding is None:
            raise services.ServiceError("No such item", {"id": "Not on your to-do list."})
        return {"finding": findings.as_dict(finding), "all_url": reverse("travel:todo")}
    if channel.startswith("assistant"):
        return _short_todo(user)
    p = user.profile
    today = timezone.localdate()
    horizon = today + timedelta(days=settings.AGENT_HORIZON_DAYS)
    later = [s for s in agent.my_stays(user, today) if s.start_date > horizon]
    rows = Finding.objects.filter(user=user).select_related("stay")
    if not arguments.get("include_closed"):
        rows = findings.open_for(user)
    return {
        "findings": [findings.as_dict(f) for f in rows],
        "all_url": reverse("travel:todo"),
        "traveller": {
            "nationalities": p.nationality_codes,
            "passport_expiry": p.passport_expiry.strftime("%Y-%m") if p.passport_expiry else None,
            "passports": [
                {"country": c, "expires": d.strftime("%Y-%m") if d else None}
                for c, d in p.passports()
            ],
            "home_airports": p.home_airports,
            "interests": p.interests,
            "travel_style": p.travel_style,
            "places_to_stay": stayprefs.prefs(user),
        },
        "upcoming_stays": [
            {
                "id": s.pk,
                "title": s.label,
                "place": s.place.name,
                "country": s.place.country,
                "start": s.start_date,
                "end": s.end_date,
                "status": s.status,
            }
            for s in agent.upcoming(user)
        ],
        # Said, so a list that stops is not read as "nothing after this".
        "covers_until": horizon,
        "later_stays": {
            "count": len(later),
            "first_start": later[0].start_date if later else None,
            "note": (
                f"The to-do list looks {settings.AGENT_HORIZON_DAYS} days ahead. "
                f"{len(later)} later stay(s) are not listed here yet; get_overview has them."
            )
            if later
            else "",
        },
        "note": (
            "Not legal or medical advice: the traveller must confirm entry, visa "
            "and health rules with the official source."
        ),
    }


STATES = {
    "done": Finding.State.DONE,
    "dismiss": Finding.State.DISMISSED,
    "reopen": Finding.State.OPEN,
}


def _close_todo(user, arguments: dict, channel: str = "mcp") -> dict:
    action = arguments.get("action")
    if action not in STATES and action != "delete":
        raise services.ServiceError(
            "Unknown action", {"action": "Use done, dismiss, reopen or delete."}
        )
    finding = Finding.objects.filter(user=user, pk=arguments.get("id") or 0).first()
    if finding is None:
        raise services.ServiceError("No such item", {"id": "Not on your to-do list."})
    if action == "delete":
        if not finding.own:
            raise services.ServiceError(
                "Only the user's own steps can be deleted",
                {"action": "Dismiss this one instead: it was worked out or looked up."},
            )
        gone = findings.as_dict(finding)
        gone.pop("url")
        finding.delete()
        return {"deleted": gone}
    finding.state = STATES[action]
    finding.save(update_fields=["state", "updated"])
    return {"saved": finding.state, "finding": findings.as_dict(finding)}


def _own_step(user, arguments: dict) -> dict:
    """One of the user's own steps: added, or changed by its id."""
    finding = None
    if arguments.get("id"):
        finding = Finding.objects.filter(
            user=user, pk=arguments["id"], source=Finding.Source.USER
        ).first()
        if finding is None:
            raise services.ServiceError("No such step", {"id": "Not one of the user's own steps."})

    def given(name, now):
        return arguments[name] if name in arguments else now

    title = str(given("title", finding.title if finding else "")).strip()
    if not title:
        raise services.ServiceError("A title is needed", {"title": "Required."})
    due = finding.due if finding else None
    if "due" in arguments:
        try:
            due = date.fromisoformat(str(arguments["due"])) if arguments["due"] else None
        except ValueError as e:
            raise services.ServiceError("Bad date", {"due": "Use YYYY-MM-DD."}) from e
    stay, trip = (finding.stay, finding.trip) if finding else (None, None)
    if "stay_id" in arguments or "trip_id" in arguments:
        stay = trip = None
        if arguments.get("stay_id"):
            stay = agent_rules.my_stays(user).filter(pk=arguments["stay_id"]).first()
            if stay is None:
                raise services.ServiceError("No such stay", {"stay_id": "Not one of your stays."})
        elif arguments.get("trip_id"):
            try:
                trip = trips.get_trip(user, arguments["trip_id"])
            except services.NotFound as e:
                raise services.ServiceError(
                    "No such trip", {"trip_id": "Not one of your trips."}
                ) from e
    saved = findings.save_own(
        user,
        title=title,
        due=due,
        detail=str(given("detail", finding.detail if finding else "")),
        trip=trip,
        stay=stay,
        finding=finding,
    )
    return {"saved": findings.as_dict(saved), "changed": True}


def _save_finding(user, arguments: dict, channel: str = "mcp") -> dict:
    if arguments.get("own_step") or arguments.get("id"):
        return _own_step(user, arguments)
    kind = arguments.get("kind", Finding.Kind.OTHER)
    if kind not in Finding.Kind.values:
        raise services.ServiceError("Unknown kind", {"kind": "Not a valid kind."})
    urgency = arguments.get("urgency", Finding.Urgency.INFO)
    if urgency not in Finding.Urgency.values:
        raise services.ServiceError("Unknown urgency", {"urgency": "Not a valid urgency."})
    title = str(arguments.get("title", "")).strip()
    if not title:
        raise services.ServiceError("A title is needed", {"title": "Required."})
    sources = findings.clean_sources(arguments.get("sources"))
    if kind in findings.NEEDS_SOURCE and not sources:
        raise services.ServiceError(
            "Entry, advisory and health findings need an official source link.",
            {"sources": "Add at least one http(s) link to an official source."},
        )
    stay = None
    if arguments.get("stay_id"):
        stay = agent_rules.my_stays(user).filter(pk=arguments["stay_id"]).first()
        if stay is None:
            raise services.ServiceError("No such stay", {"stay_id": "Not one of your stays."})
    due = None
    if arguments.get("due"):
        try:
            due = date.fromisoformat(str(arguments["due"]))
        except ValueError as e:
            raise services.ServiceError("Bad date", {"due": "Use YYYY-MM-DD."}) from e
    country = str(arguments.get("country", "")).strip().upper()
    if country and not agent.COUNTRY.match(country):
        raise services.ServiceError("Bad country", {"country": "Two-letter code."})
    raw_key = str(arguments.get("key") or title)
    key = "connector:" + agent._key(raw_key).removeprefix("agent:")
    finding, changed = findings.save(
        user,
        key,
        source=Finding.Source.CONNECTOR,
        kind=kind,
        urgency=urgency,
        title=title,
        detail=str(arguments.get("detail", "")),
        country=country or (stay.place.country if stay else ""),
        stay=stay,
        due=due,
        sources=sources,
    )
    return {"saved": findings.as_dict(finding), "changed": changed}


def _place_brief(user, arguments: dict, channel: str = "mcp") -> dict:
    country = str(arguments.get("country", "")).strip().upper()
    if not agent.COUNTRY.match(country):
        raise services.ServiceError("Bad country", {"country": "Two-letter code."})
    city = str(arguments.get("city", "")).strip()
    rows = wall.content(PlaceBrief, user).filter(
        country=country, city_key__in={"", city.casefold()}
    )
    found = {b.city_key: b for b in rows.order_by("for_test")}  # their own side's wins
    briefs = sorted(found.values(), key=lambda b: b.city_key == "")
    stale_before = timezone.now() - timedelta(days=settings.AGENT_BRIEF_DAYS)
    result = {"briefs": [{**_brief_dict(b), "stale": b.checked_at < stale_before} for b in briefs]}
    have = {b.city_key for b in briefs}
    missing = [c for c in ({"", city.casefold()} if city else {""}) if c not in have]
    if missing:
        result["missing"] = [city if c else "(country)" for c in missing]
        result["hint"] = (
            "No brief yet. If you research it, save it with save_place_brief so "
            "every traveller can use it."
        )
    return result


def _save_place_brief(user, arguments: dict, channel: str = "mcp") -> dict:
    country = str(arguments.get("country", "")).strip().upper()
    city = str(arguments.get("city", "")).strip()
    existing = PlaceBrief.objects.filter(country=country, city_key=city.casefold()).first()
    fresh_after = timezone.now() - timedelta(days=settings.AGENT_BRIEF_DAYS)
    if existing and existing.checked_at >= fresh_after:
        raise services.ServiceError(
            f"A brief checked on {existing.checked_at:%-d %b %Y} exists; it can be "
            "replaced once it is stale.",
        )
    brief = agent.save_brief(
        country,
        city,
        arguments.get("summary", ""),
        arguments.get("on_the_side", ""),
        arguments.get("sources"),
        PlaceBrief.By.CONNECTOR,
    )
    if brief is None:
        raise services.ServiceError(
            "Not saved: a brief needs a two-letter country code, a summary of a few "
            "sentences and at least one http(s) source.",
        )
    return {"saved": _brief_dict(brief)}


def _guide_key(arguments) -> tuple[str, str, str, str]:
    from . import guides

    country = str(arguments.get("country", "")).strip().upper()
    city = str(arguments.get("city", "")).strip()
    season = str(arguments.get("season", "")).strip().lower()
    language = str(arguments.get("language", "en")).strip().lower() or "en"
    errors = {}
    if not agent.COUNTRY.match(country):
        errors["country"] = "Two-letter code."
    if not city:
        errors["city"] = "A guide is for a city."
    if season not in guides.SEASONS:
        errors["season"] = "One of: " + ", ".join(guides.SEASONS)
    if language not in guides.LANGUAGES:
        errors["language"] = "One of: " + ", ".join(guides.LANGUAGES)
    if errors:
        raise services.ServiceError("Please fix these.", errors)
    return country, city, season, language


def _get_place_guide(user, arguments: dict, channel: str = "mcp") -> dict:
    from . import guides

    country, city, season, language = _guide_key(arguments)
    guide = guides.find(country, city, season, language, user)
    if guide is None:
        return {
            "guide": None,
            "hint": (
                "Not written yet. If you research it, save it with save_place_guide "
                "so every traveller going there in that season can read it."
            ),
        }
    return {
        "guide": guides.guide_dict(guide),
        # Whether save_place_guide would replace it now, for this user.
        "can_replace": guides.can_replace(user, guide),
    }


def _save_place_guide(user, arguments: dict, channel: str = "mcp") -> dict:
    from . import guides
    from .models import PlaceGuide

    country, city, season, language = _guide_key(arguments)
    existing = guides.find(country, city, season, language)
    if existing and existing.language == language and not guides.can_replace(user, existing):
        raise services.ServiceError(
            f"A guide checked on {existing.checked_at:%-d %b %Y} exists. Whoever wrote it "
            "can correct it; anyone else can replace it once it is stale.",
        )
    data = {**arguments, "season": arguments.get("season_notes", "")}
    guide = guides.save(country, city, season, language, data, PlaceGuide.By.CONNECTOR, writer=user)
    if guide is None:
        raise services.ServiceError(
            "Not saved: a guide needs at least four sections of a few sentences each "
            "and at least one http(s) source.",
        )
    return {"saved": guides.guide_dict(guide)}


GUIDE_PARTS = ["how", "season", "history", "customs", "food", "areas", "trips"]
GUIDE_KEY = {
    "country": {"type": "string", "description": "Two-letter country code, e.g. PT"},
    "city": {"type": "string"},
    "season": {"type": "string", "enum": ["dec-feb", "mar-may", "jun-aug", "sep-nov"]},
    "language": {"type": "string", "enum": ["en", "fr", "es", "ar"], "description": "Default en"},
}

TOOLS = [
    Tool(
        name="get_place_guide",
        title="A place guide",
        description=(
            "The shared guidebook chapter on a city in a season: how the place works, "
            "that time of year, history, customs, food, neighbourhoods, day trips and "
            "phrases, with sources. The same for every traveller. Says if none is written."
        ),
        input_schema=_schema(GUIDE_KEY, ("country", "city", "season")),
        scope="read",
        run=_get_place_guide,
        read_only=True,
    ),
    Tool(
        name="save_place_guide",
        title="Save a place guide",
        description=(
            "Save a guidebook chapter you researched on a city in a season, for every "
            "traveller: about the place only, nothing about the user. Each section is "
            "a few plain-text paragraphs. Never invent opening hours or prices. Needs "
            "at least four sections and one source link. Only when none exists in that "
            "language or the existing one is stale; a guide this user's assistant wrote "
            "can be corrected at any time by saving the whole chapter again, with every "
            "section and source, as it replaces the old one."
        ),
        input_schema=_schema(
            {
                **GUIDE_KEY,
                "how": {"type": "string", "description": "Getting around, money, daily rhythm"},
                "season_notes": {"type": "string", "description": "Weather, crowds, what's on"},
                "history": {"type": "string"},
                "customs": {"type": "string"},
                "food": {"type": "string"},
                "areas": {"type": "string", "description": "Neighbourhoods and who each suits"},
                "trips": {"type": "string", "description": "Day trips"},
                "phrase_language": {"type": "string"},
                "phrases": {
                    "type": "array",
                    "items": _schema(
                        {
                            "phrase": {"type": "string"},
                            "meaning": {"type": "string"},
                            "say": {"type": "string", "description": "How to pronounce it"},
                        },
                        ("phrase", "meaning"),
                    ),
                },
                "sources": {
                    "type": "array",
                    "items": _schema(
                        {
                            **SOURCES["items"]["properties"],
                            "parts": {
                                "type": "array",
                                "items": {"type": "string", "enum": GUIDE_PARTS},
                                "description": (
                                    "Which sections it backs up (season for season_notes). When "
                                    "given, a section without any is marked as general knowledge."
                                ),
                            },
                        },
                        ("title", "url"),
                    ),
                    "maxItems": 12,
                },
            },
            ("country", "city", "season", "how", "history", "customs", "food", "sources"),
        ),
        scope="write",
        run=_save_place_guide,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="list_todo",
        title="Before-trip to-do list",
        description=(
            "The user's to-do list for upcoming trips (entry rules, stay limits, "
            "documents, advisories), urgent first, with sources; plus their "
            "private travel details (nationalities, passport expiry month, home "
            "airports, interests) and upcoming stays, for research. "
            "Use this to tell the user what needs doing before a trip. Items with "
            "own_step true are steps the user wrote themselves, for any trip however "
            "far ahead; the rest are worked out or looked up."
        ),
        input_schema=_schema(
            {
                "include_closed": {"type": "boolean", "description": "Also done and dismissed"},
                "id": {"type": "integer", "description": "Only this item, in full"},
            }
        ),
        scope="read",
        run=_list_todo,
        read_only=False,
    ),
    Tool(
        name="save_finding",
        title="Add to the to-do list",
        description=(
            "Save something the user must know or do before a trip, after "
            "researching it. Entry, advisory and health items need at least one "
            "official source link (government, embassy, official e-visa site). "
            "Same key again updates the item. Never book, apply or pay; this "
            "only records. Say it isn't legal or medical advice. For a step of the "
            'user\'s own ("Book the flight by 14 January"), pass own_step true with a '
            "title, and a due date, trip_id or stay_id and private note (detail) if "
            "given: no kind or source is needed, it is seen by the user alone and no "
            "email is sent. Pass id to change one of those steps; only what you pass "
            "changes."
        ),
        input_schema=_schema(
            {
                "key": {"type": "string", "description": "Short id, e.g. 'ge-entry'"},
                "kind": {"type": "string", "enum": Finding.Kind.values},
                "urgency": {"type": "string", "enum": Finding.Urgency.values},
                "title": {"type": "string"},
                "detail": {"type": "string"},
                "country": {"type": "string", "description": "Two-letter code"},
                "stay_id": {"type": "integer"},
                "trip_id": {
                    "type": "string",
                    "description": "Own steps only: the trip it is for (id from list_trips)",
                },
                "due": {**DATE, "description": "Last sensible day to act (YYYY-MM-DD)"},
                "sources": SOURCES,
                "own_step": {
                    "type": "boolean",
                    "description": "A step the user asked to be put on their list",
                },
                "id": {"type": "integer", "description": "An own step to change"},
            },
            (),
        ),
        scope="write",
        run=_save_finding,
        read_only=False,
        idempotent=True,
        destructive=True,
    ),
    Tool(
        name="place_brief",
        title="Place brief",
        description=(
            "Practical notes on a country or city (money, SIM, plugs, getting "
            "around, safety, neighbourhoods, typical prices) and 'on the side' "
            "ideas (co-working, studios, classes), shared by all travellers, "
            "with sources and when checked. Says which are missing."
        ),
        input_schema=_schema(PLACE, ("country",)),
        scope="read",
        run=_place_brief,
        read_only=True,
    ),
    Tool(
        name="save_place_brief",
        title="Save a place brief",
        description=(
            "Save a brief you researched for a country (no city) or city, for "
            "every traveller: about the place only, nothing about the user. Plain "
            "text; prices as 'about ..., as of <month year>'. Needs at least one "
            "source link. Only when none exists or the existing one is stale."
        ),
        input_schema=_schema(
            {
                **PLACE,
                "summary": {"type": "string"},
                "on_the_side": {"type": "string"},
                "sources": SOURCES,
            },
            ("country", "summary", "sources"),
        ),
        scope="write",
        run=_save_place_brief,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="close_todo",
        title="Tick off, dismiss or reopen a to-do item",
        description=(
            "Mark an item on the user's to-do list (id from list_todo) as done when they "
            "say they have dealt with it, dismiss one that doesn't apply to them, or "
            "reopen one. Only on the user's word: an entry rule isn't done because you "
            "read about it. delete removes one of the user's own steps for good."
        ),
        input_schema=_schema(
            {
                "id": {"type": "integer"},
                "action": {"type": "string", "enum": ["done", "dismiss", "reopen", "delete"]},
            },
            ("id", "action"),
        ),
        scope="write",
        read_only=False,
        idempotent=True,
        run=_close_todo,
        destructive=True,
    ),
]

"""Connector tools for the season bank: when to go where.

So an assistant can answer "where should I go in August?" from the bank,
put the answers into an undecided plan for the traveller to weigh, and add
what it has researched itself, with sources. The bank is shared by every
user, so notes are about places only.
"""

from datetime import timedelta

from django.utils import timezone

from . import decide, seasons
from .mcp import DATE, DRY_RUN, INVALID_PARAMS, RpcError, Tool, _date, _schema
from .mcp_agent import SOURCES
from .models_seasons import Destination, SeasonNote
from .pagedata_decide import decision_head
from .pages import url
from .services import NotFound, ServiceError

FRESH_DAYS = 90
NOTE = (
    "Season notes are general guidance: weather varies and festivals move, so "
    "check dates before booking. Notes with no sources are unchecked starter notes."
)


def _suggest(user, arguments: dict, channel: str = "mcp") -> dict:
    start, end = _date(arguments, "start"), _date(arguments, "end")
    decision = None
    if arguments.get("decision"):
        try:
            decision = decide.get_decision(user, str(arguments["decision"]))
        except NotFound:
            raise RpcError(INVALID_PARAMS, "No such decision") from None
        start, end = start or decision.start_date, end or decision.end_date
    if start and end and end < start:
        raise RpcError(INVALID_PARAMS, "end is before start")
    if not (start and end):
        return {
            "gaps": seasons.gaps(user),
            "hint": "Give start and end (or a decision). These are the open stretches "
            "between the user's coming stays.",
        }
    found = seasons.suggest(
        user, start, end,
        tags=arguments.get("tags"),
        cheap=arguments.get("cheap"),
        quiet=arguments.get("quiet"),
        new_only=bool(arguments.get("new_only")),
        decision=decision,
        limit=int(arguments.get("limit") or 6),
    )  # fmt: skip
    return {**found, "url": url("ideas") + f"?start={start}&end={end}", "note": NOTE}


def _get(user, arguments: dict, channel: str = "mcp") -> dict:
    ref = arguments.get("destination")
    if not ref:
        rows = seasons.all_destinations()
        return {
            "destinations": [
                {
                    "id": d.pk,
                    "name": d.name,
                    "country": d.country,
                    "best_months": [n.month for n in d.months.all() if n.rating == "best"],
                    "checked": d.checked_at.date().isoformat() if d.checked_at else None,
                }
                for d in rows
            ],
            "tags": seasons.TAGS,
            "note": NOTE,
        }
    return {"destination": seasons.destination_dict(seasons.find(ref)), "note": NOTE}


def _weigh(user, arguments: dict, channel: str = "mcp") -> dict:
    """Put suggested places into an undecided plan."""
    refs = arguments.get("destinations") or []
    if not isinstance(refs, list) or not refs:
        raise RpcError(INVALID_PARAMS, "destinations is required: ids or names from suggest_places")
    picks = [seasons.find(r) for r in refs]
    by = (channel.split(":", 1)[1] if ":" in channel else "assistant")[:40]
    if arguments.get("decision"):
        try:
            decision = decide.get_decision(user, str(arguments["decision"]))
        except NotFound:
            raise RpcError(INVALID_PARAMS, "No such decision") from None
        if arguments.get("dry_run"):
            return {"dry_run": True, "would_add": [d.name for d in picks], "to": decision.title}
        for d in picks:
            seasons.add_option(user, decision, d, by=by, channel=channel)
    else:
        start, end = _date(arguments, "start"), _date(arguments, "end")
        if not (start and end):
            raise RpcError(INVALID_PARAMS, "Give a decision, or start and end to begin one")
        if arguments.get("dry_run"):
            return {
                "dry_run": True,
                "would_start": f"{start} to {end}",
                "with": [d.name for d in picks],
            }
        decision = seasons.start_decision(user, start, end, picks, by=by, channel=channel)
    return {
        "decision": decision_head(decision),
        "options": [o.title for o in decision.options.all()],
        "hint": "Nothing is planned yet: these are options to compare. save_rating "
        "records how each does on the user's priorities; choosing is the user's.",
    }


def _save(user, arguments: dict, channel: str = "mcp") -> dict:
    name = str(arguments.get("name", "")).strip()
    existing = Destination.objects.filter(name__iexact=name).first()
    fresh = timezone.now() - timedelta(days=FRESH_DAYS)
    if existing and existing.checked_at and existing.checked_at >= fresh:
        raise ServiceError(
            f"Notes checked on {existing.checked_at:%-d %b %Y} exist; they can be "
            "replaced once they are older."
        )
    d = seasons.save_research(arguments, Destination.By.CONNECTOR)
    return {"saved": seasons.destination_dict(d)}


_MONTH = _schema(
    {
        "month": {"type": "integer", "description": "1 to 12"},
        "rating": {"type": "string", "enum": SeasonNote.Rating.values},
        "crowds": {"type": "string", "enum": SeasonNote.Crowds.values},
        "prices": {"type": "string", "enum": SeasonNote.Prices.values},
        "weather": {"type": "string", "description": "One short line, in your own words"},
        "highlight": {"type": "string", "description": "A festival, a season, something to do"},
    },
    ("month", "rating"),
)
_TAGS = {"type": "array", "items": {"type": "string", "enum": list(seasons.TAGS)}}

TOOLS = [
    Tool(
        name="suggest_places",
        title="Where to go, and when",
        description=(
            "Places that suit a stretch of dates, from Vagemo's season bank: weather, "
            "crowds, prices and what is on, month by month, with reasons. Use this when "
            "the user asks where to go, or has a gap to fill. Reads their interests and "
            "priorities unless you pass tags. With no dates, returns the open stretches "
            "between their coming stays. Then offer weigh_places to compare the ones "
            "they like."
        ),
        input_schema=_schema(
            {
                "start": DATE,
                "end": DATE,
                "decision": {"type": "string", "description": "Use this decision's dates"},
                "tags": {**_TAGS, "description": "What they want; leave out to use what they like"},
                "cheap": {"type": "boolean", "description": "Favour low cost"},
                "quiet": {"type": "boolean", "description": "Favour few tourists"},
                "new_only": {
                    "type": "boolean",
                    "description": "Leave out countries they've been to",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 20},
            }
        ),
        scope="read",
        run=_suggest,
        read_only=True,
    ),
    Tool(
        name="get_season_notes",
        title="A destination's year",
        description=(
            "Month-by-month notes on one destination in the season bank (id or name), "
            "or, with no destination, the list of all of them with their best months."
        ),
        input_schema=_schema({"destination": {"type": "string"}}),
        scope="read",
        run=_get,
        read_only=True,
    ),
    Tool(
        name="weigh_places",
        title="Compare suggested places",
        description=(
            "Put places from suggest_places into an undecided plan as options to "
            "compare: a new one for start and end, or an existing decision. Books "
            "nothing and adds no stays; the user chooses later."
        ),
        input_schema=_schema(
            {
                "destinations": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
                "decision": {"type": "string", "description": "Add to this decision"},
                "start": DATE,
                "end": DATE,
                "dry_run": DRY_RUN,
            },
            ("destinations",),
        ),
        scope="write",
        read_only=False,
        run=_weigh,
    ),
    Tool(
        name="save_season_notes",
        title="Add to the season bank",
        description=(
            "Save what you researched about when to visit a destination: shared with "
            "every user, so about the place only. Needs at least one http(s) source. "
            "Write notes in your own words; never paste text from a guide or website. "
            "A new destination needs all twelve months, lat and lng. Notes checked in "
            "the last 90 days can't be replaced."
        ),
        input_schema=_schema(
            {
                "name": {
                    "type": "string",
                    "description": "e.g. 'Dolomites'; an existing name updates it",
                },
                "country": {"type": "string", "description": "Two-letter code"},
                "kind": {"type": "string", "enum": Destination.Kind.values},
                "lat": {"type": "number"},
                "lng": {"type": "number"},
                "pitch": {"type": "string", "description": "Why go, in a sentence or two"},
                "climate": {"type": "string", "description": "How the year goes"},
                "tags": _TAGS,
                "cost": {"type": "string", "enum": Destination.Cost.values},
                "months": {"type": "array", "items": _MONTH, "maxItems": 12},
                "sources": SOURCES,
            },
            ("name", "sources"),
        ),
        scope="write",
        read_only=False,
        run=_save,
        destructive=True,
    ),
]

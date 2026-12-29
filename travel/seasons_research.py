"""Research for the season bank: Claude, with web search, reads about one
destination and records what each month is like, with sources.

It writes its own short notes from several sources and links them; it never
copies a publisher's text. Run by `manage.py research_seasons`, a few
destinations a week, the least recently checked first. Nothing about any
user is sent: only the destination's name and country.
"""

import logging

from . import agent, countries, seasons
from .models import AgentRun
from .models_seasons import Destination, SeasonNote

log = logging.getLogger(__name__)

SYSTEM = """You research travel destinations for a season guide: for one destination, \
what each month of the year is like for a visitor.

Use web search. Read at least three independent sources, such as the national or \
regional tourist board, a meteorological service or climate table, and established \
travel guides. Then call record_season once.

Rules:
- Write every note in your own words. Never copy or closely paraphrase sentences \
from a source. Facts (temperatures, rainy months, festival dates) are fine; wording is yours.
- List the sources you actually used, with their page titles and links.
- Be honest about bad months: heat, rain, smoke, closures, crowds, prices.
- rating: best (the months to aim for), good, fair (fine, with drawbacks), avoid.
- crowds and prices are relative to the destination's own year.
- weather: one short line, with typical daytime temperature in Celsius.
- highlight: one thing that makes the month special (a festival, a harvest, wildlife, \
a season), or an empty string. Do not invent events.
- pitch: one or two sentences on why someone would go.
- If the destination spans regions with different seasons, say so in climate."""

_MONTH = {
    "type": "object",
    "properties": {
        "month": {"type": "integer"},
        "rating": {"type": "string", "enum": SeasonNote.Rating.values},
        "crowds": {"type": "string", "enum": SeasonNote.Crowds.values},
        "prices": {"type": "string", "enum": SeasonNote.Prices.values},
        "weather": {"type": "string"},
        "highlight": {"type": "string"},
    },
    "required": ["month", "rating", "crowds", "prices", "weather", "highlight"],
    "additionalProperties": False,
}
RECORD_TOOL = {
    "name": "record_season",
    "description": "Record the season notes for the destination. Call once, at the end.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "pitch": {"type": "string"},
            "climate": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string", "enum": list(seasons.TAGS)}},
            "cost": {"type": "string", "enum": Destination.Cost.values},
            "months": {"type": "array", "items": _MONTH},
            "sources": agent._SOURCES,
        },
        "required": ["pitch", "climate", "tags", "cost", "months", "sources"],
        "additionalProperties": False,
    },
}


def research(destination: Destination) -> tuple[Destination, AgentRun]:
    """Look one destination up and store what comes back. Its cost is
    logged as a run of nobody's, which counts towards the server's ceiling. Raises
    agent.AgentError or services.ServiceError if nothing usable did."""
    run = agent.start(None, AgentRun.Purpose.SEASONS)
    prompt = (
        f"Destination: {destination.name}, {countries.name(destination.country)}.\n"
        f"What we have now (unchecked starter notes): {destination.pitch} {destination.climate}\n"
        "Research it and record all twelve months."
    )
    try:
        data = agent.call(prompt, run, system=SYSTEM, tool=RECORD_TOOL)
        run.status = AgentRun.Status.OK
    except Exception as exc:
        run.error = f"{type(exc).__name__}: {exc}"[:500]
        raise
    finally:
        agent.finish(run)
        log.info(
            "season research %s: %s in, %s out, %s searches, about $%s",
            destination.name, run.input_tokens, run.output_tokens, run.web_searches,
            run.cost_usd,
        )  # fmt: skip
    data = {**data, "name": destination.name, "country": destination.country}
    return seasons.save_research(data, Destination.By.AGENT), run

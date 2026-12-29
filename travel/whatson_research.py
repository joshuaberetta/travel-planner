"""Research for What's on: Claude, with web search, looks for events in one
city in one month and records them, each with a link to where it was found.

It writes its own one-line notes and links the source; it never copies a
listing's text. Nothing about any user is sent: only the city, the country
and the month. Run from `manage.py run_agent`, a city-month or so an hour,
for the places people will be in soonest (whatson.wanted).
"""

import logging
from datetime import timedelta

from django.conf import settings

from . import agent, countries, whatson
from .models import AgentRun
from .models_whatson import Happening

log = logging.getLogger(__name__)

KINDS = [k for k in Happening.Kind.values if k != Happening.Kind.MEETUP]

SYSTEM = """You find events for travellers: what is on in one city during one month, \
for someone visiting.

Use web search. Look at the city's official tourism or culture calendar, the main \
venues' own programmes, and established listings. Then call record_events once.

Rules:
- Only real, dated events open to the public that you found on a page: concerts, \
festivals, exhibitions with an opening or closing in the month, matches, markets, \
food events, talks, public holidays with celebrations. Never invent or guess one. \
If you find little, record little.
- Not permanent attractions, not tours sold every day, not venues with nothing dated.
- url: the page where you read about that event, the organiser's own page when there is one.
- starts and ends: ISO dates (YYYY-MM-DD). Something weekly goes in once, with its \
first day in the month and "every Saturday morning" in time.
- time: the start time as the page gives it, or an empty string.
- summary: one or two plain sentences in your own words on what it is and who would \
like it. Never copy a listing's text.
- price: "free", a price with its currency, or an empty string if the page doesn't say.
- kind: the closest fit; "other" if none is.
- At most 25, the ones a visitor would most want to know about, across different kinds."""

RECORD_TOOL = {
    "name": "record_events",
    "description": "Record the events found for the city and month. Call once, at the end.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "events": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "kind": {"type": "string", "enum": KINDS},
                        "starts": {"type": "string"},
                        "ends": {"type": "string"},
                        "time": {"type": "string"},
                        "venue": {"type": "string"},
                        "summary": {"type": "string"},
                        "price": {"type": "string"},
                        "url": {"type": "string"},
                    },
                    "required": [
                        "title", "kind", "starts", "ends", "time", "venue", "summary", "price",
                        "url",
                    ],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["events"],
        "additionalProperties": False,
    },
}  # fmt: skip


def research(target: whatson.Target) -> tuple[int, AgentRun]:
    """Search one city-month and store what comes back. Its cost is logged as
    a run of nobody's, which counts towards the server's ceiling. Raises
    agent.AgentError if nothing usable did; the search is recorded either way,
    so a place that keeps failing isn't tried every hour."""
    run = agent.start(None, AgentRun.Purpose.EVENTS)
    last = (target.month + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    prompt = (
        f"City: {target.city}, {countries.name(target.country)}.\n"
        f"From {target.month.isoformat()} to {last.isoformat()}.\n"
        "Find what is on and record it."
    )
    try:
        data = agent.call(prompt, run, system=SYSTEM, tool=RECORD_TOOL)
        run.status = AgentRun.Status.OK
    except Exception as exc:
        run.error = f"{type(exc).__name__}: {exc}"[:500]
        if isinstance(exc, agent.AgentError):
            whatson.searched(target, 0, str(exc))
        raise
    finally:
        agent.finish(run)
        log.info(
            "events research %s %s: %s in, %s out, %s searches, about $%s",
            target.city, target.month, run.input_tokens, run.output_tokens,
            run.web_searches, run.cost_usd,
        )  # fmt: skip
    found = whatson.save_found(target, data.get("events"))
    whatson.searched(target, found)
    return found, run


def run_due(limit: int | None = None) -> tuple[int, int]:
    """Research what is most wanted, within this month's allowance. Returns
    (city-months searched, events stored)."""
    limit = settings.EVENTS_PER_RUN if limit is None else limit
    left = settings.EVENTS_PER_MONTH - whatson.searches_this_month()
    done = found = 0
    for target in whatson.wanted(limit=max(0, min(limit, left))):
        if reason := agent.paused_for_everyone():
            log.info("events research: %s", reason)
            break
        try:
            found += research(target)[0]
            done += 1
        except agent.AgentError as exc:
            log.warning("Events research for %s failed: %s", target.city, exc)
        except Exception:  # noqa: BLE001 - one city's trouble must not stop the to-do run
            log.exception("Events research for %s failed", target.city)
            whatson.searched(target, 0, "error")
    return done, found

"""Research for an undecided plan (milestone L5): the built-in agent rates
each open option on the priorities the traveller picks, with sources.

What goes to the model is only what the rating needs: each option's places
and dates, where the traveller is coming from and going next, and the
label, weight and note of the priorities they ticked. Not the decision's
title or notes, not their budget, not who they are. A priority can say
something private, so nothing is sent until they ask, and they choose
which ones.

Ratings are saved through decide.save_rating, so a rating the traveller
set themselves is never overwritten, and the ranking (decide.rank) stays
plain arithmetic. A rating without a source is saved as "unknown".
"""

import logging
from datetime import timedelta

from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from . import agent, billing, decide, findings, jobs, vee, wall
from .language import speaking
from .models import AgentRun, DecisionResearch
from .models_decide import Decision, Option, Rating, Weight

log = logging.getLogger(__name__)

BY = "Vagemo research"
STALE = timedelta(minutes=6)
MAX_OPTIONS = 6
MAX_PRIORITIES = 8

SYSTEM = """You help a traveller compare options for a stretch of travel they haven't \
decided. For each option and each priority, find out how the option does and rate it.

Ratings: "strong" (clearly good on this), "fine" (acceptable, nothing special), "weak" \
(a real drawback), "unknown" (you couldn't find out, or it depends on things you don't know).

Rules:
- Search the web. Judge each option for the dates given: the season matters.
- Every rating except "unknown" needs at least one source you actually read. Prefer \
official and well-established sources, and give their addresses exactly as the search \
returned them.
- "unknown" is a good answer. Never guess to fill a gap, and never rate up to be kind.
- An option with several stops is rated as a whole; say in the note which stop decides it.
- The note is one or two plain sentences, under 350 characters in all, saying why, with \
figures where you have them ("about 14 C and 11 rainy days in March"). No advice on which \
option to choose: the traveller weighs them.
- Rate every option on every priority, by their numbers.
Record everything once with record_ratings."""

TOOL = {
    "name": "record_ratings",
    "description": "Save the ratings for every option on every priority.",
    "input_schema": {
        "type": "object",
        "properties": {
            "ratings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "option": {"type": "integer"},
                        "priority": {"type": "integer"},
                        "rating": {"type": "string", "enum": ["strong", "fine", "weak", "unknown"]},
                        "note": {"type": "string"},
                        "sources": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "title": {"type": "string"},
                                    "url": {"type": "string"},
                                },
                                "required": ["url"],
                            },
                        },
                    },
                    "required": ["option", "priority", "rating", "note"],
                },
            },
            "summary": {
                "type": "string",
                "description": (
                    "Two sentences, under 500 characters, on what you could and couldn't find out."
                ),
            },
        },
        "required": ["ratings"],
    },
}


class ResearchError(Exception):
    pass


def open_options(decision: Decision) -> list[Option]:
    return [
        o for o in decide.options_of(decision) if o.status == Option.Status.OPEN and o.stops.all()
    ][:MAX_OPTIONS]


def askable(decision: Decision) -> list:
    """The priorities research can be asked about: all but the skipped."""
    return [p for p in decide.priorities_of(decision) if p.weight != Weight.SKIP]


def blocked(user, decision: Decision) -> str:
    if not agent.configured():
        return _("Research can't be run on this server yet.")
    if not billing.has_feature(user, "agent"):
        return _("Research on a decision is part of Plus and Max.")
    if decision.status != Decision.Status.OPEN:
        return _("This one is no longer undecided.")
    if not open_options(decision):
        return _("Add an option with at least one stop first.")
    if not askable(decision):
        return _("Add something that matters to you first.")
    return agent.over_limit(user)


def _settle(decision: Decision) -> None:
    working = decision.research.filter(status=DecisionResearch.Status.WORKING)
    for row, restarted in agent.lost(working, "created", STALE):
        row.status = DecisionResearch.Status.FAILED
        row.error = agent.RESTARTED if restarted else agent.TOO_LONG
        row.save(update_fields=["status", "error"])


def working(decision: Decision) -> bool:
    _settle(decision)
    return decision.research.filter(status=DecisionResearch.Status.WORKING).exists()


def request(user, decision: Decision, priority_ids) -> DecisionResearch:
    """Ask for research on the ticked priorities."""
    reason = blocked(user, decision)
    if reason:
        raise ResearchError(reason)
    if working(decision):
        raise ResearchError(_("Research on this is already running."))
    wanted = {int(i) for i in priority_ids if str(i).isdigit()}
    chosen = [p.pk for p in askable(decision) if p.pk in wanted]
    if not chosen:
        raise ResearchError(_("Tick at least one thing to research."))
    if len(chosen) > MAX_PRIORITIES:
        raise ResearchError(
            _("Pick at most %(n)s things to research at a time.") % {"n": MAX_PRIORITIES}
        )
    try:
        run = agent.book(user, AgentRun.Purpose.DECIDE)
    except agent.AgentError as e:
        raise ResearchError(str(e)) from None
    row = DecisionResearch.objects.create(decision=decision, user=user, priorities=chosen, run=run)
    launch(row.pk)
    return row


def launch(pk: int) -> None:
    jobs.launch(f"decide-{pk}", lambda: research(pk))


def _where(stay) -> str:
    if stay is None:
        return "not known"
    place = stay.place
    return ", ".join(x for x in (place.city or place.name, place.country) if x)


def prompt_for(user, decision: Decision, options, priorities) -> str:
    """Exactly what is sent. Kept in one place so it can be checked."""
    before, after = decide.around(user, decision)
    lines = [
        f"The open stretch: {decision.start_date:%-d %B %Y} to {decision.end_date:%-d %B %Y}.",
        f"Coming from: {_where(before)}. Going on to: {_where(after)}.",
        "",
        "Options:",
    ]
    for number, option in enumerate(options, 1):
        legs = decide.schedule(decision, option.stops.all())
        stops = "; ".join(
            f"{_where(leg.stop)} ({leg.start:%-d %b} to {leg.end:%-d %b}, {leg.nights} nights)"
            for leg in legs
        )
        lines.append(f"{number}. {stops}")
    lines += ["", "Priorities:"]
    for number, priority in enumerate(priorities, 1):
        weight = decide.english(priority.get_weight_display)
        note = f" ({priority.note})" if priority.note else ""
        lines.append(f"{number}. {priority.label}{note} [{weight}]")
    return "\n".join(lines)


def research(pk: int) -> DecisionResearch:
    row = DecisionResearch.objects.select_related("decision", "user__profile").get(pk=pk)
    with wall.background(row.user):
        return _research(row)


def _research(row: DecisionResearch) -> DecisionResearch:
    decision, user = row.decision, row.user
    options = open_options(decision)
    priorities = [p for p in askable(decision) if p.pk in set(row.priorities)]
    row.run = run = row.run or agent.start(user, AgentRun.Purpose.DECIDE)
    row.save(update_fields=["run"])
    try:
        if not options or not priorities:
            raise agent.AgentError("Nothing left to research.")
        data = agent.call(prompt_for(user, decision, options, priorities), run, SYSTEM, TOOL)
        row.saved, row.kept = save(user, options, priorities, data.get("ratings"))
        if not row.saved and not row.kept:
            raise agent.AgentError("No usable ratings came back.")
        row.summary = findings.whole(data.get("summary"), 600)
        run.status, row.status = AgentRun.Status.OK, DecisionResearch.Status.DONE
    except Exception as exc:
        log.exception("decision research=%s failed", row.pk)
        run.status, run.error = AgentRun.Status.FAILED, str(exc)[:500]
        row.status = DecisionResearch.Status.FAILED
        row.error = _("The research didn't work this time. Try again later.")
    agent.finish(run)
    row.save()
    if row.status == DecisionResearch.Status.DONE:
        with speaking(user):
            page = reverse("travel:decision_detail", args=[decision.code])
            ref = f"decision {decision.pk}"
            vee.write(
                user,
                "research",
                _("The research on “%(title)s” is ready") % {"title": decision.title},
                links=[vee.link(decision.title, page, icon="branch", ref=ref)],
                once=f"decision run {run.pk}",
            )
    return row


def save(user, options, priorities, ratings) -> tuple[int, int]:
    """Store what came back. Returns (saved, kept): kept are the traveller's
    own ratings, left as they were."""
    saved = kept = 0
    seen = set()
    for item in ratings if isinstance(ratings, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            option = options[int(item.get("option")) - 1]
            priority = priorities[int(item.get("priority")) - 1]
        except (TypeError, ValueError, IndexError):
            continue
        if int(item["option"]) < 1 or int(item["priority"]) < 1:
            continue
        if (option.pk, priority.pk) in seen:
            continue
        seen.add((option.pk, priority.pk))
        rating = str(item.get("rating", ""))
        if rating not in Rating.values:
            continue
        sources = findings.clean_sources(item.get("sources"))
        if rating != Rating.UNKNOWN and not sources:
            rating = Rating.UNKNOWN  # no source, no claim
        note = findings.whole(item.get("note"), 400)  # what a rating holds
        _rating, stored = decide.save_rating(user, option, priority, rating, note, sources, by=BY)
        saved += stored
        kept += not stored
    return saved, kept


def for_page(user, decision: Decision) -> dict:
    """The research card on a decision's page."""
    busy = working(decision)
    last = decision.research.first()
    said = ""
    if last and last.status == DecisionResearch.Status.DONE:
        said = ngettext(
            "Researched and saved %(count)s rating.",
            "Researched and saved %(count)s ratings.",
            last.saved,
        ) % {"count": last.saved}
        if last.kept:
            said += " " + ngettext(
                "Left %(count)s of your own as it was.",
                "Left %(count)s of your own as they were.",
                last.kept,
            ) % {"count": last.kept}
    return {
        "available": agent.configured(),
        "working": busy,
        "blocked": "" if busy else blocked(user, decision),
        "priorities": [{"id": p.pk, "label": p.label, "note": p.note} for p in askable(decision)],
        "most": MAX_PRIORITIES,
        "options": len(open_options(decision)),
        "last": said,
        "summary": last.summary if last and last.status == DecisionResearch.Status.DONE else "",
        "failed": last.error if last and last.status == DecisionResearch.Status.FAILED else "",
    }

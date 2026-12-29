"""The assistant on the bucket list (paid plans): research on one adventure,
and ideas from a sentence.

Research: Claude, with web search, looks into one adventure and records when
to go, what it costs, who runs or rents what, the paperwork and the risks,
with sources. Asked for on the adventure's page (or when one is added, for
people who turned research on), done by the next hourly `run_agent`.

Ideas: someone writes what they are dreaming about ("a motorbike trip
somewhere, two weeks, $3,000") and gets a few options to add to their list.
No web search, so it answers in seconds from what the model knows; it says
so, and research on an option that is added checks it.

What is sent: the adventure's title, notes, place, months and length (for
ideas: the sentence they wrote and their last few), their home currency and
nationalities. Never names, friends, who would join, or anything else from
the account. Every run is logged with its cost against the person's monthly
budget (agent.over_limit).
"""

import logging
import threading
from datetime import timedelta

import anthropic
from django.conf import settings
from django.db import connection
from django.utils import timezone
from django.utils.translation import gettext as _

from . import agent, billing, bucket, countries, findings, services, wall
from .dates import write
from .forms_bucket import AdventureForm
from .models import AgentRun
from .models_bucket import Adventure, AdventureResearch, IdeaRequest

log = logging.getLogger(__name__)

PER_PASS = 3  # adventures researched for one person in one run_agent
STALE = timedelta(minutes=4)  # an idea request with no answer after this has failed
MAX_TEXT = 1000
KINDS = ["tour", "rental", "guide", "transport", "permit", "community", "other"]

RESEARCH_SYSTEM = """You research one travel idea from someone's bucket list, so that they \
can decide whether, when and how to do it. It has no dates yet.

Use web search. Read several independent sources: official tourism and government \
pages, operators' own sites, recent trip reports. Then call record_adventure once.

Rules:
- Write in your own words; never copy sentences from a source. List the sources you used.
- best_months: the months (1-12) that suit this trip, for the weather, roads, passes, \
seasons or crowds. season: one or two sentences on why, and what the other months are like.
- days_min and days_max: how long people usually take for it. 0 if you can't tell.
- cost_low and cost_high: a realistic range for the whole trip for one person, without \
flights from home, in cost_currency (the person's currency if given). cost_note: what \
that covers and the biggest items. Use 0 and say so if you found no figures; never guess.
- contacts: up to six operators, rental firms, guides or associations worth writing to, \
each with what they offer and their own website. Only ones you found on the web, with \
the link you read. Don't rank them and don't promise quality.
- steps: three to six things to arrange, in order, each one short sentence.
- paperwork: visas, permits, licences, insurance, for the nationalities given. Say when \
a rule should be checked with the embassy.
- risks: the honest ones (safety, health, season, altitude, closures), briefly.
- If the idea names no place, pick the two or three places it is best done and say so \
in summary; give best_months for the first.
- Don't book, and don't tell the person to pay anyone."""

RESEARCH_TOOL = {
    "name": "record_adventure",
    "description": "Record the research on the adventure. Call once, at the end.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "best_months": {"type": "array", "items": {"type": "integer"}},
            "season": {"type": "string"},
            "days_min": {"type": "integer"},
            "days_max": {"type": "integer"},
            "cost_low": {"type": "integer"},
            "cost_high": {"type": "integer"},
            "cost_currency": {"type": "string"},
            "cost_note": {"type": "string"},
            "contacts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "kind": {"type": "string", "enum": KINDS},
                        "note": {"type": "string"},
                        "url": {"type": "string"},
                    },
                    "required": ["name", "kind", "note", "url"],
                    "additionalProperties": False,
                },
            },
            "steps": {"type": "array", "items": {"type": "string"}},
            "paperwork": {"type": "string"},
            "risks": {"type": "string"},
            "sources": agent._SOURCES,
        },
        "required": [
            "summary", "best_months", "season", "days_min", "days_max", "cost_low", "cost_high",
            "cost_currency", "cost_note", "contacts", "steps", "paperwork", "risks", "sources",
        ],
        "additionalProperties": False,
    },
}  # fmt: skip

IDEAS_SYSTEM = """You help someone fill their travel bucket list. They describe what \
they are dreaming about, often loosely: a kind of trip, a budget, how long they have. \
Suggest three to five concrete adventures that fit, different from each other, and call \
suggest_adventures once.

Rules:
- You have no web search here: answer from what you know, and keep to things that are \
well established. Don't invent operators, prices or events. Their list can research \
each idea afterwards, with sources.
- title: how they'd write it on a list, e.g. "Motorbike through the Atlas and the Sahara".
- place: the country or region, in English, as one name a map search would find \
("Morocco", "Ladakh"). country: its ISO 3166-1 alpha-2 code, or "" if it spans several.
- why: two or three sentences on why it fits what they asked, including the budget and \
time if they gave them. Be honest when it is a stretch.
- months: the months (1-12) that suit it. days: a sensible length within the time they have.
- budget: one short line, rough, in the currency they used, e.g. "about $2,500 without flights".
- reply: one or two friendly sentences introducing the options, or asking the one \
question that would help most if what they wrote is too thin to go on (then give your \
best guesses anyway).
- If they ask for something that isn't about travel, say so in reply and give no options."""

IDEAS_TOOL = {
    "name": "suggest_adventures",
    "description": "Give the options. Call once.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "reply": {"type": "string"},
            "options": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "place": {"type": "string"},
                        "country": {"type": "string"},
                        "why": {"type": "string"},
                        "months": {"type": "array", "items": {"type": "integer"}},
                        "days": {"type": "integer"},
                        "budget": {"type": "string"},
                    },
                    "required": ["title", "place", "country", "why", "months", "days", "budget"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["reply", "options"],
        "additionalProperties": False,
    },
}


class ResearchError(Exception):
    pass


# --- Who may ------------------------------------------------------------------


def blocked(user) -> str:
    """Why the assistant can't work for this person now, or ""."""
    if not agent.configured():
        return _("The assistant isn't set up on this server.")
    if not billing.has_feature(user, "agent"):
        return _("Research and ideas from the assistant are part of Plus.")
    return agent.over_limit(user)


def state(user) -> dict:
    """For the pages: whether the assistant is on offer, and how much of the
    month is used."""
    has = billing.has_feature(user, "agent")
    return {
        "on": agent.configured(),
        "has": has,
        "blocked": blocked(user),
        "usage": agent.usage(user) if has and agent.configured() else None,
    }


# --- Research on one adventure ------------------------------------------------


def _months(raw) -> list[int]:
    seen = []
    for m in raw if isinstance(raw, list) else []:
        if isinstance(m, int) and 1 <= m <= 12 and m not in seen:
            seen.append(m)
    return seen


def _int(raw, most: int) -> int:
    return raw if isinstance(raw, int) and not isinstance(raw, bool) and 0 < raw <= most else 0


def _text(raw, most: int) -> str:
    return str(raw or "").strip()[:most]


def clean(data: dict) -> dict:
    """What came back, checked: only http(s) links, sane numbers, capped
    lengths. Raises ResearchError when there is nothing usable."""
    sources = findings.clean_sources(data.get("sources"))
    summary = _text(data.get("summary"), 2000)
    if len(summary) < 40 or not sources:
        raise ResearchError("Nothing usable came back (no summary or no sources).")
    contacts = []
    for c in data.get("contacts") if isinstance(data.get("contacts"), list) else []:
        link = findings.clean_sources([{"title": c.get("name"), "url": c.get("url")}])
        if link and _text(c.get("name"), 120):
            contacts.append(
                {
                    "name": _text(c.get("name"), 120),
                    "kind": c.get("kind") if c.get("kind") in KINDS else "other",
                    "note": _text(c.get("note"), 300),
                    "url": link[0]["url"],
                }
            )
    low, high = _int(data.get("cost_low"), 10**7), _int(data.get("cost_high"), 10**7)
    currency = _text(data.get("cost_currency"), 3).upper()
    days_min, days_max = _int(data.get("days_min"), 730), _int(data.get("days_max"), 730)
    steps = data.get("steps") if isinstance(data.get("steps"), list) else []
    return {
        "summary": summary,
        "best_months": _months(data.get("best_months")),
        "season": _text(data.get("season"), 800),
        "days_min": min(days_min, days_max) if days_min and days_max else days_min or days_max,
        "days_max": max(days_min, days_max),
        "cost_low": min(low, high) if low and high else low or high,
        "cost_high": max(low, high),
        "cost_currency": currency if len(currency) == 3 and currency.isalpha() else "",
        "cost_note": _text(data.get("cost_note"), 600),
        "contacts": contacts[:6],
        "steps": [_text(s, 240) for s in steps if _text(s, 240)][:6],
        "paperwork": _text(data.get("paperwork"), 1200),
        "risks": _text(data.get("risks"), 1200),
        "sources": sources,
    }


def request(user, adventure: Adventure) -> AdventureResearch:
    """Ask for research on your own adventure; the next run does it."""
    if adventure.owner_id != user.pk:
        raise ResearchError(_("Only the person whose adventure it is can ask for research."))
    reason = blocked(user)
    if reason:
        raise ResearchError(reason)
    row, _created = AdventureResearch.objects.get_or_create(adventure=adventure)
    busy = row.requested_at and row.requested_at > timezone.now() - STALE
    row.requested_at = timezone.now()
    row.error = ""
    row.save(update_fields=["requested_at", "error"])
    if wall.is_test(user) and not busy:
        launch_research(row.pk)  # the hourly job leaves the test accounts out
    return row


def launch_research(pk: int) -> None:
    """Research one adventure now, in the background: for a test account."""

    def work():
        try:
            row = AdventureResearch.objects.select_related(
                "adventure__place", "adventure__owner__profile"
            ).get(pk=pk)
            with wall.background(row.adventure.owner):
                research(row)
        finally:
            connection.close()

    threading.Thread(target=work, name=f"adventure-{pk}", daemon=True).start()


def request_if_wanted(user, adventure: Adventure) -> bool:
    """When an adventure is added: research it without being asked, for
    people who turned research on and have budget left."""
    if not user.profile.agent_research or blocked(user):
        return False
    request(user, adventure)
    return True


def waiting(user):
    return (
        AdventureResearch.objects.filter(adventure__owner=user, requested_at__isnull=False)
        .select_related("adventure", "adventure__place", "adventure__owner")
        .order_by("requested_at")
    )


def prompt_for(adventure: Adventure) -> str:
    profile = adventure.owner.profile
    place = adventure.place
    where = "not decided" if place is None else str(place)
    if place is not None and place.country:
        where += f" ({countries.name(place.country)}, {place.country})"
    lines = [
        f"Today: {timezone.localdate().isoformat()}",
        f"The idea: {adventure.title}",
        f"Where: {where}",
        f"Their notes: {adventure.notes.strip()[:1500] or 'none'}",
        "Months they have in mind: "
        + (", ".join(str(m) for m in adventure.month_list) or "not decided"),
        "Length they have in mind: "
        + (f"{adventure.days} days" if adventure.days else "not decided"),
        f"Their currency: {profile.home_currency or 'not given'}",
        f"Their nationalities (ISO codes): {profile.nationalities or 'not given'}",
        "Research it and record what you find.",
    ]
    return "\n".join(lines)


def research(row: AdventureResearch) -> AgentRun:
    """Research one adventure and store what came back. Always returns the
    logged run; a failure is kept on the row for its owner to see."""
    adventure = row.adventure
    run = agent.start(adventure.owner, AgentRun.Purpose.ADVENTURE)
    row.requested_at = None
    try:
        data = agent.call(prompt_for(adventure), run, system=RESEARCH_SYSTEM, tool=RESEARCH_TOOL)
        row.data = clean(data)
        row.researched_at = timezone.now()
        row.error = ""
        run.status = AgentRun.Status.OK
    except (agent.AgentError, ResearchError, anthropic.AnthropicError) as e:
        log.error("adventure research run=%s failed: %s", run.pk, type(e).__name__, exc_info=True)
        run.error = f"{type(e).__name__}: {e}"[:1000]
        row.error = _("The research didn't come back. Ask again later.")
    row.save()
    return agent.finish(run)


def run_waiting(user) -> list[AgentRun]:
    """What run_agent calls: the person's waiting research, a few at a time,
    stopping when their budget does."""
    runs = []
    for row in waiting(user)[:PER_PASS]:
        if blocked(user):
            break
        runs.append(research(row))
    return runs


def use(user, adventure: Adventure) -> bool:
    """Take the months and length the research found onto the adventure."""
    row = AdventureResearch.objects.filter(adventure=adventure, adventure__owner=user).first()
    if row is None or not row.data:
        return False
    months, days = row.data.get("best_months") or [], row.data.get("days_min") or 0
    if months:
        adventure.months = ",".join(str(m) for m in months)
    if days and not adventure.days:
        longest = row.data.get("days_max") or 0
        adventure.days = days
        adventure.days_max = longest if longest > days else None
    adventure.save(update_fields=["months", "days", "days_max", "updated"])
    return bool(months or days)


def for_page(adventure: Adventure, viewer) -> dict | None:
    """The research as the adventure's page shows it. Everyone who can see
    the adventure sees what was found; only its owner sees the state."""
    row = AdventureResearch.objects.filter(adventure=adventure).first()
    own = adventure.owner_id == viewer.pk
    if row is None or not (row.data or own):
        return None
    return {
        "data": row.data or None,
        "when": write(timezone.localtime(row.researched_at), "j F Y") if row.researched_at else "",
        "pending": bool(row.requested_at) if own else False,
        "error": row.error if own else "",
    }


# --- Ideas from a sentence ----------------------------------------------------


def thread(user):
    """The person's asks and answers, oldest first; a pending one that never
    got its answer (the server restarted) is marked failed."""
    cutoff = timezone.now() - STALE
    IdeaRequest.objects.filter(
        user=user, status=IdeaRequest.Status.PENDING, created__lt=cutoff
    ).update(status=IdeaRequest.Status.FAILED)
    return IdeaRequest.objects.filter(user=user)


def ask(user, text: str) -> IdeaRequest:
    text = (text or "").strip()
    if not text:
        raise ResearchError(_("Write what you're dreaming about first."))
    if len(text) > MAX_TEXT:
        raise ResearchError(_("That's too long: keep it under 1,000 characters."))
    reason = blocked(user)
    if reason:
        raise ResearchError(reason)
    if thread(user).filter(status=IdeaRequest.Status.PENDING).exists():
        raise ResearchError(_("Still thinking about your last one. Give it a moment."))
    idea = IdeaRequest.objects.create(user=user, text=text)
    launch(idea.pk)
    return idea


def launch(pk: int) -> None:
    """Answer in the background, so the page comes back at once and polls.
    A thread, not a queue: an answer lost to a restart is marked failed by
    thread() and costs the person one more click."""

    def work():
        try:
            answer(pk)
        finally:
            connection.close()

    threading.Thread(target=work, name=f"idea-{pk}", daemon=True).start()


def _earlier(idea: IdeaRequest) -> str:
    before = list(
        IdeaRequest.objects.filter(
            user=idea.user, status=IdeaRequest.Status.OK, created__lt=idea.created
        ).order_by("-created")[:3]
    )
    lines = []
    for old in reversed(before):
        titles = "; ".join(o.get("title", "") for o in old.options)
        lines.append(f"- They asked: {old.text[:300]}\n  You suggested: {titles or 'nothing'}")
    return "\n".join(lines)


def clean_options(raw) -> list[dict]:
    out = []
    for o in raw if isinstance(raw, list) else []:
        title = _text(o.get("title"), 200)
        if not title:
            continue
        country = _text(o.get("country"), 10).upper()
        out.append(
            {
                "title": title,
                "place": _text(o.get("place"), 120),
                "country": country if agent.COUNTRY.match(country) else "",
                "why": _text(o.get("why"), 700),
                "months": _months(o.get("months")),
                "days": _int(o.get("days"), 730),
                "budget": _text(o.get("budget"), 160),
            }
        )
    return out[:5]


def answer(pk: int) -> IdeaRequest | None:
    idea = IdeaRequest.objects.select_related("user", "user__profile").filter(pk=pk).first()
    if idea is None or idea.status != IdeaRequest.Status.PENDING:
        return idea
    with wall.background(idea.user):
        return _answer(idea)


def _answer(idea: IdeaRequest) -> IdeaRequest:
    user = idea.user
    run = agent.start(user, AgentRun.Purpose.IDEAS)
    have = "; ".join(a.title for a in bucket.mine(user)[:30])
    earlier = _earlier(idea)
    prompt = "\n".join(
        [
            f"Today: {timezone.localdate().isoformat()}",
            f"Their currency: {user.profile.home_currency or 'not given'}",
            f"Already on their list (don't repeat): {have or 'nothing yet'}",
            f"Earlier in this conversation:\n{earlier}" if earlier else "",
            f"They wrote: {idea.text}",
        ]
    )
    try:
        data = agent.call(
            prompt,
            run,
            system=IDEAS_SYSTEM,
            tool=IDEAS_TOOL,
            search=False,
            effort=settings.AGENT_IDEAS_EFFORT,
        )
        idea.reply = _text(data.get("reply"), 800)
        idea.options = clean_options(data.get("options"))
        idea.status = IdeaRequest.Status.OK
        run.status = AgentRun.Status.OK
    except (agent.AgentError, anthropic.AnthropicError) as e:
        log.error("ideas run=%s failed: %s", run.pk, type(e).__name__, exc_info=True)
        run.error = f"{type(e).__name__}: {e}"[:1000]
        idea.status = IdeaRequest.Status.FAILED
    idea.save()
    agent.finish(run)
    return idea


def add_option(user, idea: IdeaRequest, index: int) -> Adventure:
    """Put one of the options on the bucket list, as a private adventure the
    person can then edit, and ask for research on it."""
    if idea.user_id != user.pk or not 0 <= index < len(idea.options):
        raise ResearchError(_("That option isn't there any more."))
    if index in idea.added:
        raise ResearchError(_("That one is already on your list."))
    option = idea.options[index]
    notes = "\n\n".join(b for b in [option["why"], option["budget"]] if b)
    data = {
        "title": option["title"],
        "notes": notes,
        "months": [str(m) for m in option["months"]],
        "days": option["days"] or "",
        "openness": Adventure.Openness.PRIVATE,
    }
    if option["place"]:
        try:
            fields, _label = services.place_fields(option["place"])
            data.update(fields)
        except services.ServiceError:
            pass  # no such place found: the idea still goes on the list, off the map
    form = AdventureForm(data)
    if not form.is_valid():
        raise ResearchError(_("Couldn't add that one. Add it by hand instead."))
    adventure = bucket.save(user, form)
    idea.added = [*idea.added, index]
    idea.save(update_fields=["added"])
    if not blocked(user):
        request(user, adventure)
    return adventure

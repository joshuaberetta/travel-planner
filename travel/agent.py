"""The research agent (milestone G): Claude, with web search, reads the
upcoming plan and records findings (entry rules, documents, advisories) and
missing place briefs, each with official sources. It is asked for countries'
vaccination rules too, by country alone: nothing of what the traveller keeps
about their own vaccinations is ever sent (travel/vaccines.py). The same goes
for visa rules, by the two countries alone (travel/visa_rules.py).

A workflow, not an open-ended agent: one request per user (resumed if the
server pauses it), and the model answers by calling `record_findings` once.
The app checks every finding before saving it (sources, stay ids, keys),
never acts on one, and logs each run's tokens and cost against a monthly
budget per user.

What is sent: today's date, the user's nationalities and passport expiry
month, their upcoming stays (place, country, dates, status), the titles on
their to-do list, and their interests for the "on the side" part of place
briefs. Never names, notes, bookings, money or anyone else's plans.
"""

import logging
import re
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import unquote, urlparse

import anthropic
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import (
    billing,
    countries,
    findings,
    jobs,
    language,
    test_ai,
    vaccine_rules,
    visa_rules,
    wall,
)
from .agent_rules import my_stays
from .models import AgentAllowance, AgentRun, Finding, PlaceBrief

log = logging.getLogger(__name__)

# USD per million tokens (input, output). Cache reads cost 0.1x input, or
# half that on the models in CHEAP_READS, and writes 1.25x. Update when prices
# change; costs are for budgets and pricing decisions, not billing.
PRICES = {
    "claude-opus-5-6": (Decimal("4"), Decimal("20")),
    "claude-opus-5-5": (Decimal("4"), Decimal("20")),
    "claude-opus-5": (Decimal("5"), Decimal("25")),
    "claude-opus-4-8": (Decimal("5"), Decimal("25")),
    "claude-sonnet-5-6": (Decimal("2"), Decimal("10")),
    "claude-sonnet-5-5": (Decimal("2"), Decimal("10")),
    "claude-sonnet-5": (Decimal("2"), Decimal("10")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
}
# Above this many prompt tokens a call on these costs more, all of it.
LONG = {"claude-haiku-5-5": (100_000, Decimal("0.50"), Decimal("2.50"))}
CHEAP_READS = {"claude-opus-5-6", "claude-opus-5-5", "claude-sonnet-5-6", "claude-sonnet-5-5"}
WEB_SEARCH_USD = Decimal("0.01")  # $10 per 1,000 searches
USAGE = (
    "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "web_searches",
)  # fmt: skip
MAX_TURNS = 4  # resumes after pause_turn
# Visa or vaccination rules looked up in one call. One: with two, the first
# used up the call's searches and the second came back as "nothing found".
RULES_AT_ONCE = 1
# The languages as the model is told them.
WRITTEN = {"en": "English", "fr": "French", "es": "Spanish", "ar": "Arabic"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"
KINDS = [k for k, _ in Finding.Kind.choices]
URGENCIES = [u for u, _ in Finding.Urgency.choices]
COUNTRY = re.compile(r"^[A-Z]{2}$")

SYSTEM = """\
You research upcoming trips for a traveller who uses a travel planner. You get \
their plan (places and dates), their nationalities and passport expiry, and \
what is already on their to-do list. Find what they need to know or do before \
each trip, and record it by calling the record_findings tool once at the end.

For each country in the plan, look into:
- Entry: visa-free, e-visa, visa on arrival or embassy visa for their \
nationalities (pick the best passport and say which), how long they may stay, \
how long applying takes and when to apply; registration after arrival.
- Documents and health: passport validity and blank pages, required \
insurance, vaccinations or health forms.
- Advisories and news: official travel advice (prefer the traveller's own \
governments'), and recent events that matter for these dates: strikes, \
unrest, disasters, border or airport closures, new entry rules.
- Practical prep only where it needs action before the trip; general \
background belongs in place briefs.

Rules:
- Use web search and prefer official sources: immigration and \
foreign-affairs ministries, embassies, official e-visa portals. Every entry, \
advisory and health finding must cite at least one official source URL you \
read; leave out anything you can't source. A visa agency, travel blog, \
airline, insurer or booking site is never a source, for passport validity \
either: cite the official page that says it, or leave the finding out.
- Write for the traveller: short and specific, what to do, by when and why. \
Plain text, no markdown. Dates like "12 Mar 2027".
- urgency: "urgent" if something must happen within about three weeks or the \
plan breaks a rule; "soon" if it needs action before the trip; "info" \
otherwise. due: the last date by which the traveller has to do something \
(apply, book, register), as yyyy-mm-dd, or "". News and advice that ask for \
nothing to be done, such as a strike, weather or unrest, are "info" with due \
"": a note, whenever it is reported, and the same on every run.
- stay_id: the stay the finding is about, or 0 for the whole country. \
country: two-letter code.
- Reuse the key of a to-do item when you report the same thing, so it \
updates instead of repeating. Report again every open item that still \
applies: open items you don't report are removed. Skip items marked done or \
dismissed unless something material changed. New keys: short, lowercase, \
e.g. "ge-entry".
- Don't pad: if a country needs nothing, record nothing for it.
- Never book, apply or pay for anything, and never suggest you have. Say the \
traveller must confirm with the official source; this is not legal or \
medical advice.
- Place briefs, only for the places asked: practical notes about the place \
for any traveller (money and cards, SIM and eSIM, plugs, tipping, getting \
around, emergency numbers, safety linked to an official advisory; for cities \
also neighbourhoods for a month's stay, airport transport, typical prices). \
on_the_side: co-working spaces, studios, gyms, classes and activities, prices \
as "about ..., as of <month year>". Nothing about the traveller in a brief.
- If your searches run out before you got to a place, record nothing about \
it: no finding that says it is still to be researched, and no date you did \
not read. Put its two-letter country code in not_reached instead; the app \
says so itself and the next run goes on there. Otherwise not_reached is [].
"""

_SOURCES = findings.SOURCES_SCHEMA
RECORD_TOOL = {
    "name": "record_findings",
    "description": (
        "Save what you found: to-do findings for the traveller and any place "
        "briefs you were asked for. Call once, after researching."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "key": {"type": "string"},
                        "kind": {"type": "string", "enum": KINDS},
                        "urgency": {"type": "string", "enum": URGENCIES},
                        "title": {"type": "string"},
                        "detail": {"type": "string"},
                        "country": {"type": "string"},
                        "stay_id": {"type": "integer"},
                        "due": {"type": "string"},
                        "sources": _SOURCES,
                    },
                    "required": [
                        "key",
                        "kind",
                        "urgency",
                        "title",
                        "detail",
                        "country",
                        "stay_id",
                        "due",
                        "sources",
                    ],
                    "additionalProperties": False,
                },
            },
            "briefs": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "country": {"type": "string"},
                        "city": {"type": "string"},
                        "summary": {"type": "string"},
                        "on_the_side": {"type": "string"},
                        "sources": _SOURCES,
                    },
                    "required": ["country", "city", "summary", "on_the_side", "sources"],
                    "additionalProperties": False,
                },
            },
            "not_reached": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["findings", "briefs", "not_reached"],
        "additionalProperties": False,
    },
}


RESTARTED = _l("Vagemo restarted before this was done. Ask again.")
TOO_LONG = _l("That took too long and was stopped. Ask again.")


class AgentError(Exception):
    pass


class NothingRecorded(AgentError):
    """The model ended in the ordinary way without recording anything.
    `searched` says whether it had searched first: then it looked, and found
    nothing to record."""

    def __init__(self, message: str, searched: bool):
        super().__init__(message)
        self.searched = searched


# --- Who, when, how much ------------------------------------------------------


def configured() -> bool:
    return settings.AGENT_ENABLED


def spent_this_month(user) -> Decimal:
    start = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = AgentRun.objects.filter(user=user, started__gte=start).aggregate(t=Sum("cost_usd"))
    return total["t"] or Decimal("0")


def _month_start():
    return timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def spent_by_everyone_this_month() -> Decimal:
    """The whole server's month. The test accounts' part comes from their own
    count, since a reset deletes their runs."""
    real = AgentRun.objects.filter(wall.real("user"), started__gte=_month_start())
    total = real.aggregate(t=Sum("cost_usd"))["t"] or Decimal("0")
    return total + test_ai.spent()


def allowance(user) -> AgentAllowance | None:
    return AgentAllowance.objects.filter(user=user).first()


def monthly_budget(user) -> Decimal:
    """What this person's research may cost in a month: what staff set for
    them in the admin, or else their plan's budget."""
    own = allowance(user)
    if own is not None and own.monthly_budget_usd is not None:
        return own.monthly_budget_usd
    if on_max(user):
        budget = settings.AGENT_MAX_MONTHLY_BUDGET_USD
    elif on_free(user):
        budget = settings.AGENT_FREE_MONTHLY_BUDGET_USD  # the assistant's alone: no research
    else:
        budget = settings.AGENT_MONTHLY_BUDGET_USD
    return Decimal(str(budget))


def extra(user) -> Decimal:
    """Bought or granted on top of the month's budget; doesn't expire."""
    own = allowance(user)
    return own.extra_usd if own is not None else Decimal("0")


def budget_left(user) -> Decimal:
    left = max(monthly_budget(user) - spent_this_month(user), Decimal("0")) + extra(user)
    return min(left, test_ai.left()) if wall.is_test(user) else left


def add_extra(user, usd: Decimal) -> None:
    own, _created = AgentAllowance.objects.get_or_create(user=user)
    AgentAllowance.objects.filter(pk=own.pk).update(extra_usd=F("extra_usd") + usd)


def usage(user) -> dict:
    """For the pages: how much of the month's research is used, as a share,
    never as money (the budget is the model's cost, not what people pay)."""
    budget, spent = monthly_budget(user), spent_this_month(user)
    percent = 100 if budget <= 0 else min(100, round(100 * spent / budget))
    return {
        "percent": int(percent),
        "extra": extra(user) > 0,
        "left": budget_left(user) > 0,
        "can_buy": billing.enabled() and bool(settings.PADDLE_PRICE_CREDITS),
    }


def start(user, purpose: str) -> AgentRun:
    """Open a run, for a person or (None) for the app's own searches."""
    return AgentRun.objects.create(
        user=user, model=settings.AGENT_MODEL, purpose=purpose, process=jobs.me()
    )


def progress(run: AgentRun) -> None:
    """Write down what a run has cost so far, after each call to the model,
    so a restart doesn't lose it."""
    run.cost_usd = cost(run)
    AgentRun.objects.filter(pk=run.pk).update(
        **{name: getattr(run, name) for name in ("model", "cost_usd", *USAGE)}
    )


def lost(rows, since: str, stale: timedelta):
    """Of the requests still being worked on, those that never will be done:
    (row, True) when the process answering it is gone, its run then closed
    with what it had cost; (row, False) when it took longer than `stale`."""
    for row in rows.select_related("run__user__profile"):
        if row.run and jobs.gone(row.run.process):
            _close_lost(row.run)
            yield row, True
        elif getattr(row, since) < timezone.now() - stale:
            yield row, False


def _close_lost(run: AgentRun) -> None:
    if run.finished is None:
        run.status, run.error = AgentRun.Status.FAILED, "The server restarted."
        finish(run)


def settle_runs() -> None:
    """Close every run whose process is gone. The hourly job calls this, for
    the research no page is waiting for."""
    for run in AgentRun.objects.filter(finished=None).exclude(process="").select_related("user"):
        if jobs.gone(run.process):
            _close_lost(run)


def finish(run: AgentRun) -> AgentRun:
    """Close a run: its cost, and whatever went over the month's budget
    taken off the extra the person bought."""
    run.finished = timezone.now()
    # What was written down before a restart may know of dearer calls.
    run.cost_usd = max(cost(run), run.cost_usd)
    if run.user is None:  # the app's own search: nobody's budget
        run.save()
        return run
    if wall.is_test(run.user):
        test_ai.add(run)
        if not type(run.user).objects.filter(pk=run.user_id).exists():
            return run  # reset while it ran: the cost counts, the run went with the account
    run.save()
    over = spent_this_month(run.user) - monthly_budget(run.user)
    take = min(run.cost_usd, max(over, Decimal("0")))
    if take > 0:
        own = allowance(run.user)
        if own is not None and own.extra_usd > 0:
            own.extra_usd = max(own.extra_usd - take, Decimal("0"))
            own.save(update_fields=["extra_usd", "updated"])
    return run


def upcoming(user, today: date | None = None) -> list:
    """Stays from today up to the horizon, in a country, any status."""
    today = today or timezone.localdate()
    horizon = today + timedelta(days=settings.AGENT_HORIZON_DAYS)
    return [s for s in my_stays(user, today) if s.place.country and s.start_date <= horizon]


def blocked(user) -> str:
    """Why the agent can't research for this user now, or "" if it can."""
    if not configured():
        return _("The research agent isn't set up on this server.")
    if not billing.has_feature(user, "agent"):
        return _("The research agent is part of Plus.")
    if not user.profile.agent_research:
        return _("Research is off in your travel details.")
    return over_limit(user)


def paused_for_everyone() -> str:
    """Why nothing may be researched on this server now, or "". Asked before
    every run, the app's own searches included."""
    cap = Decimal(str(settings.AGENT_GLOBAL_MONTHLY_BUDGET_USD))
    if cap > 0 and spent_by_everyone_this_month() >= cap:
        return _("Research is paused for everyone until the 1st.")
    return ""


def paused(user) -> str:
    """Why nothing may run for this person whatever is left of their month,
    or ""."""
    if wall.is_test(user) and (reason := test_ai.refusal()):
        return reason
    own = allowance(user)
    if own is not None and own.paused:
        return _("Research is paused on your account.")
    return paused_for_everyone()


def _taken(runs) -> Decimal:
    """What the research going on now may still cost."""
    most = Decimal(str(settings.AGENT_RUN_MAX_USD))
    going = runs.filter(finished=None, started__gte=timezone.now() - timedelta(minutes=15))
    going = going.exclude(
        purpose__in=[AgentRun.Purpose.CHAT, AgentRun.Purpose.GROUP, AgentRun.Purpose.FILE]
    )
    left = [max(most - r.cost_usd, Decimal("0")) for r in going if not jobs.gone(r.process)]
    return sum(left, Decimal("0"))


def busy(user) -> str:
    """Why more research must wait for what is going on now, or "": each run is
    counted at the most it may cost, so several at once can't pass the limit."""
    taken = _taken(AgentRun.objects.filter(user=user))
    if taken and budget_left(user) <= taken:
        return _("Other research is still going on. Try again when it is done.")
    cap = Decimal(str(settings.AGENT_GLOBAL_MONTHLY_BUDGET_USD))
    if cap > 0:
        everyone = _taken(AgentRun.objects.all())
        if everyone and spent_by_everyone_this_month() + everyone >= cap:
            return _("Other research is still going on. Try again when it is done.")
    return ""


def book(user, purpose: str) -> AgentRun:
    """Open a run for a person if the limits have room for it. One at a time
    for each person, so two started together don't both take the last of it."""
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        if reason := over_limit(user) or busy(user):
            raise AgentError(reason)
        return start(user, purpose)


def over_limit(user) -> str:
    """The limits on spending, for every kind of research: the person's own
    (paused, or the month's budget and any extra used up) and the server's."""
    if reason := paused(user):
        return reason
    if budget_left(user) <= 0:
        return _("This month's research is used up; it starts again on the 1st.")
    return ""


def on_max(user) -> bool:
    """Max buys daily checks and a larger budget. Only while plans are sold:
    with billing off nobody's costs change."""
    return billing.enabled() and billing.plan(user) == billing.MAX


def on_free(user) -> bool:
    return billing.enabled() and billing.plan(user) == billing.FREE


def due(user, now=None) -> bool:
    """A run is due when asked for, when none ran for AGENT_RUN_DAYS, or
    when a stay changed since the last one."""
    now = now or timezone.now()
    if not upcoming(user):
        return False
    if user.profile.agent_requested:
        return True
    runs = AgentRun.objects.filter(user=user).exclude(
        purpose__in=[AgentRun.Purpose.PASTE, AgentRun.Purpose.FILE]
    )
    last = runs.filter(status=AgentRun.Status.OK).first()
    if last is None:
        # After a failure, wait a day before trying again.
        failed = runs.first()
        return failed is None or now - failed.started >= timedelta(days=1)
    if now - last.started >= timedelta(days=1 if on_max(user) else settings.AGENT_RUN_DAYS):
        return True
    return my_stays(user, timezone.localdate()).filter(updated__gt=last.started).exists()


# --- Building the request -----------------------------------------------------


def briefs_wanted(stays, user=None) -> list[tuple[str, str]]:
    """Places in the plan with no fresh brief: countries first (useful to
    more people), then cities of stays of a week or more."""
    fresh_after = timezone.now() - timedelta(days=settings.AGENT_BRIEF_DAYS)
    fresh = {
        (b.country, b.city_key)
        for b in wall.content(PlaceBrief, user).filter(checked_at__gte=fresh_after)
    }
    wanted, seen = [], set()
    candidates = [(s.place.country, "") for s in stays] + [
        (s.place.country, s.place.city or s.place.name) for s in stays if s.nights >= 7
    ]
    for country, city in candidates:
        key = (country, city.strip().casefold())
        if key in fresh or key in seen:
            continue
        seen.add(key)
        wanted.append((country, city))
    return wanted[: settings.AGENT_BRIEFS_PER_RUN]


def _stay_line(s) -> str:
    rough = []
    if s.status != "confirmed":
        rough.append(s.get_status_display().lower())
    if s.dates_are_approximate:
        rough.append("dates approximate")
    city = s.place.city or s.place.name
    extra = f" ({', '.join(rough)})" if rough else ""
    return (
        f"- stay {s.pk}: {city}, {s.place.country}, "
        f"{s.start_date:%-d %b %Y} to {s.end_date:%-d %b %Y}{extra}"
    )


def build_prompt(user, stays, wanted, today: date, vaccines=None, visas=None) -> str:
    p = user.profile
    nat = ", ".join(p.nationality_codes) or "not given (ask them to add it; say so once)"
    dated = [(c, d) for c, d in p.passports() if d]
    if len({d for _c, d in dated}) > 1:  # each passport has its own date
        expiry = ", ".join(f"{c} {d:%b %Y}" for c, d in dated)
    else:
        expiry = (
            p.passport_expiry.strftime("%b %Y")
            if p.passport_expiry
            else (dated[0][1].strftime("%b %Y") if dated else "not given")
        )
    current = Finding.objects.filter(user=user).exclude(
        source__in=[Finding.Source.RULES, Finding.Source.USER]
    )
    lines = [
        f"Today: {today:%-d %b %Y}.",
        f"Nationalities: {nat}. Passport expires: {expiry}.",
        "",
        "Upcoming stays:",
        *[_stay_line(s) for s in stays],
        "",
        "To-do list now (key, state: title):",
        *([f'- "{f.key}", {f.state}: {f.title}' for f in current] or ["- (empty)"]),
        "",
    ]
    if wanted:
        lines.append("Place briefs to write:")
        lines += [
            f"- {city}, {country}" if city else f"- {country} (country)" for country, city in wanted
        ]
        if p.interests:
            lines.append(f"For on_the_side, cover among others: {p.interests[:200]}.")
    else:
        lines.append("Place briefs to write: none (briefs: []).")
    if vaccines is not None:
        lines += ["", vaccine_rules.NOT_FINDINGS]
    if visas is not None:
        lines += ["", visa_rules.NOT_FINDINGS]
    # What is for this person alone is in their language. A brief is read by
    # every traveller going there, so those are in one.
    name = WRITTEN.get(language.of(user), "English")
    lines += [
        "",
        f"Write the title and detail of every finding in {name}. Write place briefs in English.",
        "Research, then call record_findings once with everything.",
    ]
    return "\n".join(lines)


# --- Calling Claude -----------------------------------------------------------


def _client():
    return anthropic.Anthropic()  # ANTHROPIC_API_KEY from the environment


def cost(run: AgentRun) -> Decimal:
    """What a run has cost so far."""
    return _cost(run.model, run) + getattr(run, "long_usd", Decimal("0")).quantize(
        Decimal("0.0001")
    )


def _cost(model: str, run: AgentRun, prices=None) -> Decimal:
    price_in, price_out = prices or PRICES.get(model, PRICES["claude-opus-5-6"])
    read = Decimal("0.05") if model in CHEAP_READS else Decimal("0.1")
    tokens_in = (
        Decimal(run.input_tokens)
        + Decimal(run.cache_read_tokens) * read
        + Decimal(run.cache_write_tokens) * Decimal("1.25")
    )
    cost = (tokens_in * price_in + Decimal(run.output_tokens) * price_out) / Decimal(1_000_000)
    return (cost + run.web_searches * WEB_SEARCH_USD).quantize(Decimal("0.0001"))


def _add_usage(run: AgentRun, usage) -> None:
    one = AgentRun(
        input_tokens=usage.input_tokens or 0,
        output_tokens=usage.output_tokens or 0,
        cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
    )
    for name in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"):
        setattr(run, name, getattr(run, name) + getattr(one, name))
    if run.model in LONG:
        # Priced by the size of each call, which the run's totals don't show:
        # keep what the long ones cost on top.
        most, *dearer = LONG[run.model]
        if one.input_tokens + one.cache_read_tokens + one.cache_write_tokens > most:
            more = _cost(run.model, one, dearer) - _cost(run.model, one)
            run.long_usd = getattr(run, "long_usd", Decimal("0")) + more
    tools = getattr(usage, "server_tool_use", None)
    if tools is not None:
        run.web_searches += getattr(tools, "web_search_requests", 0) or 0


def _address(url) -> str:
    """An address without what differs between two ways to write it: the
    scheme, "www.", capitals, a slash or an index page at the end, how a letter
    is escaped, and whatever follows a ? or a #. A page that no search returned
    still doesn't match."""
    parsed = urlparse(str(url or "").strip())
    host = parsed.netloc.lower().removeprefix("www.")
    path = re.sub(r"/(index|default)\.[a-z]{3,5}$", "", unquote(parsed.path).lower().rstrip("/"))
    return f"{host}{path.rstrip('/')}"


def _found(blocks) -> set[str]:
    """The addresses the web searches in an answer returned."""
    out = set()
    for block in blocks:
        rows = getattr(block, "content", None)
        if block.type == "web_search_tool_result" and isinstance(rows, list):
            out |= {_address(row.url) for row in rows}
    return out


def _only_found(data, found: set[str]):
    """The answer without the sources no search of this run returned: a model
    can write an address that looks right and doesn't exist."""
    if isinstance(data, list):
        return [_only_found(item, found) for item in data]
    if not isinstance(data, dict):
        return data
    out = {key: _only_found(value, found) for key, value in data.items()}
    if isinstance(data.get("sources"), list):
        out["sources"] = [
            s for s in data["sources"] if isinstance(s, dict) and _address(s.get("url")) in found
        ]
        if data["sources"] and not out["sources"]:
            out[findings.UNFOUND] = len(data["sources"])  # so that it can be said why
    return out


def call(
    prompt: str,
    run,
    system: str | None = None,
    tool: dict | None = None,
    search: bool = True,
    effort: str | None = None,
    searches: int | None = None,
) -> dict:
    """Ask Claude; returns the input of the recording tool (record_findings
    unless another is given). Fills in the run's usage as it goes, so a
    failure still logs what it cost. Without `search` the model answers from
    what it knows, which is quicker and cheaper."""
    system = system or SYSTEM
    tool = tool or RECORD_TOOL
    web_search = {
        "type": "web_search_20260318",
        "name": "web_search",
        "max_uses": searches or settings.AGENT_MAX_SEARCHES,
    }
    client = _client()
    messages = [{"role": "user", "content": prompt}]
    response, found, before = None, set(), run.web_searches
    for _turn in range(MAX_TURNS):
        response = client.beta.messages.create(
            model=settings.AGENT_MODEL,
            max_tokens=16000,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            tools=[web_search, tool] if search else [tool],
            output_config={"effort": effort or settings.AGENT_EFFORT},
            # On a safety decline, the API retries on a fallback model.
            betas=[FALLBACK_BETA],
            fallbacks="default",
            messages=messages,
        )
        run.model = response.model or settings.AGENT_MODEL
        _add_usage(run, response.usage)
        progress(run)
        found |= _found(response.content)
        if response.stop_reason != "pause_turn":
            break
        if run.cost_usd >= Decimal(str(settings.AGENT_RUN_MAX_USD)):
            raise AgentError("Stopped: it reached the most one run may cost.")
        # Server-side search loop paused: send it back unchanged to resume.
        messages.append({"role": "assistant", "content": response.content})
    if response.stop_reason == "refusal":
        raise AgentError("The model declined this request.")
    if response.stop_reason == "schema_enforcement_failed":
        # The answer never fitted the tool's schema: what is there is cut off.
        raise AgentError("The answer came back malformed.")
    for block in response.content:
        if block.type == "tool_use" and block.name == tool["name"]:
            if not isinstance(block.input, dict):
                break
            if not found and run.web_searches:
                # It searched, but no addresses came back to check against.
                log.warning("research run=%s: no search results to check sources by", run.pk)
                return block.input
            return _only_found(block.input, found) if search else block.input
    message = f"No findings recorded (stopped: {response.stop_reason})."
    if response.stop_reason == "end_turn":
        raise NothingRecorded(message, searched=run.web_searches > before)
    raise AgentError(message)


# --- Saving what came back ----------------------------------------------------


def _key(raw: str) -> str:
    key = re.sub(r"[^a-z0-9:_-]+", "-", str(raw).lower()).strip("-")[:100] or "item"
    return key if key.startswith("agent:") else f"agent:{key}"


def _due(raw) -> date | None:
    try:
        return date.fromisoformat(str(raw)[:10]) if raw else None
    except ValueError:
        return None


def save_findings(user, items, stays) -> set[str]:
    by_id = {s.pk: s for s in stays}
    keys = set()
    for item in items:
        kind = item.get("kind") if item.get("kind") in KINDS else Finding.Kind.OTHER
        sources = findings.clean_sources(item.get("sources"))
        if kind in findings.NEEDS_SOURCE and not sources:
            continue
        title = str(item.get("title", "")).strip()
        if not title:
            continue
        country = str(item.get("country", "")).strip().upper()
        stay = by_id.get(item.get("stay_id"))
        key = _key(item.get("key") or title)
        findings.save(
            user,
            key,
            source=Finding.Source.AGENT,
            kind=kind,
            urgency=item.get("urgency")
            if item.get("urgency") in URGENCIES
            else Finding.Urgency.INFO,
            title=title,
            detail=str(item.get("detail", "")),
            country=country if COUNTRY.match(country) else (stay.place.country if stay else ""),
            stay=stay,
            # Advice asks for nothing to be done by a day: it stays a note.
            due=None if kind == Finding.Kind.ADVISORY else _due(item.get("due")),
            sources=sources,
        )
        keys.add(key)
    return keys


def save_brief(
    country, city, summary, on_the_side, sources, by, for_test=False
) -> PlaceBrief | None:
    """Store a shared brief if it passes the checks: a real country code, some
    text, at least one http(s) source. `for_test` keeps it among the made-up
    accounts."""
    country = str(country).strip().upper()
    sources = findings.clean_sources(sources)
    summary = str(summary).strip()
    if not COUNTRY.match(country) or len(summary) < 40 or not sources:
        return None
    city = str(city or "").strip()[:120]
    brief = PlaceBrief.all_rows.filter(
        country=country, city_key=city.casefold(), for_test=for_test
    ).first() or PlaceBrief(country=country, for_test=for_test)
    brief.city = city
    brief.summary = summary[:8000]
    brief.on_the_side = str(on_the_side or "").strip()[:6000]
    brief.sources = sources
    brief.checked_at = timezone.now()
    brief.researched_by = by
    brief.save()
    return brief


RULES_SYSTEM = """\
You look up entry rules for a travel planner: what a country asks of visitors. \
What you record is kept for every traveller going there, so it is about the \
country and the passport, never about a person. Search the web for each one \
you are asked for, read official sources only, and record what they say by \
calling record_rules once at the end. Every entry must cite at least one \
official page that your searches returned, with its address exactly as the \
search gave it. Never guess: leave out what you could not find, and put 0 for \
a number the source doesn't give. In nothing_found, name each one you were \
asked for, written as it was asked, that you searched for and found no \
official source on. If the searches run out before you have every detail, \
record what the official pages you did read say: put 0 or "" for what you \
didn't get to, and say in note what is still missing. Only one of which you \
read no official page at all, because the searches ran out, goes in neither \
list: it is looked up again. This is not legal or medical advice.
"""


def _rules_tool(name: str, entry: dict) -> dict:
    return {
        "name": "record_rules",
        "description": "Save the rules you found. Call once, after searching.",
        "strict": True,
        "input_schema": findings.whole_schema(
            {
                name: {"type": "array", "items": entry},
                "nothing_found": {"type": "array", "items": {"type": "string"}},
            }
        ),
    }


def _say(what) -> str:
    return "/".join(what) if isinstance(what, tuple) else str(what)


class Purse:
    """What one run may spend, and what of it is kept for its last call."""

    def __init__(self, run, most: Decimal):
        self.run, self.most = run, most
        reserve = Decimal(str(settings.AGENT_MAIN_RESERVE_USD))
        # With little to spend, half each rather than nothing for the rules.
        self.for_rules = max(most - reserve, most / 2)
        self.dearest = Decimal(str(settings.AGENT_RULE_CALL_USD))

    def room_for_rules(self) -> bool:
        """Is there room for one more look-up, reckoned at the dearest so far?"""
        return self.run.cost_usd + self.dearest <= self.for_rules

    def spent_on_one(self, before: Decimal) -> None:
        self.dearest = max(self.dearest, self.run.cost_usd - before)

    def room_for_the_rest(self) -> bool:
        return self.run.cost_usd < self.most


def _ask_for_rules(run, rules, some: list, tool: dict, name: str, purse: Purse) -> dict:
    """One look-up. One that breaks off is tried once more in the same run,
    where there is money for it: most such ends don't come twice."""
    for last in (False, True):
        before = run.cost_usd
        try:
            return call(
                "\n".join(rules.ask(some)),
                run,
                system=RULES_SYSTEM,
                tool=tool,
                effort=settings.AGENT_RULE_EFFORT,
                searches=settings.AGENT_RULE_SEARCHES,
            )
        except (AgentError, anthropic.AnthropicError) as e:
            looked = isinstance(e, NothingRecorded) and e.searched
            purse.spent_on_one(before)
            if last or looked or not purse.room_for_rules():
                raise
            log.warning(
                "research run=%s %s asked=%s failed: %s, trying once more",
                run.pk,
                name,
                ",".join(map(_say, some)),
                type(e).__name__,
            )
    raise AssertionError  # never reached


def _look_up(run, name: str, wanted: list, rules, for_test: bool, purse: Purse) -> list:
    """Look up visa or vaccination rules, each in a call of its own, so that
    the searches of one don't run out on another. Returns those left for the
    next run: when this one's money for rules is spent, or when a look-up came
    back without the rule and without saying that it found nothing. What was
    asked, what came back and why something was dropped goes to the log:
    countries and passports only, never a person."""
    of = rules.of if name == "visas" else lambda item: str(item.get("country", "")).strip().upper()
    tool, left = _rules_tool(name, rules.entry_schema()), []
    for at in range(0, len(wanted), RULES_AT_ONCE):
        some = wanted[at : at + RULES_AT_ONCE]
        said = ",".join(map(_say, some))
        if not purse.room_for_rules():
            log.warning("research run=%s %s asked=%s left for the next run", run.pk, name, said)
            left += some
            continue
        before, searched, ended = run.cost_usd, run.web_searches, False
        try:
            result = _ask_for_rules(run, rules, some, tool, name, purse)
        except (AgentError, anthropic.AnthropicError) as e:
            purse.spent_on_one(before)
            if isinstance(e, NothingRecorded) and e.searched:
                # It searched and ended in the ordinary way with nothing to
                # record: looked, and found nothing.
                result, ended = {}, True
            else:
                # Not marked as tried: nothing was looked at, so it is asked
                # again, and the page says that it broke off.
                rules.mark_failed(some, for_test=for_test)
                log.error(
                    "research run=%s %s asked=%s failed: %s", run.pk, name, said, type(e).__name__
                )
                continue
        purse.spent_on_one(before)
        kept, notes = [], {}
        for item in result.get(name) or []:
            if not isinstance(item, dict) or of(item) not in some or of(item) in kept:
                continue
            row, why = rules.keep(item, for_test=for_test)
            if row:
                kept.append(of(item))
            if why:
                notes[of(item)] = why
        missing = [one for one in some if one not in kept]
        # "No official source found" only where it looked and says so, or
        # where what it brought back didn't stand. The rest wasn't looked at
        # to the end: nothing is said of it, and the next run asks again.
        none = {str(x).strip().upper() for x in result.get("nothing_found") or []}
        found_none = [one for one in missing if ended or one in notes or _say(one).upper() in none]
        unfinished = [one for one in missing if one not in found_none]
        rules.mark_tried(found_none, for_test=for_test)
        rules.mark_failed(unfinished, for_test=for_test)
        left += unfinished
        log.info(
            "research run=%s %s asked=%s searches=%s kept=%s nothing_found=%s not_finished=%s "
            "notes=%s",
            run.pk,
            name,
            said,
            run.web_searches - searched,
            ",".join(map(_say, kept)) or "-",
            ",".join(_say(one) for one in found_none if one not in notes) or "-",
            ",".join(map(_say, unfinished)) or "-",
            ",".join(f"{_say(one)}:{why}" for one, why in notes.items()) or "-",
        )
    return left


def _places(stays, codes) -> list[str]:
    """Those of the codes that are in the plan, in its order, each once."""
    codes = {str(c).strip().upper() for c in codes if isinstance(c, str)}
    return list(dict.fromkeys(s.place.country for s in stays if s.place.country in codes))


def research(user) -> AgentRun:
    """One research run for the user. Always returns the logged run."""
    today = timezone.localdate()
    stays = upcoming(user, today)
    wanted = briefs_wanted(stays, user)
    vaccines, visas = vaccine_rules.wanted(stays, user), visa_rules.wanted(user)
    # Never more than is left of the person's month, whatever a run may cost.
    most = min(Decimal(str(settings.AGENT_RUN_MAX_USD)), budget_left(user))
    run = start(user, AgentRun.Purpose.PLAN)
    type(user.profile).objects.filter(pk=user.profile.pk).update(agent_requested=False)
    purse, test = Purse(run, most), wall.is_test(user)
    try:
        # The rules first, each in a call of its own: the pages that say
        # whether someone may go stand on them.
        left = _look_up(run, "visas", visas or [], visa_rules, test, purse)
        waiting = set(visa_checks_countries(stays, left))
        waiting |= set(_look_up(run, "vaccines", vaccines or [], vaccine_rules, test, purse))
        if not purse.room_for_the_rest():
            # The to-do list stays as it was: nothing was looked at for it.
            log.warning("research run=%s: no room left for the to-do list", run.pk)
            run.not_reached = _places(stays, [s.place.country for s in stays])
            run.status = AgentRun.Status.OK
            return finish(run)
        result = call(build_prompt(user, stays, wanted, today, vaccines, visas), run)
        unreached = _places(stays, result.get("not_reached") or [])
        # What it didn't get to is said in one line, not as a to-do with a date.
        found = [
            f
            for f in result.get("findings") or []
            if not (
                isinstance(f, dict)
                and str(f.get("country", "")).upper() in unreached
                and not f.get("sources")
            )
        ]
        keys = save_findings(user, found, stays)
        findings.retire(user, Finding.Source.AGENT, keys)
        asked = {(c, city.casefold()) for c, city in wanted}
        for b in result.get("briefs") or []:
            place = (str(b.get("country", "")).upper(), str(b.get("city", "")).strip().casefold())
            if place in asked and save_brief(
                b.get("country"),
                b.get("city"),
                b.get("summary"),
                b.get("on_the_side"),
                b.get("sources"),
                PlaceBrief.By.AGENT,
                for_test=test,
            ):
                run.briefs += 1
        # A country whose rules were looked up lacks only its notes: said as that.
        rules_on = vaccines is not None or visas is not None
        run.no_notes = [c for c in unreached if rules_on and c not in waiting]
        run.not_reached = _places(stays, [*(set(unreached) - set(run.no_notes)), *waiting])
        run.findings = len(keys)
        run.status = AgentRun.Status.OK
    except (AgentError, anthropic.AnthropicError) as e:
        # An error, so it is reported (Sentry) as well as recorded on the run.
        log.error(
            "research run=%s user=%s failed: %s", run.pk, user.pk, type(e).__name__, exc_info=True
        )
        run.error = f"{type(e).__name__}: {e}"[:1000]
    return finish(run)


def visa_checks_countries(stays, pairs) -> list[str]:
    """The countries in the plan that these (destination, passport) pairs are about."""
    from . import visa

    zones = {to for to, _passport in pairs}
    return [s.place.country for s in stays if visa.zone(s.place.country) in zones]


def _last_run(user):
    return (
        AgentRun.objects.filter(user=user, purpose=AgentRun.Purpose.PLAN)
        .exclude(finished=None)
        .first()
    )


def not_reached(user) -> list[str]:
    """The countries that the last run on this person's trips didn't get to:
    their visa or vaccine rules, or all of it, are still to look up."""
    last = _last_run(user)
    return [countries.name(c) for c in (last.not_reached if last else []) if c in countries.ALL]


def no_notes(user) -> list[str]:
    """The countries whose rules are looked up, and whose place notes and
    other findings the last run didn't get to."""
    last = _last_run(user)
    return [countries.name(c) for c in (last.no_notes if last else []) if c in countries.ALL]


def running(user) -> bool:
    """Is a run on this person's trips going on now? One that was lost to a
    restart doesn't count."""
    going = AgentRun.objects.filter(
        user=user,
        purpose=AgentRun.Purpose.PLAN,
        finished=None,
        started__gte=timezone.now() - timedelta(minutes=15),
    )
    return any(not jobs.gone(run.process) for run in going)


def launch(pk: int) -> None:
    """Research one person's trips now, in the background. The hourly job
    does it instead when this gets lost."""

    def work():
        user = get_user_model().objects.select_related("profile", "person").get(pk=pk)
        with wall.background(user):
            research(user)

    jobs.launch(f"research-{pk}", work)


def briefs_for(place, user=None) -> list[PlaceBrief]:
    """The city's brief and the country's, whichever exist, city first."""
    if not place.country:
        return []
    city = (place.city or place.name).strip().casefold()
    # Ordered, so that a test account's own comes last and wins.
    rows = wall.content(PlaceBrief, user).filter(country=place.country).order_by("for_test")
    briefs = {b.city_key: b for b in rows}
    return [b for b in (briefs.get(city), briefs.get("")) if b is not None]

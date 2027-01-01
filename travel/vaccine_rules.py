"""What each country asks for and recommends, looked up by the research agent.

Asked for by country alone, and kept for everyone going there. A rule is:
- vaccine, name: one of vaccines.VACCINES, or "other" with its name
- level: "required" to enter, or only "recommended"
- applies: "everyone", "some" (then `who` says which travellers) or "arriving_from"
- from_countries: for the last, the countries it is about ([]: the source names none)
- recent_days: how far back a stay in one of those counts (0: not said)
- transit_hours: how long a change of planes there counts from (0: not said)
- days_before: days it must be given before arrival to count
- course_days: days the whole course takes, when it needs several doses
- sources: the official pages it was read on
Whether it applies to someone, and whether they have it, is worked out here in
the app (travel/vaccine_checks.py), never by the model."""

import re
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _

from . import countries, findings, vaccines, wall

REQUIRED, RECOMMENDED = "required", "recommended"
EVERYONE, SOME, ARRIVING = "everyone", "some", "arriving_from"
# Not one vaccine, and not one for the record: "be up to date with the routine ones".
ROUTINE = "routine"
KEYS = [*(k for k in vaccines.VACCINES if k not in vaccines.COVERS), ROUTINE]
_ROUTINE = re.compile(r"\broutine\b", re.I)


def is_routine(rule: dict) -> bool:
    """The known entry, or one kept as free text before there was one."""
    other = rule["vaccine"] == vaccines.OTHER and _ROUTINE.search(rule["name"])
    return rule["vaccine"] == ROUTINE or bool(other)


def label(rule: dict) -> str:
    if is_routine(rule):
        return _("Routine vaccines, up to date")
    return vaccines.label(rule["vaccine"], rule["name"])


def may_be_incomplete(rules: list[dict]) -> bool:
    """A country that requires a vaccine, with nothing recommended beside the
    routine ones: the source's list was probably not read to its end."""
    more = [r for r in rules if r["level"] == RECOMMENDED and not is_routine(r)]
    return any(r["level"] == REQUIRED for r in rules) and not more


def wanted(stays, user) -> list[str] | None:
    """The countries in the plan whose rules nobody has looked up lately. None
    while vaccinations are off: then nothing about them is asked."""
    if not vaccines.is_on():
        return None
    from .models_vaccines import VaccineRules

    since = timezone.now() - timedelta(days=settings.AGENT_VACCINES_DAYS)
    # Rules stand for a while, a try that found nothing for a few days.
    lately = findings.tried_lately()
    fresh = {
        r.country
        for r in wall.content(VaccineRules, user)
        if (_found(r) and r.checked_at >= since)
        or (r.tried_at and r.tried_at >= lately and not _broke_off(r))
    }
    found = dict.fromkeys(s.place.country for s in stays if s.place.country not in fresh)
    return list(found)[: settings.AGENT_VACCINES_PER_RUN]


def _found(row) -> bool:
    """Whether a source on health was read: it may well ask for nothing. One
    that stands on a trade site is looked up again."""
    every = [*row.sources, *(s for r in row.rules for s in r.get("sources", []))]
    return bool(every) and every == _on_health(every)


# Governments' sites for exporters: official, and not about health.
TRADE = ("trade.gov", "export.gov", "great.gov.uk", "tradecommissioner.gc.ca")


def _on_health(sources: list[dict]) -> list[dict]:
    def host(source):
        return (urlsplit(source.get("url", "")).hostname or "").lower()

    return [s for s in sources if not any(host(s) == t or host(s).endswith("." + t) for t in TRADE)]


# In the run that writes the to-do list: these are not its to write.
NOT_FINDINGS = (
    "Vaccinations: don't record any as findings, and leave out to-do items about them. The "
    "app writes those itself."
)


def ask(wanted: list[str]) -> list[str]:
    """What the agent is told when it looks these up, in the lines of its prompt."""
    return [
        f"Vaccination rules to look up, one entry in `vaccines` each: {', '.join(wanted)}.",
        "For each, from official sources only: the vaccines REQUIRED by law to enter, and those "
        "only RECOMMENDED for travellers. Never put a recommendation under required. They are "
        "for any traveller, not this one.",
        "- Give the WHOLE list of the page you cite, to its end: every vaccine it recommends for "
        "most travellers (applies: everyone) and every one it says to consider for some "
        "(applies: some, with who it is for in `who`), down to the ones for a few travellers "
        "only. A country that requires a vaccine nearly always has "
        "more recommended than the routine ones: read on.",
        "- A vaccine that is required for some and recommended for others is two rules: say in "
        "`who` of the recommended one whom it is for.",
        '- "Be up to date with routine vaccines" is one rule, vaccine "routine", once. Never '
        "under other.",
        "- note: what the same page advises that is no vaccine, above all malaria tablets and "
        "for which travellers, in a sentence or two, in English; or empty.",
        "- Sources, in this order of preference: the WHO; the country's own health ministry or "
        "embassy; a government's travel health service for its own citizens. Never a trade, "
        "business, airline, insurer or travel agency site, even a government's. Cite only "
        "pages about that country itself: never one about another country or region that a "
        "search also returned.",
        "- applies: everyone; arriving_from, when it depends on where someone comes from, with "
        "every such country in from_countries as two-letter codes (leave it empty if the source "
        "names none); or some, with who in a few words, in English.",
        "- recent_days: how many days back a stay there still counts. transit_hours: how long "
        "a change of planes there counts from. days_before: how long before arrival it must be "
        "given to count. course_days: how long the whole course takes if it needs several doses. "
        "0 for what the source doesn't say.",
        "- An entry with no rules says that you read an official source and it asks for nothing. "
        "Search for each country in turn. If you found no official source for one, leave the "
        "country out of `vaccines` and name it in nothing_found by its code, such as TH.",
    ]


def entry_schema() -> dict:
    """One entry of `vaccines` in the recording tool."""
    sources = findings.SOURCES_SCHEMA
    rule = {
        "vaccine": {"type": "string", "enum": [*KEYS, vaccines.OTHER]},
        "name": {"type": "string"},
        "level": {"type": "string", "enum": [REQUIRED, RECOMMENDED]},
        "applies": {"type": "string", "enum": [EVERYONE, SOME, ARRIVING]},
        "who": {"type": "string"},
        "from_countries": {"type": "array", "items": {"type": "string"}},
        "recent_days": {"type": "integer"},
        "transit_hours": {"type": "integer"},
        "days_before": {"type": "integer"},
        "course_days": {"type": "integer"},
        "sources": sources,
    }
    return findings.whole_schema(
        {
            "country": {"type": "string"},
            "rules": {"type": "array", "items": findings.whole_schema(rule)},
            "note": {"type": "string"},
            "sources": sources,
        }
    )


def _number(raw, most: int) -> int:
    return min(max(raw, 0), most) if isinstance(raw, int) and not isinstance(raw, bool) else 0


def _clean(raw) -> dict | None:
    """One rule as it is kept, or nothing when it can't be relied on."""
    if not isinstance(raw, dict):
        return None
    vaccine, name = raw.get("vaccine"), findings.whole(raw.get("name"), 80)
    if vaccine == vaccines.OTHER and _ROUTINE.search(name):
        vaccine = ROUTINE  # one known entry, however it was worded
    sources = _on_health(findings.clean_sources(raw.get("sources"), 3))
    applies = raw.get("applies")
    if (
        vaccine not in {*KEYS, vaccines.OTHER}
        or (vaccine == vaccines.OTHER and not name)
        or raw.get("level") not in (REQUIRED, RECOMMENDED)
        or applies not in (EVERYONE, SOME, ARRIVING)
        or not sources
    ):
        return None
    codes = [str(c).strip().upper() for c in raw.get("from_countries") or []]
    return {
        "vaccine": vaccine,
        "name": name if vaccine == vaccines.OTHER else "",
        "level": raw["level"],
        "applies": applies,
        "who": findings.whole(raw.get("who"), 200),
        "from_countries": sorted({c for c in codes if c in countries.ALL})
        if applies == ARRIVING
        else [],
        "recent_days": _number(raw.get("recent_days"), 365),
        "transit_hours": _number(raw.get("transit_hours"), 72),
        "days_before": _number(raw.get("days_before"), 60),
        "course_days": _number(raw.get("course_days"), 365),
        "sources": sources,
    }


def keep(item: dict, for_test: bool = False) -> tuple[object, str]:
    """Keep what was found on one country: (the row, "") or (None, why not).
    Nothing is kept when a requirement can't be, since what is left would read
    as if there were none."""
    from .models_vaccines import VaccineRules

    country = str(item.get("country", "")).strip().upper()
    raw = item.get("rules") if isinstance(item.get("rules"), list) else []
    rules = []
    for one in raw:
        if cleaned := _clean(one):
            again = cleaned["vaccine"] == ROUTINE and any(r["vaccine"] == ROUTINE for r in rules)
            if not again:
                rules.append(cleaned)
        elif not isinstance(one, dict) or one.get("level") != RECOMMENDED:
            unfound = isinstance(one, dict) and one.get(findings.UNFOUND)
            return None, "requirement_source_not_in_search" if unfound else "requirement_unusable"
    sources = _on_health(findings.clean_sources(item.get("sources")))
    if country not in countries.ALL:
        return None, "unknown_country"
    if not (rules or sources):
        return None, "source_not_in_search" if item.get(findings.UNFOUND) else "no_source"
    now = timezone.now()
    row, _new = VaccineRules.all_rows.update_or_create(
        country=country,
        for_test=for_test,
        defaults={
            "rules": rules,
            "sources": sources,
            "note": findings.whole(item.get("note"), 400),
            "checked_at": now,
            "tried_at": now,
        },
    )
    return row, ""


def save(item: dict, for_test: bool = False):
    return keep(item, for_test)[0]


def mark_tried(codes, for_test: bool = False) -> None:
    """These were looked for and nothing came of it. What was known stays."""
    from .models_vaccines import VaccineRules

    now = timezone.now()
    for country in codes:
        row, new = VaccineRules.all_rows.get_or_create(
            country=country,
            for_test=for_test,
            defaults={"rules": [], "sources": [], "checked_at": now, "tried_at": now},
        )
        if not new:
            VaccineRules.all_rows.filter(pk=row.pk).update(tried_at=now)


def mark_failed(codes, for_test: bool = False) -> None:
    """A look-up of these broke off before it could say anything. What was
    known stays, and they are asked again."""
    from .models_vaccines import VaccineRules

    now = timezone.now()
    for country in codes:
        row, new = VaccineRules.all_rows.get_or_create(
            country=country,
            for_test=for_test,
            defaults={"rules": [], "sources": [], "checked_at": now, "failed_at": now},
        )
        if not new:
            VaccineRules.all_rows.filter(pk=row.pk).update(failed_at=now)


def _rows(codes, user) -> dict:
    from .models_vaccines import VaccineRules

    rows = wall.content(VaccineRules, user).filter(country__in=set(codes))
    return {row.country: row for row in rows.order_by("for_test")}  # a test account's own wins


def held(codes, user) -> dict:
    """{country: its rules}, for those that somebody looked up and found."""
    return {c: row for c, row in _rows(codes, user).items() if _found(row)}


def tried(codes, user) -> dict:
    """{country: the day}, for those looked for with nothing found."""
    return {
        c: timezone.localdate(row.tried_at)
        for c, row in _rows(codes, user).items()
        if not _found(row) and row.tried_at and not _broke_off(row)
    }


def _broke_off(row) -> bool:
    """Did the last look-up break off, with nothing said since?"""
    return bool(row.failed_at and (not row.tried_at or row.failed_at > row.tried_at))


def failed(codes, user) -> dict:
    """{country: the day}, for those whose last look-up broke off with nothing known."""
    return {
        c: timezone.localdate(row.failed_at)
        for c, row in _rows(codes, user).items()
        if not _found(row) and _broke_off(row)
    }

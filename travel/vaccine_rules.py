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

import copy
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from . import countries, findings, vaccines, wall

REQUIRED, RECOMMENDED = "required", "recommended"
EVERYONE, SOME, ARRIVING = "everyone", "some", "arriving_from"
KEYS = [k for k in vaccines.VACCINES if k not in vaccines.COVERS]


def wanted(stays, user) -> list[str] | None:
    """The countries in the plan whose rules nobody has looked up lately. None
    while vaccinations are off: then nothing about them is asked."""
    if not vaccines.is_on():
        return None
    from .models_vaccines import VaccineRules

    since = timezone.now() - timedelta(days=settings.AGENT_VACCINES_DAYS)
    fresh = set(
        wall.content(VaccineRules, user)
        .filter(checked_at__gte=since)
        .values_list("country", flat=True)
    )
    found = dict.fromkeys(s.place.country for s in stays if s.place.country not in fresh)
    return list(found)[: settings.AGENT_VACCINES_PER_RUN]


def ask(wanted: list[str]) -> list[str]:
    """What the agent is told, in the lines of its prompt."""
    lines = [
        "Vaccinations: don't record any as findings, and leave out to-do items about them. The "
        "app writes those itself, from `vaccines`."
    ]
    if not wanted:
        return [*lines, "Vaccination rules to look up: none (vaccines: [])."]
    return [
        *lines,
        f"Vaccination rules to look up, one entry each: {', '.join(wanted)}.",
        "For each, from official sources only (the WHO's country list, the country's own health "
        "ministry or embassy, a government's travel health pages): the vaccines REQUIRED by law "
        "to enter, and those only RECOMMENDED for travellers. Never put a recommendation under "
        "required. They are for any traveller, not this one.",
        "- applies: everyone; arriving_from, when it depends on where someone comes from, with "
        "every such country in from_countries as two-letter codes (leave it empty if the source "
        "names none); or some, with who in a few words.",
        "- recent_days: how many days back a stay there still counts. transit_hours: how long "
        "a change of planes there counts from. days_before: how long before arrival it must be "
        "given to count. course_days: how long the whole course takes if it needs several doses. "
        "0 for what the source doesn't say.",
        "- An entry with no rules says that you read an official source and it asks for nothing. "
        "If you found no official source for a country, leave the country out.",
    ]


def with_rules(tool: dict) -> dict:
    """The agent's recording tool, with a place for these."""
    tool = copy.deepcopy(tool)
    schema = tool["input_schema"]
    sources = schema["properties"]["findings"]["items"]["properties"]["sources"]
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
    entry = {
        "country": {"type": "string"},
        "rules": {"type": "array", "items": _whole(rule)},
        "sources": sources,
    }
    schema["properties"]["vaccines"] = {"type": "array", "items": _whole(entry)}
    schema["required"] = [*schema["required"], "vaccines"]
    return tool


def _whole(properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _number(raw, most: int) -> int:
    return min(max(raw, 0), most) if isinstance(raw, int) and not isinstance(raw, bool) else 0


def _clean(raw) -> dict | None:
    """One rule as it is kept, or nothing when it can't be relied on."""
    if not isinstance(raw, dict):
        return None
    vaccine, name = raw.get("vaccine"), findings.whole(raw.get("name"), 80)
    sources = findings.clean_sources(raw.get("sources"), 3)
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


def save(item: dict, for_test: bool = False):
    """Keep what was found on one country. Nothing is kept when a requirement
    can't be, since what is left would read as if there were none."""
    from .models_vaccines import VaccineRules

    country = str(item.get("country", "")).strip().upper()
    raw = item.get("rules") if isinstance(item.get("rules"), list) else []
    rules = []
    for one in raw:
        if cleaned := _clean(one):
            rules.append(cleaned)
        elif not isinstance(one, dict) or one.get("level") != RECOMMENDED:
            return None
    sources = findings.clean_sources(item.get("sources"))
    if country not in countries.ALL or not (rules or sources):
        return None
    row, _new = VaccineRules.all_rows.update_or_create(
        country=country,
        for_test=for_test,
        defaults={"rules": rules, "sources": sources, "checked_at": timezone.now()},
    )
    return row


def held(codes, user) -> dict:
    """{country: its rules}, for those that somebody looked up."""
    from .models_vaccines import VaccineRules

    rows = wall.content(VaccineRules, user).filter(country__in=set(codes))
    return {row.country: row for row in rows.order_by("for_test")}  # a test account's own wins

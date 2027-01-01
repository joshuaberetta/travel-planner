"""What a country asks of the passport of another, looked up by the research
agent from official sources.

Asked for by the two countries alone, and kept for everyone with that passport
going there: who asked, their trips and the visas they hold are never part of
it. A rule is:
- destination: a country, or "schengen" for the area with one border
- passport: the country of the passport
- kind: "free", "on_arrival", "eta", "e_visa" or "embassy", for a short visit
- days: how long that allows (0: the source doesn't say)
- passport_months, passport_days: how long the passport must still be valid,
  as the source counts it (0: not said), from "arrival", from "departure" or
  from the day of the "application" (passport_from)
- processing_days: how long an application takes (0: not said)
- earliest_days, latest_days: the first and the last sensible day to apply, in
  days before arrival (0: not said)
- note: a condition that decides it, in a few words
- sources: the official pages it was read on
What it comes to for a trip is worked out in travel/visa_checks.py, never by
the model."""

import calendar
import re
from datetime import date, timedelta

from django.conf import settings
from django.utils import timezone

from . import countries, findings, held_visas, visa, wall

FREE, ON_ARRIVAL, ETA, E_VISA, EMBASSY = "free", "on_arrival", "eta", "e_visa", "embassy"
KINDS = (FREE, ON_ARRIVAL, ETA, E_VISA, EMBASSY)  # the easiest first
ARRIVAL, DEPARTURE, APPLICATION = "arrival", "departure", "application"
# Rules kept before months were: "six months" was written down as 180 days.
MONTHS_FOR = {90: 3, 180: 6}
UP_TO = re.compile(r"\bup to (\d{1,3}) days\b", re.I)


def add_months(day: date, months: int) -> date:
    """The same day so many calendar months on, or that month's last day."""
    year, month = divmod(day.month - 1 + months, 12)
    year, month = day.year + year, month + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def passport_months(rule: dict) -> int:
    return rule.get("passport_months") or MONTHS_FOR.get(rule.get("passport_days"), 0)


def passport_until(rule: dict, day: date) -> date | None:
    """The day a passport has to reach, counted from `day`: in calendar months
    where the source counts in months, and the later of the two if it gives
    days as well. None when the source says nothing."""
    days, months = rule.get("passport_days") or 0, passport_months(rule)
    ends = [add_months(day, months)] if months else []
    if days:
        ends.append(day + timedelta(days))
    return max(ends) if ends else None


def pair(country: str, passport: str) -> tuple[str, str]:
    return visa.zone(countries.iso(country)), countries.iso(passport)


def free_to_go(country: str, passport: str) -> bool:
    """Their own country, or free movement: nothing to look up."""
    rule = visa.BY_ZONE.get(visa.zone(country))
    return countries.iso(country) == countries.iso(passport) or bool(
        rule and passport in rule.exempt
    )


def wanted(user) -> list[tuple[str, str]] | None:
    """The (destination, passport) pairs of the coming trips that nobody has
    looked up lately. None while visas are off. It follows the plan and the
    passports, never the visas held: those are not the agent's to know."""
    if not held_visas.is_on():
        return None
    from .models_visas import VisaRules
    from .visa_checks import coming

    since = timezone.now() - timedelta(days=settings.AGENT_VISAS_DAYS)
    # A rule stands for a while, a try that found nothing for a few days.
    lately = findings.tried_lately()
    fresh = {
        (r.destination, r.passport)
        for r in wall.content(VisaRules, user)
        if (r.rule and r.checked_at >= since)
        or (r.tried_at and r.tried_at >= lately and not _broke_off(r))
    }
    pairs = {}
    for visit in coming(user):
        passports = visa.nationalities(user, visit.person)
        if not any(free_to_go(visit.country, p) for p in passports):
            pairs |= dict.fromkeys(pair(visit.country, p) for p in passports)
    return [p for p in pairs if p not in fresh][: settings.AGENT_VISAS_PER_RUN]


# In the run that writes the to-do list: these are not its to write.
NOT_FINDINGS = (
    "Visas: don't record as a finding whether a visa or travel authorisation is needed, or "
    "when to apply, and leave out to-do items about that. The app writes those itself. "
    "Registration after arrival and other duties are still findings."
)


def ask(wanted) -> list[str]:
    """What the agent is told when it looks these up, in the lines of its prompt."""
    pairs = "; ".join(f"destination {to}, passport {of}" for to, of in wanted)
    return [
        f"Visa rules to look up, one entry in `visas` each: {pairs}.",
        '"schengen" is the whole Schengen area. For each, for a short tourist visit with an '
        "ordinary passport of that country and nobody in particular, from official sources only "
        "(the destination's immigration or foreign ministry, its embassy or official visa "
        "portal, the EU's own pages, the passport country's travel advice):",
        "- How to apply changes. Search first for the destination's own e-visa or immigration "
        "portal, and for news of one from its government. Prefer the newest page: a page with "
        "no date, or an embassy page older than such a portal, counts only as a second source "
        "beside a newer one. If two official pages disagree on how to apply, set unsure to true "
        "and give both ways in note.",
        "- kind: free (nothing to apply for), on_arrival, eta (electronic travel authorisation), "
        "e_visa or embassy. days: how many days that allows for one visit. An upper limit is "
        'that number: for "up to 60 days, as the officer at the border decides", days is 60 and '
        "note says who decides. days and note never contradict each other.",
        "- How long the passport must still be valid, in the unit the source uses: "
        'passport_months for "six months" (6, and passport_days 0), passport_days only when it '
        "counts in days. Never turn months into days. passport_from: counted from arrival, from "
        "departure, or from the day of the application. Search for this rule by itself if the "
        "page on visas doesn't give it. processing_days: how long an application officially "
        "takes. earliest_days and latest_days: how many days before arrival one can first apply, "
        "and should have applied at the latest. 0 for what the source doesn't say: never guess.",
        "- unsure: true when a travel authorisation or another new requirement may apply to this "
        "passport and you could not confirm from an official source whether it is in force yet, "
        "or when official pages disagree; say which in note. Also true when all you read is an "
        "embassy page or a page with no date, and no newer page of the government confirms how "
        "to apply, how long one may stay and what the passport needs: say in note that it rests "
        "on an older page. Otherwise false.",
        "- note: a condition that decides it, such as arriving by air only; or empty. In English, "
        "one or two whole sentences, under 250 characters.",
        "- How to apply comes first: find that before anything else. If the searches run out "
        "after you read an official page on it, record the rule all the same: kind and sources "
        "from that page, 0 for each number you didn't get to, unsure true, and note says what "
        "wasn't found, such as the processing time.",
        "- Search for each pair in turn. If you found no official source for one, leave it out "
        "of `visas` and name it in nothing_found as destination/passport, such as TH/AU.",
    ]


def entry_schema() -> dict:
    """One entry of `visas` in the recording tool."""
    return findings.whole_schema(
        {
            "destination": {"type": "string"},
            "passport": {"type": "string"},
            "kind": {"type": "string", "enum": list(KINDS)},
            "days": {"type": "integer"},
            "passport_months": {"type": "integer"},
            "passport_days": {"type": "integer"},
            "passport_from": {"type": "string", "enum": [ARRIVAL, DEPARTURE, APPLICATION]},
            "processing_days": {"type": "integer"},
            "earliest_days": {"type": "integer"},
            "latest_days": {"type": "integer"},
            "unsure": {"type": "boolean"},
            "note": {"type": "string"},
            "sources": findings.SOURCES_SCHEMA,
        }
    )


def of(item) -> tuple[str, str]:
    """The pair an entry is about, as it was asked for."""
    if not isinstance(item, dict):
        return "", ""
    to = str(item.get("destination", "")).strip()
    to = to.lower() if to.lower() == held_visas.SCHENGEN else to.upper()
    return to, str(item.get("passport", "")).strip().upper()


def _number(raw, most: int) -> int:
    return min(max(raw, 0), most) if isinstance(raw, int) and not isinstance(raw, bool) else 0


def keep(item: dict, for_test: bool = False) -> tuple[object, str]:
    """Keep what was found on one pair: (the row, "") or (None, why not). A rule
    whose days to apply don't fit each other is kept without them, and says so."""
    from .models_visas import VisaRules

    to, passport = of(item)
    sources = findings.clean_sources(item.get("sources") if isinstance(item, dict) else None)
    codes = held_visas.country_codes()
    if (to != held_visas.SCHENGEN and to not in codes) or passport not in codes:
        return None, "unknown_country"
    if item.get("kind") not in KINDS:
        return None, "unknown_kind"
    if not sources:
        return None, "source_not_in_search" if item.get(findings.UNFOUND) else "no_source"
    earliest = _number(item.get("earliest_days"), 730)
    latest = _number(item.get("latest_days"), 365)
    why = ""
    if earliest and latest > earliest:
        # They make no sense together, so neither is relied on. The rest is.
        earliest, latest, why = 0, 0, "days_to_apply_left_out"
    note = findings.whole(item.get("note"), 300)
    days = _number(item.get("days"), 3650)
    if not days and (limit := UP_TO.search(note)):
        days = int(limit[1])  # the note gives the limit that the number left out
    rule = {
        "kind": item["kind"],
        "days": days,
        "passport_months": _number(item.get("passport_months"), 24),
        "passport_days": _number(item.get("passport_days"), 730),
        "passport_from": item.get("passport_from")
        if item.get("passport_from") in (ARRIVAL, DEPARTURE, APPLICATION)
        else ARRIVAL,
        "processing_days": _number(item.get("processing_days"), 365),
        "earliest_days": earliest,
        "latest_days": latest,
        "unsure": item.get("unsure") is True,
        "note": note,
    }
    now = timezone.now()
    row, _new = VisaRules.all_rows.update_or_create(
        destination=to,
        passport=passport,
        for_test=for_test,
        defaults={"rule": rule, "sources": sources, "checked_at": now, "tried_at": now},
    )
    return row, why


def save(item: dict, for_test: bool = False):
    """Keep what was found on one pair, or nothing when it can't be relied on."""
    return keep(item, for_test)[0]


def mark_tried(pairs, for_test: bool = False) -> None:
    """These were looked for and nothing came of it. What was known stays."""
    from .models_visas import VisaRules

    now = timezone.now()
    for to, passport in pairs:
        row, new = VisaRules.all_rows.get_or_create(
            destination=to,
            passport=passport,
            for_test=for_test,
            defaults={"rule": {}, "sources": [], "checked_at": now, "tried_at": now},
        )
        if not new:
            VisaRules.all_rows.filter(pk=row.pk).update(tried_at=now)


def mark_failed(pairs, for_test: bool = False) -> None:
    """A look-up of these broke off before it could say anything. What was
    known stays, and they are asked again."""
    from .models_visas import VisaRules

    now = timezone.now()
    for to, passport in pairs:
        row, new = VisaRules.all_rows.get_or_create(
            destination=to,
            passport=passport,
            for_test=for_test,
            defaults={"rule": {}, "sources": [], "checked_at": now, "failed_at": now},
        )
        if not new:
            VisaRules.all_rows.filter(pk=row.pk).update(failed_at=now)


def _rows(pairs, user) -> dict:
    from .models_visas import VisaRules

    pairs = set(pairs)
    rows = wall.content(VisaRules, user).filter(destination__in={to for to, _of in pairs})
    # A test account's own wins.
    found = {(r.destination, r.passport): r for r in rows.order_by("for_test")}
    return {p: row for p, row in found.items() if p in pairs}


def held(pairs, user) -> dict:
    """{(destination, passport): the row}, for those that somebody looked up
    and found."""
    return {p: row for p, row in _rows(pairs, user).items() if row.rule}


def tried(pairs, user) -> dict:
    """{(destination, passport): the day}, for those looked for with nothing found."""
    return {
        p: timezone.localdate(row.tried_at)
        for p, row in _rows(pairs, user).items()
        if not row.rule and row.tried_at and not _broke_off(row)
    }


def _broke_off(row) -> bool:
    """Did the last look-up break off, with nothing said since?"""
    return bool(row.failed_at and (not row.tried_at or row.failed_at > row.tried_at))


def failed(pairs, user) -> dict:
    """{(destination, passport): the day}, for those whose last look-up broke
    off with nothing known."""
    return {
        p: timezone.localdate(row.failed_at)
        for p, row in _rows(pairs, user).items()
        if not row.rule and _broke_off(row)
    }

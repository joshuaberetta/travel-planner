"""Checks worked out locally from the plan, with no research and no cost:
the Schengen 90/180-day rule and passport validity. Free for everyone; they
run when the to-do list is opened and daily from cron (run_agent).

They only know the stays in the app, so the wording says so.
"""

from datetime import date, timedelta

from django.db.models import Q
from django.utils import timezone

from . import findings, present
from .dates import format_dates
from .models import Finding, Status, Stay

# Countries applying the Schengen rules in full (Bulgaria and Romania since
# January 2025). Cyprus and Ireland are EU but not Schengen.
SCHENGEN = frozenset(
    "AT BE BG CH CZ DE DK EE ES FI FR GR HR HU IS IT LI LT LU LV MT NL NO PL PT RO SE SI SK".split()
)
# Citizens of these move freely in Schengen: the 90/180 rule doesn't apply.
FREE_MOVEMENT = frozenset(
    "AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK "
    "IS LI NO CH".split()
)
SCHENGEN_SOURCE = {
    "title": "Schengen Borders Code, Article 6 (EUR-Lex)",
    "url": "https://eur-lex.europa.eu/eli/reg/2016/399/oj",
}
WINDOW, LIMIT, WARN_AT = 180, 90, 80
PASSPORT_MONTHS = 6
RULES = Finding.Source.RULES


def my_stays(user, since: date | None = None):
    """The user's own stays (and joint ones they're on) ending on or after
    `since`, every status."""
    person = user.person
    qs = Stay.objects.filter(Q(person=person) | Q(companions=person)).distinct()
    if since:
        qs = qs.filter(end_date__gte=since)
    return qs.select_related("place").order_by("start_date", "end_date")


def _days(stay) -> list[date]:
    return [stay.start_date + timedelta(n) for n in range(stay.nights + 1)]


def schengen(user, today: date, nationalities) -> list[dict]:
    if FREE_MOVEMENT & set(nationalities):
        return []
    stays = [s for s in my_stays(user, today - timedelta(WINDOW)) if s.place.country in SCHENGEN]
    if not any(s.end_date >= today for s in stays):
        return []
    present_on: dict[date, Stay] = {}
    for s in stays:
        for d in _days(s):
            present_on.setdefault(d, s)
    worst, worst_day, first_over = 0, None, None
    for d in sorted(x for x in present_on if x >= today):
        used = sum(1 for x in present_on if d - timedelta(WINDOW - 1) <= x <= d)
        if used > worst:
            worst, worst_day = used, d
        if used > LIMIT and first_over is None:
            first_over = d
    if worst < WARN_AT:
        return []
    rough = any(s.status != Status.CONFIRMED for s in stays)
    plan = "your plan (including tentative stays and ideas)" if rough else "your plan"
    if first_over:
        stay = present_on[first_over]
        return [
            {
                "key": "rules:schengen-90-180",
                "kind": Finding.Kind.STAY_LIMIT,
                "urgency": Finding.Urgency.URGENT,
                "title": f"Over the Schengen 90-day limit from {first_over:%-d %b %Y}",
                "detail": (
                    f"By {plan}, you'd be in the Schengen area {worst} days in the 180 days "
                    f"up to {worst_day:%-d %b %Y}; the limit is 90 in any 180. It first goes "
                    f"over on {first_over:%-d %b} during {stay.label} "
                    f"({present_on[first_over].place.name}). Shorten a stay or leave the area "
                    "for a while, or check whether a national long-stay visa fits. Counted from "
                    "the stays in this app only; days you didn't enter here aren't included. "
                    "Not legal advice: check with the official source."
                ),
                "country": stay.place.country,
                "stay": stay,
                "due": stay.start_date,
                "sources": [SCHENGEN_SOURCE],
            }
        ]
    stay = present_on[worst_day]
    return [
        {
            "key": "rules:schengen-90-180",
            "kind": Finding.Kind.STAY_LIMIT,
            "urgency": Finding.Urgency.SOON,
            "title": f"Close to the Schengen limit: {worst} of 90 days",
            "detail": (
                f"By {plan}, you'd use {worst} of your 90 days in the 180 days up to "
                f"{worst_day:%-d %b %Y}. Counted from the stays in this app only. "
                "Not legal advice: check with the official source."
            ),
            "country": stay.place.country,
            "stay": stay,
            "due": None,
            "sources": [SCHENGEN_SOURCE],
        }
    ]


def _add_months(d: date, months: int) -> date:
    month = d.month - 1 + months
    year, month = d.year + month // 12, month % 12 + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise ValueError(d)


def passport(user, today: date, nationalities, expiry: date | None) -> list[dict]:
    if not expiry:
        return []
    for stay in my_stays(user, today):
        country = stay.place.country
        if not country or country in nationalities:
            continue
        needed = _add_months(stay.end_date, PASSPORT_MONTHS)
        if expiry >= needed:
            continue
        where = present.place_label(stay.place)
        expired_during = expiry < stay.end_date
        return [
            {
                "key": "rules:passport-validity",
                "kind": Finding.Kind.DOCUMENT,
                "urgency": Finding.Urgency.URGENT if expired_during else Finding.Urgency.SOON,
                "title": (
                    f"Passport expires before you leave {where}"
                    if expired_during
                    else f"Passport may be too short for {where}"
                ),
                "detail": (
                    f"Your passport expires on {expiry:%-d %b %Y}. {stay.label} "
                    f"({format_dates(stay.start_date, stay.end_date)}) ends on "
                    f"{stay.end_date:%-d %b %Y}, and many countries want a passport valid "
                    f"{PASSPORT_MONTHS} months beyond your stay (to {needed:%-d %b %Y}), and "
                    "some airlines check it at boarding. Renewing can take weeks: check the "
                    "destination's rule and your passport office's current times."
                ),
                "country": country,
                "stay": stay,
                "due": max(today, stay.start_date - timedelta(days=60)),
                "sources": [],
            }
        ]
    return []


def check(user, today: date | None = None) -> list[dict]:
    today = today or timezone.localdate()
    profile = user.profile
    nationalities = profile.nationality_codes
    return schengen(user, today, nationalities) + passport(
        user, today, nationalities, profile.passport_expiry
    )


def sync(user, today: date | None = None) -> int:
    """Save what the checks find now and drop what they no longer find.
    Returns how many findings are new or changed."""
    if not hasattr(user, "person"):
        return 0
    changed, keys = 0, set()
    for item in check(user, today):
        key = item.pop("key")
        keys.add(key)
        _, is_new = findings.save(user, key, source=RULES, **item)
        changed += is_new
    findings.retire(user, RULES, keys)
    return changed

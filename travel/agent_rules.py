"""Checks worked out locally from the plan, with no research and no cost:
the Schengen 90/180-day rule and passport validity. Free for everyone; they
run when the to-do list is opened and daily from cron (run_agent).

They only know the stays in the app, so the wording says so.
"""

from datetime import date, timedelta

from django.db.models import Q
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from . import findings, present, vaccine_checks, visa
from .dates import day_month, format_dates, short_date
from .language import ENGLISH, speaking
from .models import Finding, Status, Stay

# The rule itself, with its source, is kept with the other stay limits.
SCHENGEN, FREE_MOVEMENT = visa.SCHENGEN, visa.FREE_MOVEMENT
SCHENGEN_SOURCE = visa.BY_ZONE["schengen"].source
WINDOW, LIMIT, WARN_AT = 180, 90, 80
PASSPORT_MONTHS = 6
RULES = Finding.Source.RULES
SCHENGEN_KEY = "rules:schengen-90-180"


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
    # A visit with a last legal day of its own isn't under the general rule.
    person = user.person
    entered = {
        s.pk
        for v in visa.visits(person, visa.stays_of(user, person))
        if visa.permit_for(user, v)
        for s in v.stays
    }
    stays = [s for s in stays if s.pk not in entered]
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
    plan = _("your plan (including tentative stays and ideas)") if rough else _("your plan")
    if first_over:
        # Each trip that goes over has a warning of its own, named after the
        # stay it begins in: one that is put right, or dismissed, says nothing
        # of a later one.
        out, days, trip = [], sorted(present_on), None
        for n, d in enumerate(days):
            if n and (d - days[n - 1]).days > 1:  # away the day before: another trip
                trip = None
            if d < today:
                continue
            used = sum(1 for x in present_on if d - timedelta(WINDOW - 1) <= x <= d)
            if used <= LIMIT:
                continue
            if trip is None:
                stay = present_on[d]
                trip = {"over": d, "stay": stay, "days": used, "worst": d}
                out.append(trip)
            elif used > trip["days"]:
                trip["days"], trip["worst"] = used, d
        return [
            {
                "key": f"{SCHENGEN_KEY}:{t['stay'].pk}",
                "kind": Finding.Kind.STAY_LIMIT,
                "urgency": Finding.Urgency.URGENT,
                "title": _("Over the Schengen 90-day limit from %(date)s")
                % {"date": short_date(t["over"])},
                "detail": _(
                    "By %(plan)s, you'd be in the Schengen area %(days)s days in the 180 days "
                    "up to %(worst)s; the limit is 90 in any 180. It first goes over on "
                    "%(over)s during %(stay)s (%(place)s). Shorten a stay or leave the area "
                    "for a while, or check whether a national long-stay visa fits. Counted from "
                    "the stays in this app only; days you didn't enter here aren't included. "
                    "Not legal advice: check with the official source."
                )
                % {
                    "plan": plan,
                    "days": t["days"],
                    "worst": short_date(t["worst"]),
                    "over": day_month(t["over"]),
                    "stay": t["stay"].label,
                    "place": t["stay"].place.name,
                },
                "country": t["stay"].place.country,
                "stay": t["stay"],
                "due": t["stay"].start_date,
                "sources": [SCHENGEN_SOURCE],
            }
            for t in out
        ]
    stay = present_on[worst_day]
    return [
        {
            "key": SCHENGEN_KEY,
            "kind": Finding.Kind.STAY_LIMIT,
            "urgency": Finding.Urgency.SOON,
            "title": _("Close to the Schengen limit: %(days)s of 90 days") % {"days": worst},
            "detail": _(
                "By %(plan)s, you'd use %(days)s of your 90 days in the 180 days up to "
                "%(date)s. Counted from the stays in this app only. "
                "Not legal advice: check with the official source."
            )
            % {"plan": plan, "days": worst, "date": short_date(worst_day)},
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


def passport(user, today: date, passports) -> list[dict]:
    """One warning, for the first stay whose passport question isn't settled.
    `passports`: (country code, expiry or None) for each one held. A stay in
    the traveller's own country asks nothing. Where they hold a passport of
    the area (free movement), six months beyond the stay isn't asked: only
    that it lasts the stay. Elsewhere the longest-lived passport decides, and
    when one is too short and another is fine, that is said, not warned."""
    from . import countries
    from .visa import FREE_MOVEMENT

    held = {code for code, _day in passports}
    dated = [(code, day) for code, day in passports if day]
    if not dated:
        return []

    def named(code):
        return countries.name(code)

    for stay in my_stays(user, today):
        country = stay.place.country
        if not country or country in held:
            continue
        where = present.place_label(stay.place)
        needed = _add_months(stay.end_date, PASSPORT_MONTHS)
        local = [(c, d) for c, d in passports if country in FREE_MOVEMENT and c in FREE_MOVEMENT]
        if local:
            # A passport of the area: no six months asked, but it must last the stay.
            if any(d is None or d >= stay.end_date for _c, d in local):
                continue
            code, expiry = max(local, key=lambda p: p[1])
            title = _("Passport expires before you leave %(place)s") % {"place": where}
            detail = _(
                "Your passport of %(country)s expires on %(expiry)s. %(stay)s (%(dates)s) "
                "ends on %(end)s. No six months beyond the stay are asked of a passport of "
                "this area, but it has to be valid while you are there. Renewing can take "
                "weeks: check your passport office's current times."
            ) % {
                "country": named(code),
                "expiry": short_date(expiry),
                "stay": stay.label,
                "dates": format_dates(stay.start_date, stay.end_date),
                "end": short_date(stay.end_date),
            }
            urgency = Finding.Urgency.URGENT
        else:
            code, expiry = max(dated, key=lambda p: p[1])
            short = [(c, d) for c, d in dated if d < needed]
            if not short:
                continue
            listed = ", ".join(
                _("%(country)s (expires %(expiry)s)")
                % {"country": named(c), "expiry": short_date(d)}
                for c, d in short
            )
            if expiry >= needed:
                # One is too short, another is fine: which to travel on.
                title = _("For %(place)s, travel on your passport of %(country)s") % {
                    "place": where,
                    "country": named(code),
                }
                detail = _(
                    "%(stay)s (%(dates)s) ends on %(end)s, and many countries want a passport "
                    "valid %(months)s months beyond your stay (to %(needed)s). Too short for "
                    "that: %(short)s. Fine: %(country)s (expires %(expiry)s). Check that the "
                    "passport you book and enter with is that one, and what it needs there."
                ) % {
                    "stay": stay.label,
                    "dates": format_dates(stay.start_date, stay.end_date),
                    "end": short_date(stay.end_date),
                    "months": PASSPORT_MONTHS,
                    "needed": short_date(needed),
                    "short": listed,
                    "country": named(code),
                    "expiry": short_date(expiry),
                }
                urgency = Finding.Urgency.INFO
            else:
                expired_during = expiry < stay.end_date
                title = (
                    _("Passport expires before you leave %(place)s")
                    if expired_during
                    else _("Passport may be too short for %(place)s")
                ) % {"place": where}
                detail = (
                    _(
                        "Your passport expires on %(expiry)s. %(stay)s (%(dates)s) ends on "
                        "%(end)s, and many countries want a passport valid %(months)s months "
                        "beyond your stay (to %(needed)s), and some airlines check it at "
                        "boarding. Renewing can take weeks: check the destination's rule and "
                        "your passport office's current times."
                    )
                    if len(dated) == 1
                    else _(
                        "None of your passports lasts long enough: %(short)s. %(stay)s "
                        "(%(dates)s) ends on %(end)s, and many countries want a passport valid "
                        "%(months)s months beyond your stay (to %(needed)s), and some airlines "
                        "check it at boarding. Renewing can take weeks: check the "
                        "destination's rule and your passport office's current times."
                    )
                ) % {
                    "expiry": short_date(expiry),
                    "short": listed,
                    "stay": stay.label,
                    "dates": format_dates(stay.start_date, stay.end_date),
                    "end": short_date(stay.end_date),
                    "months": PASSPORT_MONTHS,
                    "needed": short_date(needed),
                }
                urgency = Finding.Urgency.URGENT if expired_during else Finding.Urgency.SOON
        return [
            {
                "key": "rules:passport-validity",
                "kind": Finding.Kind.DOCUMENT,
                "urgency": urgency,
                "title": title,
                "detail": detail,
                "country": country,
                "stay": stay,
                "due": max(today, stay.start_date - timedelta(days=60)),
                "sources": [],
            }
        ]
    return []


def check(user, today: date | None = None) -> list[dict]:
    """`today` fixes the date for every place; without it each stay limit is
    reckoned in its own place's calendar."""
    fixed = today is not None
    today = today or timezone.localdate()
    profile = user.profile
    nationalities = profile.nationality_codes
    return (
        schengen(user, today, nationalities)
        + passport(user, today, profile.passports())
        + visa.findings(user, today if fixed else None)
        + vaccine_checks.findings(user, today)
    )


def sync(user, today: date | None = None) -> int:
    """Save what the checks find now and drop what they no longer find.
    Returns how many findings are new or changed."""
    if not hasattr(user, "person"):
        return 0
    changed, keys = 0, set()
    with translation.override(ENGLISH):
        english = check(user, today)
    with speaking(user):
        shown = check(user, today)
    for item, source in zip(shown, english, strict=True):
        key = item.pop("key")
        keys.add(key)
        _row, is_new = findings.save(
            user, key, source=RULES, english=(source["title"], source["detail"]), **item
        )
        changed += is_new
    findings.retire(user, RULES, keys)
    return changed

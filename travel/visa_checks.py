"""Coming visits abroad against each passport, the visas held and each
country's rules (travel/visa_rules.py). All of it is worked out here; no model
sees any of it.

Four answers: not needed, needed, already have, not checked. A pair of
countries nobody has looked up is "not checked", never "fine" and never a guess.
A last legal day typed on the stay beats everything else."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _

from . import countries, held_visas, visa, visa_rules
from .dates import format_dates, short_date
from .models import Status

NOT_NEEDED, NEEDED, HAVE, NOT_CHECKED = "not_needed", "needed", "have", "not_checked"
OWN = "own"  # their own country or free movement: easier than any rule
ALLOWED = {"single": 1, "double": 2}
MARGIN = 7  # days added to how long an application takes, where no last day is given
YES, UNSURE, NO = 0, 1, 2


def _is_home(user, visit) -> bool:
    return visit.zone in map(visa.zone, visa._home_countries(user, visit))


def coming(user, today: date | None = None) -> list:
    """Every coming visit abroad of the user and their contacts, ideas aside."""
    today = today or timezone.localdate()
    last = today + timedelta(days=settings.AGENT_HORIZON_DAYS)
    return [
        visit
        for who in visa.travellers(user)
        for visit in visa.visits(who, visa.stays_of(user, who, since=today))
        if visit.country and today <= visit.start <= last and not _is_home(user, visit)
    ]


@dataclass
class Option:
    """Going there on one of their passports."""

    passport: str
    kind: str
    row: object = None  # the VisaRules it was read from
    last: date | None = None  # the last day it allows, if known
    enough: int = YES  # for the whole visit

    @property
    def rule(self) -> dict:
        return self.row.rule if self.row else {}

    @property
    def order(self):
        kinds = [OWN, *visa_rules.KINDS]
        return self.enough, kinds.index(self.kind)


@dataclass
class Trip:
    visit: object
    status: str = NOT_CHECKED
    reason: str = ""  # why not checked: "nationality", "rule" or "days"
    says: str = ""  # the answer in a few words
    lines: list = field(default_factory=list)  # what else there is to know
    option: Option | None = None
    held: held_visas.Held | None = None  # the visa that covers it, or fails to
    problem: str = ""  # what is wrong with that one
    waiting: list = field(default_factory=list)  # passports nobody has looked up

    @property
    def tentative(self) -> bool:
        return any(s.status == Status.TENTATIVE for s in self.visit.stays)

    @property
    def applies(self) -> bool:
        """Whether there is something to apply for before going."""
        kinds = (visa_rules.ETA, visa_rules.E_VISA, visa_rules.EMBASSY)
        return self.status == NEEDED and bool(self.option) and self.option.kind in kinds

    @property
    def by(self) -> date | None:
        """The last sensible day to apply, where the source says enough."""
        if not self.applies:
            return None
        rule = self.option.rule
        takes = rule["processing_days"] and rule["processing_days"] + MARGIN
        ahead = max(rule["latest_days"], takes)
        return self.visit.start - timedelta(ahead) if ahead else None

    @property
    def opens(self) -> date | None:
        early = self.option.rule["earliest_days"] if self.applies else 0
        return self.visit.start - timedelta(early) if early else None

    @property
    def sources(self) -> list:
        return self.option.row.sources if self.option and self.option.row else []

    @property
    def checked(self) -> date | None:
        row = self.option.row if self.option else None
        return timezone.localdate(row.checked_at) if row else None


def _options(user, visit, stays, visas, rules) -> tuple[list[Option], list[str]]:
    """What each passport comes to, the best first, and those not looked up."""
    out, waiting = [], []
    for passport in visa.nationalities(user, visit.person):
        if visa_rules.free_to_go(visit.country, passport):
            out.append(Option(passport, OWN))
            continue
        row = rules.get(visa_rules.pair(visit.country, passport))
        if row is None:
            waiting.append(passport)
            continue
        kind, days = row.rule["kind"], row.rule["days"]
        last = visit.start + timedelta(days - 1) if days else None
        general = visa.BY_ZONE.get(visit.zone)
        if kind == visa_rules.FREE and general:
            limit = held_visas.rule_limit(user, visit, stays, visas, general).last
            limit = limit or visit.start - timedelta(1)  # over before it begins
            last = min(last, limit) if last else limit
        if last:
            enough = YES if last >= visit.end else NO
        else:
            enough = YES if visit.days < visa.LONG_VISIT else UNSURE
        out.append(Option(passport, kind, row, last, enough))
    return sorted(out, key=lambda o: o.order), waiting


# --- The visas held ---------------------------------------------------------------


def _is_for(v, visit) -> bool:
    if v.is_for(visit):
        return True
    # Someone who lives in one Schengen country may visit the others.
    return (
        v.long_stay
        and v.person.pk == visit.person.pk
        and v.area in visa.SCHENGEN
        and visit.zone == held_visas.SCHENGEN
    )


def _wrong(v, visit, used: int) -> str:
    """Why this visa doesn't carry the visit, or ""."""
    if v.end < visit.start:
        return _("the visa ends on %(day)s, before this trip") % {"day": short_date(v.end)}
    if v.start > visit.start:
        return _("the visa begins on %(day)s, after this trip does") % {"day": short_date(v.start)}
    if used >= ALLOWED.get(v.entries, used + 1):
        return _("the entries of the visa are used up by an earlier trip")
    if v.end < visit.end:
        return _("the visa ends on %(day)s, during this trip") % {"day": short_date(v.end)}
    if v.last_day(visit.start) < visit.end:
        return _("the visa allows %(allowed)s days a visit, and this one is %(days)s") % {
            "allowed": v.days,
            "days": visit.days,
        }
    return ""


def _held_for(visas, visit, used) -> tuple[held_visas.Held | None, str]:
    """The visa for this visit and what is wrong with it: one that carries it if
    there is any, else the one that comes closest."""
    fit = [(v, _wrong(v, visit, used[v.code])) for v in visas if _is_for(v, visit)]
    good = [v for v, wrong in fit if not wrong]
    if good:
        # The one with the fewest entries and the nearest end goes first.
        return min(good, key=lambda v: (ALLOWED.get(v.entries, 99), v.end)), ""

    def close(found):
        v, _wrong = found
        return v.start <= visit.start <= v.end, v.end

    return max(fit, key=close, default=(None, ""))


# --- The answer -------------------------------------------------------------------


def _passport(code: str) -> str:
    return _("passport of %(country)s") % {"country": countries.name(code)}


def _needed(option: Option) -> str:
    return {
        visa_rules.ON_ARRIVAL: _("Visa on arrival"),
        visa_rules.ETA: _("Electronic travel authorisation"),
        visa_rules.E_VISA: _("E-visa, applied for online"),
        visa_rules.EMBASSY: _("Visa from an embassy or consulate"),
    }[option.kind]


def _answer(trip: Trip, options, permit, today: date) -> None:
    visit, best = trip.visit, options[0] if options else None
    trip.option = best
    if permit:
        day = short_date(permit.last_day)
        trip.option = None
        if permit.last_day >= visit.end:
            trip.status = HAVE
            trip.says = _("Last legal day %(day)s, as you entered it") % {"day": day}
        else:
            trip.status = NEEDED
            trip.says = _("It runs past the last legal day you entered, %(day)s") % {"day": day}
    elif best and best.kind == OWN:
        trip.status, trip.says = NOT_NEEDED, _("Free to go and stay")
    elif best and best.kind == visa_rules.FREE and best.enough == YES:
        trip.status = NOT_NEEDED
        days = best.rule["days"]
        trip.says = _("Visa-free for %(n)s days") % {"n": days} if days else _("Visa-free")
    elif trip.held and not trip.problem:
        trip.status = HAVE
        trip.says = held_visas.TYPES[trip.held.type] + " · " + held_visas.area_name(trip.held.area)
    elif best and best.kind == visa_rules.FREE and best.enough == UNSURE:
        trip.reason = "days"
        trip.says = _("Visa-free, but the source doesn't say for how many days")
    elif best and best.kind == visa_rules.FREE:
        trip.status = NEEDED
        trip.says = (
            _("Visa-free only until %(day)s, and the trip is longer")
            % {"day": short_date(best.last)}
            if best.last >= visit.start
            else _("The visa-free days are used up before it begins")
        )
    elif best:
        trip.status, trip.says = NEEDED, _needed(best)
    elif trip.held:
        trip.status, trip.says = NEEDED, _("The visa held isn't enough")
    elif trip.waiting:
        trip.reason, trip.says = "rule", _("Nobody has looked this up yet")
    else:
        trip.reason, trip.says = "nationality", _("No nationality entered")
    if trip.held is None or trip.status != HAVE:
        trip.held = trip.held if trip.problem and trip.status == NEEDED else None
    trip.problem = trip.problem if trip.held else ""


def _more(user, trip: Trip) -> list[str]:
    """What else there is to know, one line each."""
    visit, option, out = trip.visit, trip.option, []
    if trip.problem:
        out.append(trip.problem[:1].upper() + trip.problem[1:] + ".")
    if trip.status == HAVE and trip.held:
        out.append(_("Valid until %(day)s") % {"day": short_date(trip.held.end)} + ".")
        if visit.countries != {trip.held.area} and trip.held.long_stay:
            out.append(_("Other Schengen countries only for short visits, up to 90 days in 180."))
    rule = option.rule if option and trip.status != HAVE else {}
    if rule:
        if option.kind != visa_rules.FREE and option.enough == NO and not trip.problem:
            out.append(
                _("It allows %(allowed)s days a visit, and this one is %(days)s.")
                % {"allowed": rule["days"], "days": visit.days}
            )
        if rule["note"]:
            out.append(rule["note"].rstrip(".") + ".")
        if rule["passport_days"]:
            leaving = rule["passport_from"] == visa_rules.DEPARTURE
            until = (visit.end if leaving else visit.start) + timedelta(rule["passport_days"])
            text = _("The passport must be valid until %(day)s or later.")
            values = {"day": short_date(until)}
            mine = dict(user.profile.passports()) if visit.person.user_id == user.pk else {}
            if (ends := mine.get(option.passport)) and ends < until:
                text = _("The passport must be valid until %(day)s, and yours ends on %(ends)s.")
                values["ends"] = short_date(ends)
            out.append(text % values)
        if trip.applies and rule["processing_days"]:
            out.append(_("An application takes about %(n)s days.") % {"n": rule["processing_days"]})
    free = option and option.kind == OWN
    if trip.waiting and trip.status != HAVE and (option or trip.held) and not free:
        names = ", ".join(countries.name(c) for c in trip.waiting)
        out.append(_("Not looked up yet for the passport of %(countries)s.") % {"countries": names})
    return out


def _of_one(user, who, visas, today: date) -> list[Trip]:
    """One traveller's coming visits. The past ones count for the entries that
    a visa has left."""
    stays = list(visa.stays_of(user, who))
    every = [v for v in visa.visits(who, stays) if v.country and not _is_home(user, v)]
    last = today + timedelta(days=settings.AGENT_HORIZON_DAYS)
    if not any(today <= v.start <= last for v in every):
        return []
    mine = [v for v in visas if v.person.pk == who.pk]
    passports = visa.nationalities(user, who)
    rules = visa_rules.held([visa_rules.pair(v.country, p) for v in every for p in passports], user)
    out, used = [], Counter()
    for visit in every:
        options, waiting = _options(user, visit, stays, mine, rules)
        trip = Trip(visit, waiting=waiting)
        # One that has expired already is of no use to a trip still to come.
        usable = mine if visit.start < today else [v for v in mine if v.end >= today]
        trip.held, trip.problem = _held_for(usable, visit, used)
        on, without = trip.held, options and options[0].kind in (OWN, visa_rules.FREE)
        if on and on.start <= visit.start <= on.end and not (without and options[0].enough == YES):
            used[on.code] += 1
        if today <= visit.start <= last:
            _answer(trip, options, visa.permit_for(user, visit), today)
            trip.lines = _more(user, trip)
            out.append(trip)
    return out


def trips(user, today: date | None = None) -> list[Trip]:
    """Every coming visit abroad, soonest first."""
    today = today or timezone.localdate()
    visas = held_visas.record(user, today)
    out = [t for who in visa.travellers(user) for t in _of_one(user, who, visas, today)]
    return sorted(out, key=lambda t: (t.visit.start, t.visit.person.pk != user.person.pk))


def next_step(trip: Trip) -> str:
    """What to do where nothing could be said."""
    if trip.reason == "nationality":
        return _("Enter the nationality, and it can be looked up.")
    if trip.reason == "rule":
        return _(
            "Research on the To do page looks it up. Until then, look at the government's own site."
        )
    if trip.reason == "days":
        return _("Look up on the official site how long it allows.")
    return ""


def as_data(user) -> list[dict]:
    """For a connected app with the permission of its own."""
    out = []
    for t in trips(user):
        rule = t.option.rule if t.option else {}
        out.append(
            {
                "person_id": t.visit.person.pk,
                "name": t.visit.person.name,
                "you": t.visit.person.user_id == user.pk,
                "where": held_visas.where(t.visit),
                "from": t.visit.start.isoformat(),
                "to": t.visit.end.isoformat(),
                "tentative": t.tentative,
                "status": t.status,
                "says": str(t.says),
                "details": t.lines,
                "passport": t.option.passport if t.option else None,
                "kind": t.option.kind if t.option else None,
                "days_allowed": rule.get("days") or None,
                "visa_code": t.held.code if t.held else None,
                "apply_from": t.opens.isoformat() if t.opens else None,
                "apply_by": t.by.isoformat() if t.by else None,
                "next": next_step(t),
                "sources": t.sources,
                "checked_on": t.checked.isoformat() if t.checked else None,
            }
        )
    return out


def row(user, t: Trip, today: date) -> dict:
    """One trip as the page shows it."""
    names = {
        NOT_NEEDED: _("Not needed"),
        NEEDED: _("Needed"),
        HAVE: _("Already have"),
        NOT_CHECKED: _("Not checked"),
    }
    return {
        "who": "" if t.visit.person.user_id == user.pk else t.visit.person.name,
        "where": held_visas.where(t.visit),
        "dates": format_dates(t.visit.start, t.visit.end),
        "tentative": t.tentative,
        "status": t.status,
        "status_label": names[t.status],
        "says": str(t.says),
        "passport": _passport(t.option.passport) if t.option and t.status != HAVE else "",
        "lines": t.lines,
        "opens": short_date(t.opens) if t.opens and t.opens > today else "",
        "by": short_date(t.by) if t.by else "",
        "late": bool(t.by and t.by < today),
        "no_date": t.applies and not t.by,
        "next": next_step(t),
        "sources": t.sources,
        "checked": short_date(t.checked) if t.checked else "",
    }

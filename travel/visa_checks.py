"""Coming visits abroad against each passport, the visas held and each
country's rules (travel/visa_rules.py). All of it is worked out here; no model
sees any of it, and what goes on the to-do list says nothing of the visas held.

Four answers: not needed, needed, already have, not checked. A pair of
countries nobody has looked up is "not checked", never "fine" and never a guess.
A last legal day typed on the stay beats everything else."""

import copy
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _

from . import countries, held_visas, visa, visa_rules
from .dates import format_dates, short_date
from .models import Finding, Status

NOT_NEEDED, NEEDED, HAVE, NOT_CHECKED = "not_needed", "needed", "have", "not_checked"
CHECK = "check"  # nothing found that is needed, and something left open
OWN = "own"  # their own country or free movement: easier than any rule
ALLOWED = {"single": 1, "double": 2}
MARGIN = 7  # days added to how long an application takes, where no last day is given
YES, UNSURE, NO = 0, 1, 2


def _is_home(user, visit) -> bool:
    return visit.zone in map(visa.zone, visa._home_countries(user, visit))


def coming(user, today: date | None = None) -> list:
    """Every visit abroad of the user and their contacts that is under way or
    still to come, ideas aside."""
    today = today or timezone.localdate()
    last = today + timedelta(days=settings.AGENT_HORIZON_DAYS)
    return [
        visit
        for who in visa.travellers(user)
        for visit in visa.visits(who, visa.stays_of(user, who, since=today))
        if visit.country and visit.start <= last and not _is_home(user, visit)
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
    tried: date | None = None  # when those were looked for, and nothing was found
    failed: date | None = None  # when a look-up of those last broke off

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
    elif (
        best
        and best.kind == visa_rules.FREE
        and best.enough == YES
        and not (
            best.rule.get("unsure") and trip.held and not trip.problem  # then the visa held says it
        )
    ):
        days = best.rule["days"]
        trip.says = _("Visa-free for %(n)s days") % {"n": days} if days else _("Visa-free")
        # "Not needed" only when nothing is open: a travel authorisation that
        # may have come in is for the traveller to check.
        trip.status = CHECK if best.rule.get("unsure") else NOT_NEEDED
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
    elif trip.waiting and trip.failed:
        trip.reason = "failed"
        trip.says = _("The look-up on %(day)s didn't finish") % {"day": short_date(trip.failed)}
    elif trip.waiting and trip.tried:
        trip.reason = "tried"
        trip.says = _("Looked up on %(day)s, no official source found") % {
            "day": short_date(trip.tried)
        }
    elif trip.waiting:
        trip.reason, trip.says = "rule", _("Nobody has looked this up yet")
    else:
        trip.reason, trip.says = "nationality", _("No nationality entered")
    if trip.held is None or trip.status != HAVE:
        trip.held = trip.held if trip.problem and trip.status == NEEDED else None
    trip.problem = trip.problem if trip.held else ""


def _more(user, trip: Trip, today: date) -> list[str]:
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
        if trip.status == CHECK:
            out.append(_("A travel authorisation may apply, and its status wasn't confirmed."))
        elif rule.get("unsure") and trip.status == NEEDED and not trip.held:
            # Needed as far as anyone read, on a page that may be out of date.
            out.append(
                _("This couldn't be confirmed on a current official page: check before you apply.")
            )
        if option.kind != visa_rules.FREE and option.enough == NO and not trip.problem:
            out.append(
                _("It allows %(allowed)s days a visit, and this one is %(days)s.")
                % {"allowed": rule["days"], "days": visit.days}
            )
        if rule["note"]:
            out.append(_stopped(rule["note"]))
        if line := _passport_line(user, trip, rule, today):
            out.append(line)
        if trip.applies and rule["processing_days"]:
            out.append(_("An application takes about %(n)s days.") % {"n": rule["processing_days"]})
    free = option and option.kind == OWN
    if trip.waiting and trip.status != HAVE and (option or trip.held) and not free:
        names = ", ".join(countries.name(c) for c in trip.waiting)
        out.append(_("Not looked up yet for the passport of %(countries)s.") % {"countries": names})
    return out


def _stopped(text: str) -> str:
    """With a full stop, unless it ends by itself: with one, or cut short."""
    text = text.rstrip()
    return text if text.endswith((".", "…", "!", "?")) else text + "."


def _passport_line(user, trip: Trip, rule: dict, today: date) -> str:
    """How long the passport has to last for this visit, and whether the
    user's own does."""
    visit, applying = trip.visit, rule["passport_from"] == visa_rules.APPLICATION
    start = {visa_rules.DEPARTURE: visit.end, visa_rules.APPLICATION: today}
    until = visa_rules.passport_until(rule, start.get(rule["passport_from"], visit.start))
    if until is None:
        return ""
    mine = dict(user.profile.passports()) if visit.person.user_id == user.pk else {}
    ends = mine.get(trip.option.passport)
    if applying:
        months = visa_rules.passport_months(rule)
        text = (
            _("The passport must be valid for %(n)s months or more on the day you apply.")
            % {"n": months}
            if months
            else _("The passport must be valid for %(n)s days or more on the day you apply.")
            % {"n": rule["passport_days"]}
        )
        if ends and ends < until:
            text += " " + _("Yours ends on %(ends)s.") % {"ends": short_date(ends)}
        return text
    if ends and ends < until:
        return _("The passport must be valid until %(day)s, and yours ends on %(ends)s.") % {
            "day": short_date(until),
            "ends": short_date(ends),
        }
    return _("The passport must be valid until %(day)s or later.") % {"day": short_date(until)}


def _of_one(user, who, visas, today: date) -> list[Trip]:
    """One traveller's coming visits. The past ones count for the entries that
    a visa has left."""
    stays = list(visa.stays_of(user, who))
    every = [v for v in visa.visits(who, stays) if v.country and not _is_home(user, v)]
    last = today + timedelta(days=settings.AGENT_HORIZON_DAYS)
    if not any(v.end >= today and v.start <= last for v in every):
        return []
    mine = [v for v in visas if v.person.pk == who.pk]
    passports = visa.nationalities(user, who)
    pairs = [visa_rules.pair(v.country, p) for v in every for p in passports]
    rules, tried = visa_rules.held(pairs, user), visa_rules.tried(pairs, user)
    failed = visa_rules.failed(pairs, user)
    out, used = [], Counter()
    for visit in every:
        options, waiting = _options(user, visit, stays, mine, rules)
        trip = Trip(visit, waiting=waiting)
        looked = [tried.get(visa_rules.pair(visit.country, p)) for p in waiting]
        if waiting and all(looked):  # one still to look up can be: "nobody has yet"
            trip.tried = max(looked)
        broke = [day for p in waiting if (day := failed.get(visa_rules.pair(visit.country, p)))]
        if broke:
            trip.failed = max(broke)
        # One that has expired already is of no use to a trip still to come.
        usable = mine if visit.start < today else [v for v in mine if v.end >= today]
        trip.held, trip.problem = _held_for(usable, visit, used)
        on, without = trip.held, options and options[0].kind in (OWN, visa_rules.FREE)
        if on and on.start <= visit.start <= on.end and not (without and options[0].enough == YES):
            used[on.code] += 1
        if visit.end >= today and visit.start <= last:
            _answer(trip, options, visa.permit_for(user, visit), today)
            trip.lines = _more(user, trip, today)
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
    if trip.reason == "failed":
        return _("The next research run tries again. Until then, check the government's own site.")
    if trip.reason == "tried":
        return _("Check the government's own site.")
    if trip.status == CHECK:
        return _("Check the official site before you go.")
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
                "under_way": t.visit.start < timezone.localdate(),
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
        CHECK: _("Check before you go"),
    }
    here = t.visit.start < today  # under way: the day to apply by is behind them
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
        "under_way": here,
        "opens": short_date(t.opens) if t.opens and t.opens > today else "",
        "by": short_date(t.by) if t.by and not here else "",
        "late": bool(t.by and t.by < today),
        "no_date": t.applies and not t.by and not here,
        "next": next_step(t),
        "sources": t.sources,
        "checked": short_date(t.checked) if t.checked else "",
    }


# --- The to-do list ---------------------------------------------------------------

# One key for one visit: the item that asks to check becomes the one that says
# to apply, and never stands beside it (visa._entry).
ENTRY, HELD = "visa:entry:", "visa:held:"
SHOWN_BEFORE = 60  # days before the last day to apply, where no first day is given
LAST_CALL = 14  # days from which applying can't wait
TOO_NEAR = 21  # and days before a trip from which nothing about it can


def key(visit) -> str:
    return f"{ENTRY}{visit.person.pk}:{visit.country}:{visit.start}:{visit.end}"


def _quiet_ones(user, trip: Trip) -> bool:
    """Whether the stored to-do has to keep to "a travel document". The list is
    also read by connected apps, by Vee and by emails: none of them learns of a
    visa that someone holds, or of a contact's passport."""
    return bool(trip.held) or trip.visit.person.user_id != user.pk


def _neutral() -> dict:
    return {
        "title": _("A travel document needs a look"),
        "detail": _("Open Visas, under To do, to see which. Only you can."),
    }


def _item(key_, visit, urgency, due=None, sources=(), **text) -> dict:
    return {
        "key": key_,
        "kind": Finding.Kind.ENTRY,
        "urgency": urgency,
        "country": visit.country,
        "stay": visit.stays[0],
        "due": due,
        "sources": list(sources),
        **text,
    }


def _apply_text(trip: Trip) -> dict:
    """For the user's own passport, with no visa held: from the plan, their
    passports and the country's rule, which is what the list has always held."""
    visit, option = trip.visit, trip.option
    where = visit.entered_at
    if not trip.applies:
        title = _("%(where)s: %(says)s") % {"where": where, "says": trip.says}
    elif trip.by:
        title = _("Apply by %(day)s for %(where)s: %(what)s") % {
            "day": short_date(trip.by),
            "where": where,
            "what": trip.says,
        }
    else:
        title = _("Apply for %(where)s: %(what)s") % {"where": where, "what": trip.says}
    lines = [_("Passport: %(country)s.") % {"country": countries.name(option.passport)}]
    if trip.tentative:
        lines.append(_("This trip is still tentative."))
    lines += trip.lines
    lines.append(_("Rules change: confirm with the official source before you apply or book."))
    return {"title": title, "detail": "\n".join(lines)}


def _todo(user, trip: Trip, today: date) -> dict | None:
    visit, option = trip.visit, trip.option
    if visit.start < today:
        return None  # under way: nothing to apply for before going any more
    if trip.status == CHECK:
        if _quiet_ones(user, trip):
            return _item(key(visit), visit, Finding.Urgency.SOON, **_neutral())
        title = _("%(where)s: check whether a travel authorisation applies") % {
            "where": visit.entered_at
        }
        lines = [*trip.lines, _("Check the official site before you go.")]
        text = {"title": title, "detail": "\n".join(lines)}
        return _item(key(visit), visit, Finding.Urgency.SOON, None, trip.sources, **text)
    if trip.status != NEEDED or not (option or trip.held):
        return None  # nothing to do, or a day typed by hand, which has its own (visa._entered)
    ahead = (visit.start - today).days
    short = option and option.enough == NO
    if not trip.held:
        if not trip.applies and (not short or visit.zone in visa.BY_ZONE):
            return None  # given at the border, or the general rule's own warning says it
        first = trip.opens or (trip.by or visit.start) - timedelta(SHOWN_BEFORE)
        if trip.applies and today < first:
            return None
        if visa.from_connected(user, visit):
            return None  # a connected app has put it on the list already
    near = ahead <= TOO_NEAR or (trip.by and (trip.by - today).days <= LAST_CALL)
    urgency = Finding.Urgency.URGENT if near else Finding.Urgency.SOON
    text = _neutral() if _quiet_ones(user, trip) else _apply_text(trip)
    sources = () if _quiet_ones(user, trip) else trip.sources
    return _item(key(visit), visit, urgency, trip.by, sources, **text)


def _present(user, today: date) -> list[tuple]:
    """(key, limit) of each visit going on now that stands on a visa held."""
    return [
        (f"{HELD}{x.visit.person.pk}:{x.visit.stays[0].pk}", x)
        for days in held_visas.days_left(user, today)
        for x in days.limits
        if x.visit.start < today and x.basis == held_visas.BY_VISA
    ]


def todos(user, today: date) -> tuple[list[dict], set[str]]:
    """What goes on the to-do list, and the visits (by key) about which nothing
    more needs to be asked. Stored as it is here, for others than the
    traveller's own eyes: nothing of the visas held is in it."""
    if not (held_visas.is_on() and held_visas.readable()):
        return [], set()
    every = trips(user, today)
    out = [item for t in every if (item := _todo(user, t, today))]
    present = _present(user, today)
    for key_, limit in present:
        if not limit.over or (limit.last - today).days > max(visa.REMIND):
            continue
        near = (limit.last - today).days <= LAST_CALL
        urgency = Finding.Urgency.URGENT if near else Finding.Urgency.SOON
        out.append(_item(key_, limit.visit, urgency, **_neutral()))
    # One that is done or dismissed isn't brought back by the calendar alone.
    closed = dict(
        Finding.objects.filter(user=user, key__in=[f["key"] for f in out])
        .exclude(state=Finding.State.OPEN)
        .values_list("key", "urgency")
    )
    out = [f | {"urgency": closed.get(f["key"], f["urgency"])} for f in out]
    known = {key(t.visit) for t in every if t.status != NOT_CHECKED and t.visit.start >= today}
    return out, known | {key(limit.visit) for _key, limit in present}


def remarks(user, found) -> dict[int, dict]:
    """{id of a to-do: what the visas add to it}, for the pages of the traveller
    themself. Never for a tool, an email or anyone else."""
    ours = [
        f
        for f in found
        if f.user_id == user.pk
        and f.source == Finding.Source.RULES
        and f.key.startswith((ENTRY, HELD))
    ]
    if not ours or not (held_visas.is_on() and held_visas.readable()):
        return {}
    today, out = timezone.localdate(), {}
    every = {key(t.visit): t for t in trips(user, today)}
    ending = dict(_present(user, today)) if any(f.key.startswith(HELD) for f in ours) else {}

    def named(visit) -> str:
        where = held_visas.where(visit)
        mine = visit.person.user_id == user.pk
        return where if mine else f"{visit.person.name}: {where}"

    for f in ours:
        if limit := ending.get(f.key):
            says = _("last legal day %(day)s by the visa") % {"day": short_date(limit.last)}
        elif (t := every.get(f.key)) and t.status == NEEDED and _quiet_ones(user, t):
            says = t.problem or str(t.says)
            if t.by:
                says += " · " + _("apply by %(day)s") % {"day": short_date(t.by)}
        else:
            continue
        visit = limit.visit if limit else t.visit
        row_ = {"name": named(visit), "state": "missing", "says": says}
        out[f.pk] = {
            "title": _("Visa: %(where)s") % {"where": named(visit)},
            "health": [row_],
            "about": "visas",
        }
    return out


def quiet(f: Finding) -> Finding:
    """One of these as it goes into an email or a notification, which others
    may see: that there is one, and not what about."""
    if not (held_visas.is_on() and f.key.startswith((ENTRY, HELD))):
        return f
    f = copy.copy(f)
    f.title, f.sources = _("A travel document needs a look"), []
    f.detail, f.stay, f.trip = _("Open your list to see it."), None, None
    return f

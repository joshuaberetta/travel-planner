"""A traveller's coming trips against each country's vaccination rules and
their own record. All of it is worked out here; no model sees any of it.

What is kept on the to-do list is only what the plan and the rules say. What
the record says to it (covered, runs out, not on your list) is worked out each
time for the owner's own pages (remarks), and written nowhere. A reminder of a
date in the record is kept as "a health reminder is due" and nothing more, since
the list is also read by connected apps, by Vee and by emails."""

import copy
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _

from . import countries, vaccine_rules, vaccines
from .dates import format_dates, short_date
from .findings import same_page
from .models import Finding, Status

TRIP, REMINDER = "vaccines:", "vaccine-due:"  # the keys of the to-dos made here
# How long a stay in a country counts as coming from it, where the source gives
# no number: yellow fever's six days, in the International Health Regulations.
RECENT = 6
# Travel clinics ask to be seen a month or more ahead, whatever is needed.
CLINIC = 28
SHORTLY = 21  # days before a trip from which what it requires can't wait
LONG_PAST = 365  # days after which a missed booster is no longer news
APPLIES, DEPENDS, NOT_NEEDED = "yes", "depends", "no"
COVERED, MISSING, RUNS_OUT, NOT_LISTED = "covered", "missing", "runs_out", "not_listed"


@dataclass
class Visit:
    """Stays one after the other in one country."""

    country: str
    stays: list
    before: list = field(default_factory=list)  # the visits before it, in order
    home: str = ""
    # Home, or somewhere the trip before it has just been about: what is
    # recommended for it isn't said twice.
    again: bool = False

    @property
    def start(self) -> date:
        return self.stays[0].start_date

    @property
    def end(self) -> date:
        return max(s.end_date for s in self.stays)

    def came_from(self, days: int) -> set[str]:
        """The countries they were in shortly before. Where the plan has a gap
        just before, they come from home, if that is known."""
        since = self.start - timedelta(days=days or RECENT)
        out = {v.country for v in self.before if v.end >= since}
        return (out | {self.home} if self.home and self.gap else out) - {self.country}

    @property
    def gap(self) -> bool:
        day_before = self.start - timedelta(days=1)
        return not any(v.end >= day_before for v in self.before)


def _on(user) -> bool:
    return vaccines.is_on() and vaccines.readable()


def visits(user, today: date, under_way: bool = False) -> list[Visit]:
    """The coming ones, soonest first, ideas aside, and with `under_way` the
    one going on now. Each knows the ones before it, a year back, which is the
    order that a requirement can depend on."""
    from .agent_rules import my_stays

    home = user.profile.home_base.country if user.profile.home_base else ""
    out: list[Visit] = []
    for stay in my_stays(user, today - timedelta(days=366)).exclude(status=Status.IDEA):
        country = stay.place.country
        if not country:
            continue
        if out and out[-1].country == country and stay.start_date <= out[-1].end + timedelta(1):
            out[-1].stays.append(stay)
        else:
            out.append(Visit(country, [stay], list(out), home))
    lately = today - timedelta(days=60)
    for visit in out:
        visit.again = visit.country == visit.home or any(
            v.country == visit.country and v.end >= lately for v in visit.before
        )
    last = today + timedelta(days=settings.AGENT_HORIZON_DAYS)
    return [v for v in out if (v.end if under_way else v.start) >= today and v.start <= last]


@dataclass
class Need:
    """One rule, for one visit."""

    rule: dict
    visit: Visit

    @property
    def label(self) -> str:
        return vaccine_rules.label(self.rule)

    @property
    def routine(self) -> bool:
        return vaccine_rules.is_routine(self.rule)

    @property
    def required(self) -> bool:
        return self.rule["level"] == vaccine_rules.REQUIRED

    @property
    def from_where(self) -> list[str]:
        """The countries on their route that the rule is about."""
        came = self.visit.came_from(self.rule["recent_days"])
        return sorted(came & set(self.rule["from_countries"]))

    @property
    def applies(self) -> str:
        if self.rule["applies"] == vaccine_rules.EVERYONE:
            return APPLIES
        if self.rule["applies"] == vaccine_rules.SOME:
            return DEPENDS
        if self.from_where:
            return APPLIES
        unknown = self.visit.gap and not self.visit.home
        return DEPENDS if unknown or not self.rule["from_countries"] else NOT_NEEDED

    @property
    def why(self) -> str:
        """In a few words, whom it is for and why them."""
        rule, parts = self.rule, []
        if self.from_where:
            names = ", ".join(countries.name(c) for c in self.from_where)
            parts.append(_("because you come from %(countries)s") % {"countries": names})
        elif rule["applies"] == vaccine_rules.ARRIVING and self.applies == DEPENDS:
            parts.append(_("depends on where you arrive from"))
        if rule["transit_hours"] and not self.from_where:
            parts.append(
                _("changing planes for %(hours)s hours or more in a country with a risk counts too")
                % {"hours": rule["transit_hours"]}
            )
        if rule["who"]:
            parts.append(rule["who"])
        return "; ".join(parts)

    @property
    def ahead(self) -> int:
        """Days before arrival by which to see to it."""
        return max(CLINIC, self.rule["days_before"], self.rule["course_days"])

    def met(self, doses) -> tuple[str, str]:
        """(state, in words): what the traveller's record says to it."""
        if self.routine:
            return "", ""  # not one vaccine: nothing on a list answers it
        mine = [d for d in doses if self._is(d)]  # the newest first
        if not mine:
            return NOT_LISTED, _("not on your list")
        counts = timedelta(days=self.rule["days_before"])
        for d in mine:
            if (
                d.finished
                and d.date + counts <= self.visit.start
                and (d.until is None or d.until >= self.visit.end)
            ):
                says = (
                    _("covered until %(day)s") % {"day": short_date(d.until)}
                    if d.until
                    else _("covered")
                )
                if self.required and not d.certificate:
                    says = _("%(covered)s, but the certificate isn't ticked") % {"covered": says}
                return COVERED, says
        last = mine[0]
        if not last.finished:
            return MISSING, _("a dose is missing: you have %(dose)s of %(of)s") % {
                "dose": last.dose,
                "of": last.of,
            }
        if last.until and last.until < self.visit.start:
            return RUNS_OUT, _("runs out on %(day)s, before this trip") % {
                "day": short_date(last.until)
            }
        if last.until and last.until < self.visit.end:
            return RUNS_OUT, _("runs out on %(day)s, during this trip") % {
                "day": short_date(last.until)
            }
        return MISSING, _("given too late: it counts from %(day)s") % {
            "day": short_date(last.date + counts)
        }

    def _is(self, dose) -> bool:
        if self.routine:
            return False
        if self.rule["vaccine"] == vaccines.OTHER:
            return dose.name.casefold() == self.rule["name"].casefold()
        return dose.covers(self.rule["vaccine"])


def needs(visit: Visit, rules, every: bool = False) -> list[Need]:
    """What the country's rules come to for this visit: the required first. Of
    going home, or back to a country, only what the way there requires, unless
    asked for every one."""
    if rules is None:
        return []
    out, routine = [], False
    for rule in rules.rules:
        need = Need(rule, visit)
        if not (need.routine and routine):  # said once, however often it was kept
            out.append(need)
        routine |= need.routine
    if visit.again and not every:
        out = [n for n in out if n.required and n.applies == APPLIES]
    return sorted(out, key=lambda n: (not n.required, n.applies == NOT_NEEDED, n.label.casefold()))


# --- The to-do list ---------------------------------------------------------------


def _names(found) -> str:
    return ", ".join(f"{n.label} ({n.why})" if n.why else n.label for n in found)


def _trip(visit: Visit, rules, today: date, closed=()) -> dict | None:
    """The to-do for one visit: from the plan and the rules alone. One that is
    done or dismissed (its key in `closed`) keeps its day, so that the
    calendar alone doesn't bring it back."""
    every = needs(visit, rules)
    if not any(n.applies != NOT_NEEDED for n in every):
        return None
    must = [n for n in every if n.required and n.applies == APPLIES]
    may = [n for n in every if n.required and n.applies == DEPENDS]
    good = [n for n in every if not n.required and n.applies != NOT_NEEDED]
    not_so = [n for n in every if n.required and n.applies == NOT_NEEDED]
    ahead = max(n.ahead for n in every if n.applies != NOT_NEEDED)
    lines = [
        text % {"vaccines": _names(found)}
        for text, found in (
            (_("Required to enter: %(vaccines)s."), must),
            (_("Required for some: %(vaccines)s."), may),
            (_("Recommended, not required: %(vaccines)s."), good),
            (_("Not needed on your route: %(vaccines)s."), not_so),
        )
        if found
    ]
    if ahead > CLINIC:
        lines.append(
            _("Start at least %(days)s days before: one of these needs that.") % {"days": ahead}
        )
    lines.append(
        _("Not medical advice. Check the official source, and ask a travel clinic what to take.")
    )
    due = visit.start - timedelta(days=ahead)
    late = due < today and f"{TRIP}{visit.stays[0].code}" not in closed
    if late:
        # Too near for a date: "was due" some weeks ago would be no help.
        lines.insert(0, _("As soon as you can: a travel clinic asks for about a month."))
    urgency = Finding.Urgency.INFO
    if must or may or (due - today).days <= 45:
        urgency = Finding.Urgency.SOON
    if must and (visit.start - today).days <= SHORTLY:
        urgency = Finding.Urgency.URGENT
    sources = {}
    for n in every:
        for s in n.rule["sources"]:
            sources.setdefault(same_page(s["url"]), s)  # each page once
    return {
        "key": f"{TRIP}{visit.stays[0].code}",
        "kind": Finding.Kind.HEALTH,
        "urgency": urgency,
        "title": _("Vaccinations for %(country)s") % {"country": countries.name(visit.country)},
        "detail": "\n".join(lines),
        "country": visit.country,
        "stay": visit.stays[0],
        "due": None if late else due,
        "sources": list(sources.values()) or rules.sources,
    }


@dataclass
class Reminder:
    """A date in the record that is coming up, or that a trip can't wait for."""

    vaccine: vaccines.Vaccine
    visit: Visit | None  # the first trip that it runs out before the end of

    @property
    def key(self) -> str:
        last = self.vaccine.last
        return f"{REMINDER}{last.code}:{last.rev}"

    @property
    def by(self) -> date:
        until = self.vaccine.last.until
        return min(until, self.visit.start) if self.visit else until


def reminders(user, today: date, coming, rules) -> list[Reminder]:
    out = []
    for v in vaccines.record(user, today):
        until = v.last.until
        if until is None:
            continue
        first = next(
            (
                visit
                for visit in coming
                if until < visit.end
                and any(
                    n.applies != NOT_NEEDED and n._is(v.last)
                    for n in needs(visit, rules.get(visit.country), every=True)
                )
            ),
            None,
        )
        reminder = Reminder(v, first)
        early = today >= reminder.by - timedelta(days=vaccines.SOON)
        if early and (first or (today - until).days <= LONG_PAST):
            out.append(reminder)
    return out


def _coming(user, today: date, under_way: bool = False):
    coming = visits(user, today, under_way)
    return coming, vaccine_rules.held([v.country for v in coming], user)


def findings(user, today: date) -> list[dict]:
    """What goes on the to-do list. It is stored as it is here, and others than
    the traveller's own eyes may read it: nothing of their record is in it."""
    if not _on(user):
        return []
    coming, rules = _coming(user, today)
    shut = set(
        Finding.objects.filter(user=user, key__startswith=TRIP)
        .exclude(state=Finding.State.OPEN)
        .values_list("key", flat=True)
    )
    out = [t for v in coming if (t := _trip(v, rules.get(v.country), today, shut))]
    for r in reminders(user, today, coming, rules):
        near = r.visit and (r.visit.start - today).days <= SHORTLY
        out.append(
            {
                "key": r.key,
                "kind": Finding.Kind.HEALTH,
                "urgency": Finding.Urgency.URGENT if near else Finding.Urgency.SOON,
                "title": _("A health reminder is due"),
                "detail": _("Open Vaccinations, under To do, to see which. Only you can."),
            }
        )
    # One that is done or dismissed isn't brought back by the calendar alone.
    closed = dict(
        Finding.objects.filter(user=user, key__in=[f["key"] for f in out])
        .exclude(state=Finding.State.OPEN)
        .values_list("key", "urgency")
    )
    return [f | {"urgency": closed.get(f["key"], f["urgency"])} for f in out]


# --- For the traveller's own eyes ---------------------------------------------------


def remarks(user, found) -> dict[int, dict]:
    """{id of a to-do: what their record adds to it}, for the pages of the
    traveller themself. Never for a tool, an email or anyone else."""
    ours = [
        f
        for f in found
        if f.user_id == user.pk
        and f.source == Finding.Source.RULES
        and f.key.startswith((TRIP, REMINDER))
    ]
    if not ours or not _on(user):
        return {}
    today = timezone.localdate()
    coming, rules = _coming(user, today)
    doses = vaccines.doses(user)
    trips = {f"{TRIP}{v.stays[0].code}": v for v in coming}
    due = {r.key: r for r in reminders(user, today, coming, rules)}
    out = {}
    for f in ours:
        if visit := trips.get(f.key):
            # A vaccine that is required for some and recommended for the
            # rest is one line of their record: the required one's, which comes first.
            rows = {}
            for n in needs(visit, rules.get(visit.country)):
                if n.applies != NOT_NEEDED and n.label not in rows:
                    state, says = n.met(doses)
                    rows[n.label] = {"name": n.label, "state": state, "says": says}
            out[f.pk] = {"health": list(rows.values())}
        elif reminder := due.get(f.key):
            v = reminder.vaccine
            out[f.pk] = {"title": f"{v.label}: {v.says}", "health": []}
            if reminder.visit:
                name = countries.name(reminder.visit.country)
                says = _("needed for your trip to %(country)s") % {"country": name}
                out[f.pk]["health"] = [{"name": v.label, "state": RUNS_OUT, "says": says}]
    return out


def trips(user, today: date | None = None) -> list[dict]:
    """Every coming trip with what it asks for, for the page and the connector
    tool, the one under way too. A country nobody has looked up says so, and
    one that was looked for in vain says when."""
    today = today or timezone.localdate()
    coming, rules = _coming(user, today, under_way=True)
    tried = vaccine_rules.tried([v.country for v in coming], user)
    failed = vaccine_rules.failed([v.country for v in coming], user)
    doses, out = vaccines.doses(user), []
    for visit in coming:
        found = rules.get(visit.country)
        every = needs(visit, found)
        if visit.again and not every:
            continue
        rows = []
        for n in every:
            state, says = ("", "") if n.applies == NOT_NEEDED else n.met(doses)
            rows.append(
                {
                    "name": n.label,
                    "required": n.required,
                    "applies": n.applies,
                    "why": n.why,
                    "state": state,
                    "says": says,
                    "sources": n.rule["sources"],
                }
            )
        out.append(
            {
                "visit": visit,
                "country": countries.name(visit.country),
                "dates": format_dates(visit.start, visit.end),
                "needs": rows,
                "sources": found.sources if found else [],
                "checked": found.checked_at if found else None,
                "tried": None if found else tried.get(visit.country),
                # The last look-up broke off: research tries again by itself.
                "failed": None if found else failed.get(visit.country),
                "note": found.note if found else "",
                "incomplete": bool(found) and vaccine_rules.may_be_incomplete(found.rules),
                "under_way": visit.start < today,
            }
        )
    return out


def as_data(user) -> list[dict]:
    return [
        {
            "country": t["country"],
            "start": t["visit"].start,
            "end": t["visit"].end,
            "under_way": t["under_way"],
            "looked_up": t["checked"] is not None,
            # Looked for on that day, and no official source was found.
            "nothing_found_on": t["tried"],
            "lookup_failed_on": t["failed"],
            # A required vaccine and nothing recommended beside the routine ones.
            "list_may_be_incomplete": t["incomplete"],
            "also_advised": t["note"],
            "checked_on": timezone.localdate(t["checked"]) if t["checked"] else None,
            "vaccines": [
                {
                    "name": n["name"],
                    "level": "required" if n["required"] else "recommended",
                    "applies": n["applies"],
                    "why": n["why"],
                    "your_record": n["state"] or None,
                    "says": n["says"],
                    "sources": n["sources"],
                }
                for n in t["needs"]
            ],
            "sources": t["sources"],
        }
        for t in trips(user)
    ]


def quiet(f: Finding) -> Finding:
    """A health to-do as it goes into an email or a notification, which others
    may see: that there is one, and not what about."""
    if f.kind != Finding.Kind.HEALTH or not vaccines.is_on():
        return f
    f = copy.copy(f)
    f.title, f.detail, f.sources = _("A health to-do is due"), _("Open your list to see it."), []
    f.stay = f.trip = None
    return f

"""The visas a traveller holds, for themself and their contacts, and the days
they have left. Theirs alone.

The visas are sealed (travel/sealing.py) and only their owner reads them: no
follower at any level, no trip or pot, no shared page, no calendar feed, no
contact with an account, not Vee, and not the research agent. A connected app
gets to them only with a permission of its own that the owner ticks.

It is off until the server has the key, and the site can switch it off
(settings.VISAS_ENABLED). Never a passport, visa or application number, and no files.

The days left stand on what the app has held all along (travel/visa.py): a last
legal day typed from a stamp beats everything here."""

from dataclasses import dataclass
from dataclasses import field as default
from datetime import date, timedelta

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import countries, plug, sealing, visa
from .dates import format_dates, short_date
from .services import ServiceError

SCOPE = "visas"
SCHENGEN = "schengen"
RESIDENCE, WORK = "residence", "work"
TYPES = {
    "tourist": _l("Tourist"),
    "business": _l("Business"),
    WORK: _l("Work"),
    RESIDENCE: _l("Residence"),
    "transit": _l("Transit"),
    "eta": _l("Electronic travel authorisation"),
    "other": _l("Other"),
}
ENTRIES = {
    "single": _l("One entry"),
    "double": _l("Two entries"),
    "multiple": _l("Several entries"),
}
MOST = 100  # visas a person can keep
SOON = 60  # days before it ends from which that is said
NOTE = 120

VALID, ENDING, COMING, EXPIRED = "valid", "ending", "coming", "expired"


class HeldVisaError(ServiceError):
    """Something the traveller can put right. `errors` is by field."""


def is_on() -> bool:
    return settings.VISAS_ENABLED and sealing.is_on()


def readable() -> bool:
    """Whether the key the server has now opens what is stored."""
    from .models import SealMark

    return sealing.fits(SealMark)


def country_codes() -> list[str]:
    """Countries as they are on a passport, by name: the UK once."""
    return sorted((c for c in countries.ALL if countries.iso(c) == c), key=countries.sort_key)


def where(visit) -> str:
    """Where a visit is, as a heading."""
    return area_name(visit.zone) if visit.zone == SCHENGEN else visit.where


def area_name(area: str) -> str:
    return _("Schengen area") if area == SCHENGEN else countries.name(area)


@dataclass
class Held:
    code: str
    person: object
    area: str  # a country, or "schengen"
    type: str
    passport: str  # the country it is of, or ""
    start: date
    end: date
    entries: str
    days: int | None  # allowed for each visit
    note: str

    @property
    def label(self) -> str:
        return f"{area_name(self.area)} · {TYPES[self.type]}"

    @property
    def long_stay(self) -> bool:
        """One to live or work there: a general rule for visitors isn't theirs."""
        return self.type in (RESIDENCE, WORK) and self.area != SCHENGEN

    def state(self, today: date) -> str:
        if self.end < today:
            return EXPIRED
        if self.start > today:
            return COMING
        return ENDING if (self.end - today).days <= SOON else VALID

    def is_for(self, visit) -> bool:
        """Whether it is for everywhere this visit goes, whatever its dates."""
        if self.person.pk != visit.person.pk:
            return False
        return self.area == visit.zone or visit.countries == {self.area}

    def last_day(self, start: date) -> date:
        """The last day it allows on a visit that begins on `start`."""
        return min(self.end, start + timedelta(self.days - 1)) if self.days else self.end


def _held(row) -> Held:
    d = row.data
    return Held(
        code=row.code,
        person=row.person,
        area=d["area"],
        type=d["type"] if d["type"] in TYPES else "other",
        passport=d.get("passport", ""),
        start=date.fromisoformat(d["start"]),
        end=date.fromisoformat(d["end"]),
        entries=d["entries"],
        days=d.get("days"),
        note=d.get("note", ""),
    )


def _rows(user):
    from .models_visas import HeldVisa

    return HeldVisa.objects.filter(owner=user).select_related("person")


def record(user, today: date | None = None) -> list[Held]:
    """Every visa: the valid ones first, then those still to begin, then the
    expired, the latest of those first."""
    today = today or timezone.localdate()
    order = [VALID, ENDING, COMING, EXPIRED]

    def place(v):
        n = max(order.index(v.state(today)), 1)
        days = v.end.toordinal()
        return (n, -days if n == 3 else v.start.toordinal() if n == 2 else days, v.code)

    return sorted((_held(r) for r in _rows(user)), key=place)


def _row(user, code: str):
    row = _rows(user).filter(code=code or "-").first()
    if row is None:
        raise HeldVisaError(_("That visa isn't on your list."))
    return row


def get(user, code: str) -> Held:
    return _held(_row(user, code))


# --- Saving -------------------------------------------------------------------


def _day(value, field: str, problems: dict) -> date | None:
    if isinstance(value, date):
        return value
    if value in (None, ""):
        problems[field] = [_("Give this date, from the visa.")]
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        problems[field] = [_("Write the date as year-month-day, like 2027-03-01.")]
        return None


def save(user, given: dict, code: str = "") -> Held:
    """Add a visa, or change the one with this code. `given` has any of person
    (an id; the user when left out), area, type, passport, start, end, entries,
    days and note; what it leaves out stays as it is."""
    from .models import SealMark
    from .models_visas import HeldVisa

    sealing.leave_mark(SealMark)
    row = _row(user, code) if code else None
    held = dict(row.data) if row else {}
    new = {"type": "tourist", "entries": "multiple", **held, **given}
    problems: dict[str, list] = {}
    person = row.person if row else user.person
    if "person" in given:
        try:
            person = visa.traveller(user, given["person"])
        except visa.VisaError as exc:
            problems["person"] = [str(exc)]
    codes = set(country_codes())
    area = str(new.get("area") or "").strip()
    area = area.lower() if area.lower() == SCHENGEN else area.upper()
    if area not in codes | {SCHENGEN}:
        problems["area"] = [_("Pick the country or area it is for.")]
    passport = str(new.get("passport") or "").strip().upper()
    if passport and passport not in codes:
        problems["passport"] = [_("Pick the country of the passport.")]
    for field, choices in (("type", TYPES), ("entries", ENTRIES)):
        if new.get(field) not in choices:
            problems[field] = [_("Pick one from the list.")]
    start, end = _day(new.get("start"), "start", problems), _day(new.get("end"), "end", problems)
    if start and end and end < start:
        problems["end"] = [_("That is before it begins.")]
    days = new.get("days")
    if days in (None, ""):
        days = None
    elif isinstance(days, bool) or not str(days).isdigit() or not 1 <= int(days) <= 3650:
        problems["days"] = [_("A whole number of days.")]
    else:
        days = int(days)
    note = " ".join(str(new.get("note") or "").split())
    if len(note) > NOTE:
        problems["note"] = [_("Keep this under %(n)s characters.") % {"n": NOTE}]
    else:
        try:
            note = visa._no_numbers(note)
        except visa.VisaError:
            problems["note"] = [_("Leave passport, visa and application numbers out.")]
    if problems:
        raise HeldVisaError(" ".join(p for ps in problems.values() for p in ps), problems)
    if row is None and HeldVisa.objects.filter(owner=user).count() >= MOST:
        raise HeldVisaError(_("Your list is full. Take out one that has expired."))
    row = row or HeldVisa(owner=user)
    row.person = person
    row.data = {
        "area": area,
        "type": new["type"],
        "passport": passport,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "entries": new["entries"],
        "days": days,
        "note": note,
    }
    row.save()
    return _held(row)


def remove(user, code: str) -> None:
    _row(user, code).delete()


# --- Days left ------------------------------------------------------------------


def last_by_rule(present: dict, rule, start: date) -> date | None:
    """The last day a visit that begins on `start` could run to, staying every
    day, before the rule's limit is passed. None when it is passed already."""
    used = {d for d in present if d < start}
    for n in range(rule.window + 1):
        used.add(start + timedelta(n))
        if visa.used_on(used, start + timedelta(n), rule) > rule.limit:
            return start + timedelta(n - 1) if n else None
    return None


def visa_for(visas, visit) -> Held | None:
    """The one that carries this visit furthest, of those valid when it begins."""
    fit = [v for v in visas if v.is_for(visit) and v.start <= visit.start <= v.end]
    return max(fit, key=lambda v: v.last_day(visit.start), default=None)


ENTERED, BY_VISA, BY_RULE = "entered", "visa", "rule"
# The general rule for visitors is theirs only if they may enter without a visa.
NOT_LOOKED_UP, NO_VISA = "not_looked_up", "no_visa"


@dataclass
class Limit:
    """How far one coming or present visit may run, by what is known of it."""

    visit: object
    basis: str
    last: date | None  # the last legal day; None: over before it begins
    allowed: int | None = None
    used: int | None = None
    yours: bool = True  # the user's own visit, not a contact's

    @property
    def known(self) -> bool:
        """Whether there is a limit at all: not where nobody knows that this
        passport may go there without a visa."""
        return self.basis not in (NOT_LOOKED_UP, NO_VISA)

    @property
    def spare(self) -> int | None:
        """Days between the end of the plan and the last legal day."""
        return (self.last - self.visit.end).days if self.last and self.known else None

    @property
    def over(self) -> bool:
        return self.known and (self.last is None or self.spare < 0)

    @property
    def says(self) -> str:
        values = {"used": self.used, "allowed": self.allowed}
        if self.basis == ENTERED:
            return _("As you entered it from the stamp or visa")
        if self.basis == NOT_LOOKED_UP:
            if self.yours:
                return _("Only if you may enter without a visa. Not checked for your passport.")
            return _("Only if they may enter without a visa. Not checked for their passport.")
        if self.basis == NO_VISA:
            return _("This passport needs a visa, and none that is valid is on your list.")
        if self.basis == BY_VISA:
            if self.allowed is None:
                return _("The day the visa ends")
            return _("%(used)s of the %(allowed)s days the visa allows") % values
        return _("%(used)s of %(allowed)s days used by the end of this stay") % values


@dataclass
class Days:
    """One traveller: the limits known for them, and what isn't."""

    person: object
    limits: list
    free: bool  # free to stay anywhere in Schengen, and going there
    no_passport: bool  # nothing can be checked: no nationality entered
    unchecked: list  # visits abroad with no limit known
    no_days: list = default(default_factory=list)  # looked up, and the source gives no days
    # Looked up, and the source gives days a visit: [(visit, days)]. Said as that,
    # since nothing here counts them down.
    by_source: list = default(default_factory=list)


def rule_limit(user, visit, stays, visas, rule) -> Limit:
    """How far a visit may run by a general rule for visitors."""
    covered = []
    for v in visa.visits(visit.person, stays):
        # Days lived there on a residence or work visa aren't a visitor's days.
        own = visa_for(visas, v)
        if (own and own.long_stay) or visa.permit_for(user, v):
            covered += v.stays
    present = visa.days_in(stays, rule, covered)
    used = visa.count(present, rule, visit.start)["used"]
    return Limit(visit, BY_RULE, last_by_rule(present, rule, visit.start), rule.limit, used)


def _without_visa(user, visit) -> str:
    """Whether this traveller may go there with no visa: "" if a passport of
    theirs may, else why the general rule can't be taken as theirs."""
    from . import visa_rules  # it stands on this module

    passports = visa.nationalities(user, visit.person)
    if any(visa_rules.free_to_go(visit.country, p) for p in passports):
        return ""
    rules = visa_rules.held([visa_rules.pair(visit.country, p) for p in passports], user)
    kinds = [row.rule["kind"] for row in rules.values()]
    # A travel authorisation is not a visa: the visitor's count is theirs too.
    if {visa_rules.FREE, visa_rules.ETA} & set(kinds):
        return ""
    return NO_VISA if len(kinds) == len(passports) else NOT_LOOKED_UP


def _limit(user, visit, stays, visas, today, now) -> Limit | dict:
    pos = visa.position(user, visit, today, now, stays)
    if pos["status"] == visa.ENTERED:
        return Limit(visit, ENTERED, pos["permit"].last_day)
    if pos["status"] == visa.NOT_NEEDED or pos["reason"] == "no_country":
        return pos
    held, limits = visa_for(visas, visit), []
    if held:
        last = held.last_day(visit.start)
        # Where the visa itself ends first, that is what decides, not its days.
        days = held.days if last < held.end else None
        limits.append(Limit(visit, BY_VISA, last, days, visit.days if days else None))
    if pos["status"] == visa.GENERAL and not (held and held.long_stay):
        if not held and (why := _without_visa(user, visit)):
            # Nothing says they may be there at all: no day, and none to spare.
            return Limit(visit, why, None, yours=visit.person.user_id == user.pk)
        limits.append(rule_limit(user, visit, stays, visas, pos["rule"]))
    # Both hold: whichever ends first.
    return min(limits, key=lambda x: x.last or date.min) if limits else pos


def limit_for(user, visit, now=None) -> Limit | None:
    """The limit of one visit as the Visas page has it, for the stay's own page."""
    if not (is_on() and readable()):
        return None
    stays = list(visa.stays_of(user, visit.person))
    mine = [v for r in _rows(user) if (v := _held(r)).person.pk == visit.person.pk]
    found = _limit(user, visit, stays, mine, None, now)
    return found if isinstance(found, Limit) else None


def _looked_up(user, visit) -> tuple[bool, int]:
    """(Is there a stored rule for one of their passports, the most days a
    visit that one of them gives.) With a rule the visit was checked, and with
    no days what is missing is the number in the source."""
    from . import visa_rules

    passports = visa.nationalities(user, visit.person)
    rules = visa_rules.held([visa_rules.pair(visit.country, p) for p in passports], user)
    return bool(rules), max((row.rule.get("days") or 0 for row in rules.values()), default=0)


def days_left(user, today: date | None = None, now=None) -> list[Days]:
    """Every traveller with a visit abroad now or coming, the user first."""
    out, every = [], [_held(r) for r in _rows(user)]
    for who in visa.travellers(user):
        stays = list(visa.stays_of(user, who))
        mine = [v for v in every if v.person.pk == who.pk]
        row = Days(who, [], False, False, [])
        for visit in visa.visits(who, stays):
            day = today or visa.today_at(visit.stays[0].place, now)
            if visit.end < day:
                continue
            found = _limit(user, visit, stays, mine, today, now)
            if isinstance(found, Limit):
                row.limits.append(found)
            elif found["status"] == visa.NOT_NEEDED:
                row.free |= visit.zone == SCHENGEN
            elif found["reason"] == "no_nationality":
                row.no_passport = True
            elif found["reason"] != "no_country" and visit.zone not in map(
                visa.zone, visa._home_countries(user, visit)
            ):
                looked, days = _looked_up(user, visit)
                if days:
                    row.by_source.append((visit, days))
                else:
                    (row.no_days if looked else row.unchecked).append(visit)
        if any((row.limits, row.free, row.unchecked, row.no_days, row.by_source, row.no_passport)):
            out.append(row)
    return out


# --- As data --------------------------------------------------------------------


def visa_data(user, v: Held, today: date | None = None) -> dict:
    return {
        "code": v.code,
        "person_id": v.person.pk,
        "name": v.person.name,
        "you": v.person.user_id == user.pk,
        "area": v.area,
        "area_name": area_name(v.area),
        "type": v.type,
        "passport": v.passport or None,
        "valid_from": v.start.isoformat(),
        "valid_until": v.end.isoformat(),
        "entries": v.entries,
        "days_per_visit": v.days,
        "note": v.note,
        "state": v.state(today or timezone.localdate()),
    }


def days_data(user, row: Days) -> dict:
    return {
        "person_id": row.person.pk,
        "name": row.person.name,
        "you": row.person.user_id == user.pk,
        "limits": [
            {
                "where": x.visit.where,
                "from": x.visit.start.isoformat(),
                "to": x.visit.end.isoformat(),
                "basis": x.basis,
                "limit_known": x.known,
                "says": x.says,
                "last_legal_day": x.last.isoformat() if x.last else None,
                "days_allowed": x.allowed,
                "days_used": x.used,
                "days_to_spare": x.spare,
                "over": x.over,
            }
            for x in row.limits
        ],
        "free_to_stay_in_schengen": row.free,
        "nationality_missing": row.no_passport,
        "not_checked": [
            {"where": v.where, "from": v.start.isoformat(), "to": v.end.isoformat()}
            for v in row.unchecked
        ],
        # Looked up, and the source gives no number of days.
        "days_not_in_source": [
            {"where": v.where, "from": v.start.isoformat(), "to": v.end.isoformat()}
            for v in row.no_days
        ],
        # Looked up: what the source allows a visit. Not counted down here.
        "days_a_visit_in_source": [
            {"where": v.where, "from": v.start.isoformat(), "to": v.end.isoformat(), "days": days}
            for v, days in row.by_source
        ],
    }


def visa_row(user, v: Held, today: date) -> dict:
    """One visa as the page shows it."""
    state, facts = v.state(today), [str(TYPES[v.type]), str(ENTRIES[v.entries])]
    if v.days:
        facts.append(_("up to %(n)s days a visit") % {"n": v.days})
    if v.passport:
        facts.append(_("passport of %(country)s") % {"country": countries.name(v.passport)})
    day = short_date(v.start if state == COMING else v.end)
    says = {
        VALID: _("Valid until %(day)s"),
        ENDING: _("Ends on %(day)s"),
        COMING: _("Begins on %(day)s"),
        EXPIRED: _("Expired on %(day)s"),
    }[state] % {"day": day}
    return {
        "code": v.code,
        "who": "" if v.person.user_id == user.pk else v.person.name,
        "area": area_name(v.area),
        "state": state,
        "says": says,
        "dates": format_dates(v.start, v.end),
        "facts": facts,
        "note": v.note,
    }


def export_for(user) -> list | dict:
    """For the account download, whether or not the feature is on now."""
    if not _rows(user).exists():
        return []
    if not readable():
        return {"unreadable": "Kept, but sealed with a key the server doesn't have now."}
    return [visa_data(user, v) for v in record(user)]


def register() -> None:
    def tools():
        from .mcp_held_visas import TOOLS

        return TOOLS

    plug.add(
        plug.Part(
            key="visas",
            about="Visas",
            label=_l("Visas"),
            ready=is_on,
            everyone=True,
            export=lambda user: {},  # in travel/account_data.py, with everything else
            scope=SCOPE,
            scope_label=_l("See and change your visas, and those you keep for contacts"),
            tools=tools,
            vee=(
                "This traveller can keep a private list of the visas they hold at "
                "[Visas](/visas/), with the days they have left. You can't see that list, or "
                "whether anything is on it. If they ask about a visa they hold, say so in one "
                "line with that link, and never guess or note one down anywhere else."
            ),
        )
    )

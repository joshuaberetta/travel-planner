"""Travel vaccinations: the traveller's own record, theirs alone.

This is health data. It is sealed (travel/sealing.py) and only its owner reads
it: no follower at any level, no trip or pot, no shared page, no calendar feed,
not Vee, and not the research agent. A connected app gets to it only with a
permission of its own that the owner ticks.

It is off until the server has the key, and the site can switch it off
(settings.VACCINATIONS_ENABLED). It is never kept unsealed instead.

What is typed is what is kept: a date for the next dose comes from the
traveller's card or clinic, and the app never fills one in or suggests one."""

import re
from dataclasses import dataclass
from datetime import date

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import plug, sealing
from .dates import short_date
from .services import ServiceError

SCOPE = "vaccinations"
OTHER = "other"
VACCINES = {
    "yellow_fever": _l("Yellow fever"),
    "typhoid": _l("Typhoid"),
    "hepatitis_a": _l("Hepatitis A"),
    "hepatitis_b": _l("Hepatitis B"),
    "hepatitis_ab": _l("Hepatitis A and B, combined"),
    "rabies": _l("Rabies"),
    "japanese_encephalitis": _l("Japanese encephalitis"),
    "tick_encephalitis": _l("Tick-borne encephalitis"),
    "meningitis": _l("Meningococcal meningitis (ACWY)"),
    "cholera": _l("Cholera"),
    "polio": _l("Polio"),
    "tetanus": _l("Tetanus and diphtheria"),
    "measles": _l("Measles, mumps and rubella"),
    "chickenpox": _l("Chickenpox"),
    "flu": _l("Flu"),
    "covid": _l("COVID-19"),
    "dengue": _l("Dengue"),
    "chikungunya": _l("Chikungunya"),
}
# One dose that counts for several.
COVERS = {"hepatitis_ab": {"hepatitis_a", "hepatitis_b"}}
MOST = 200  # doses a person can keep
SOON = 60  # days before a date from which it is said to be coming up
NUMBER = re.compile(r"[A-Za-z0-9-]{6,}")
DAY = re.compile(r"\b\d{4}([-./])\d\d?\1\d\d?\b|\b\d\d?([-./])\d\d?\2\d{4}\b")
YEAR = re.compile(r"\b(?:19|20)\d\d\b")
SPACED = re.compile(r"\d(?:[ .\-/]{0,2}\d)+")  # digits with spaces, dots or dashes between
WHO = "https://www.who.int/travel-advice"


def has_number(text: str) -> bool:
    """Whether this holds what is shaped like a certificate or ID number: five
    digits in one word, or six in a row however they are spaced. A date isn't one."""
    text = DAY.sub(" ", text or "")
    if any(sum(c.isdigit() for c in w) >= 5 for w in NUMBER.findall(text)):
        return True
    runs = SPACED.findall(YEAR.sub(" , ", text))
    return any(sum(c.isdigit() for c in run) >= 6 for run in runs)


DUE, COMING, UP_TO_DATE, NO_END, UNFINISHED = "due", "soon", "ok", "no_end", "unfinished"


class VaccineError(ServiceError):
    """Something the traveller can put right. `errors` is by field."""


def is_on() -> bool:
    return settings.VACCINATIONS_ENABLED and sealing.is_on()


def readable() -> bool:
    """Whether the key the server has now opens what is stored."""
    from .models_vaccines import SealMark

    return sealing.fits(SealMark)


def label(key: str, name: str = "") -> str:
    return name if key == OTHER else str(VACCINES[key])


@dataclass
class Dose:
    code: str
    vaccine: str
    name: str  # as typed, for one that isn't on the list
    date: date
    dose: int | None
    of: int | None
    until: date | None
    note: str
    certificate: bool
    rev: int = 0  # goes up when `until` changes, so that its reminder is a new one

    @property
    def label(self) -> str:
        return label(self.vaccine, self.name)

    @property
    def finished(self) -> bool:
        return not (self.of and (self.dose or 0) < self.of)

    @property
    def group(self) -> str:
        return f"{OTHER}:{self.name.casefold()}" if self.vaccine == OTHER else self.vaccine

    def covers(self, vaccine: str) -> bool:
        return vaccine == self.vaccine or vaccine in COVERS.get(self.vaccine, ())


def _dose(row) -> Dose:
    d = row.data
    return Dose(
        code=row.code,
        vaccine=d["vaccine"] if d["vaccine"] in VACCINES else OTHER,
        name=d.get("name") or ("" if d["vaccine"] in VACCINES else d["vaccine"]),
        date=date.fromisoformat(d["date"]),
        dose=d.get("dose"),
        of=d.get("of"),
        until=date.fromisoformat(d["until"]) if d.get("until") else None,
        note=d.get("note", ""),
        certificate=bool(d.get("certificate")),
        rev=d.get("rev", 0),
    )


def doses(user) -> list[Dose]:
    """Theirs, the newest first."""
    from .models_vaccines import VaccineDose

    rows = [_dose(r) for r in VaccineDose.objects.filter(owner=user)]
    return sorted(rows, key=lambda d: (d.date, d.dose or 0, d.code), reverse=True)


def _row(user, code: str):
    from .models_vaccines import VaccineDose

    row = VaccineDose.objects.filter(owner=user, code=code or "-").first()
    if row is None:
        raise VaccineError(_("That dose isn't on your list."))
    return row


def get(user, code: str) -> Dose:
    return _dose(_row(user, code))


# --- Saving -------------------------------------------------------------------


def _day(value, field: str, problems: dict) -> date | None:
    if value in (None, "") or isinstance(value, date):
        return value or None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        problems[field] = [_("Write the date as year-month-day, like 2027-03-01.")]
        return None


def _count(value, field: str, problems: dict) -> int | None:
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not str(value).isdigit() or not 1 <= int(value) <= 20:
        problems[field] = [_("A whole number from 1 to 20.")]
        return None
    return int(value)


def save(user, given: dict, code: str = "") -> Dose:
    """Add a dose, or change the one with this code. `given` has any of the
    fields of a Dose; what it leaves out stays as it is."""
    from .models_vaccines import SealMark, VaccineDose

    sealing.leave_mark(SealMark)
    row = _row(user, code) if code else None
    held = dict(row.data) if row else {}
    new = {**held, **{k: v for k, v in given.items() if v is not None or k in held}}
    problems: dict[str, list] = {}
    vaccine = str(new.get("vaccine") or "").strip()
    name = " ".join(str(new.get("name") or "").split())
    if vaccine not in {*VACCINES, OTHER}:
        problems["vaccine"] = [_("Pick a vaccine from the list, or “Another one”.")]
    elif vaccine == OTHER and not name:
        problems["name"] = [_("Write which vaccine it was.")]
    elif len(name) > 80:
        problems["name"] = [_("Keep this under 80 characters.")]
    elif vaccine == OTHER and has_number(name):
        problems["name"] = [_("Leave certificate and ID numbers out: they aren't needed here.")]
    on = _day(new.get("date"), "date", problems)
    if on is None:
        problems.setdefault("date", [_("Give the date of this dose, from your card.")])
    elif on > timezone.localdate() or on.year < 1900:
        problems["date"] = [_("Check this date: it can't be in the future.")]
    dose, of = _count(new.get("dose"), "dose", problems), _count(new.get("of"), "of", problems)
    if of and not dose and "dose" not in problems:
        problems["dose"] = [_("Say which dose this one was.")]
    elif of and dose and dose > of:
        problems["of"] = [_("There can't be fewer doses than this one.")]
    until = _day(new.get("until"), "until", problems)
    if until and on and until <= on:
        problems["until"] = [_("That is not after the dose itself.")]
    note = str(new.get("note") or "").strip()
    if len(note) > 300:
        problems["note"] = [_("Keep this under 300 characters.")]
    elif has_number(note):
        problems["note"] = [_("Leave certificate and ID numbers out: they aren't needed here.")]
    if problems:
        raise VaccineError(" ".join(p for ps in problems.values() for p in ps), problems)
    if row is None and VaccineDose.objects.filter(owner=user).count() >= MOST:
        raise VaccineError(_("Your list is full. Take out a dose you no longer need."))
    until_text = until.isoformat() if until else ""
    data = {
        "vaccine": vaccine,
        "name": name if vaccine == OTHER else "",
        "date": on.isoformat(),
        "dose": dose,
        "of": of,
        "until": until_text,
        "note": note,
        "certificate": bool(new.get("certificate")),
        "rev": held.get("rev", 0) + (bool(held) and held.get("until", "") != until_text),
    }
    row = row or VaccineDose(owner=user)
    row.data = data
    row.save()
    _changed(user)
    return _dose(row)


def remove(user, code: str) -> None:
    _row(user, code).delete()
    _changed(user)


def _changed(user) -> None:
    """Reminders follow the record, not the next daily run."""
    from . import agent_rules

    if is_on():
        agent_rules.sync(user)


# --- Each vaccine once ----------------------------------------------------------


@dataclass
class Vaccine:
    """One vaccine with its doses, the newest first, and where it stands."""

    doses: list[Dose]
    today: date

    @property
    def last(self) -> Dose:
        return self.doses[0]

    @property
    def label(self) -> str:
        return self.last.label

    @property
    def state(self) -> str:
        last = self.last
        if last.until and last.until <= self.today:
            return DUE
        if last.until and (last.until - self.today).days <= SOON:
            return COMING
        if not last.finished:
            return UNFINISHED
        return UP_TO_DATE if last.until else NO_END

    @property
    def says(self) -> str:
        last = self.last
        if last.until:
            values = {"day": short_date(last.until)}
            if self.state == DUE:
                return (
                    _("Booster or renewal was due on %(day)s")
                    if last.finished
                    else _("Next dose was due on %(day)s")
                ) % values
            if not last.finished:
                return _("Next dose due on %(day)s") % values
            if self.state == COMING:
                return _("Booster or renewal due on %(day)s") % values
            return _("Up to date until %(day)s") % values
        if not last.finished:
            return _("Dose %(dose)s of %(of)s, no date for the next one") % {
                "dose": last.dose,
                "of": last.of,
            }
        return _("No end date")


def record(user, today: date | None = None) -> list[Vaccine]:
    """Each vaccine once: what needs doing first, then by name."""
    today = today or timezone.localdate()
    groups: dict[str, list[Dose]] = {}
    for dose in doses(user):
        groups.setdefault(dose.group, []).append(dose)
    order = [DUE, COMING, UNFINISHED, UP_TO_DATE, NO_END]
    out = [Vaccine(ds, today) for ds in groups.values()]
    return sorted(out, key=lambda v: (min(order.index(v.state), 3), v.label.casefold()))


def dose_data(d: Dose) -> dict:
    return {
        "code": d.code,
        "vaccine": d.vaccine,
        "name": d.label,
        "date": d.date.isoformat(),
        "dose": d.dose,
        "of": d.of,
        "valid_until_or_next_due": d.until.isoformat() if d.until else None,
        "note": d.note,
        "has_certificate": d.certificate,
    }


def as_data(v: Vaccine) -> dict:
    return {
        "vaccine": v.last.vaccine,
        "name": v.label,
        "state": v.state,
        "says": v.says,
        "doses": [dose_data(d) for d in v.doses],
    }


def export_for(user) -> list | dict:
    """For the account download, whether or not the feature is on now."""
    from .models_vaccines import VaccineDose

    if not VaccineDose.objects.filter(owner=user).exists():
        return []
    if not readable():
        return {"unreadable": "Kept, but sealed with a key the server doesn't have now."}
    return [dose_data(d) for d in doses(user)]


def register() -> None:
    def tools():
        from .mcp_vaccines import TOOLS

        return TOOLS

    plug.add(
        plug.Part(
            key="vaccinations",
            about="Vaccinations",
            label=_l("Vaccinations"),
            ready=is_on,
            everyone=True,
            export=lambda user: {},  # in travel/account_data.py, with everything else
            scope=SCOPE,
            scope_label=_l("See and change your vaccinations"),
            tools=tools,
            vee=(
                "This traveller can keep a private list of their vaccinations at "
                "[Vaccinations](/vaccinations/). You can't see it, or whether anything is on it. "
                "If they ask about their own vaccinations or boosters, say so in one line with "
                "that link, never guess, and don't note one down anywhere else. What someone "
                "should take is for a travel clinic to say."
            ),
        )
    )

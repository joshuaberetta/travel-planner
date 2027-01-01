"""Stay limits: how long each traveller may stay, and the warnings before
they run out.

The last legal day a person typed in from their stamp or visa always wins.
Without one, a general rule is used only where we hold one with an official
source (see RULES); everything else is "not checked", never "fine".

A traveller is the user or one of their contacts. Someone with an account of
their own keeps their passport details to themselves and gets their own
checks. Nothing here is shown to followers or on shared pages.

Days are counted in the place's own calendar: "today" is the date there, and
a booking leaves on its local departure date.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from functools import lru_cache
from math import cos, radians
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from . import billing, countries, numbers
from .dates import short_date
from .models import Booking, Finding, KnownPlace, Person, Status, Stay, StayPermit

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


@dataclass(frozen=True)
class Rule:
    """A general rule: at most `limit` days in any `window` days in `zone`,
    entry and exit days both counted. It needs an official source, and
    `checked` is the day someone last read that source for us: None means
    nobody has, and the wording says so."""

    key: str
    zone: str
    name: str
    countries: frozenset
    exempt: frozenset
    limit: int
    window: int
    source: dict
    checked: date | None = None


RULES = (
    Rule(
        key="schengen-90-180",
        zone="schengen",
        name="Schengen area",
        countries=SCHENGEN,
        exempt=FREE_MOVEMENT,
        limit=90,
        window=180,
        source={
            "title": "Schengen Borders Code, Article 6 (EUR-Lex)",
            "url": "https://eur-lex.europa.eu/eli/reg/2016/399/oj",
        },
    ),
)
BY_ZONE = {rule.zone: rule for rule in RULES}
WARN_BEFORE = 10  # days short of a rule's limit at which it is first raised
REMIND = (30, 14, 3)  # days before the last legal day
LONG_VISIT = 15  # days from which an unchecked visit goes on the to-do list
LONGER_VISIT = 90  # and from which it is marked "do soon"
TRANSPORT = (Booking.Kind.FLIGHT, Booking.Kind.TRAIN, Booking.Kind.BUS, Booking.Kind.FERRY)
ENTRY_FROM = 90  # days before a visit from which "check whether you need a visa" shows
ENTRY_SOON = 45  # and from which it is marked "do soon"
ONWARD_WITHIN = 14  # days after a visit in which a booking still counts as leaving it

ENTERED, GENERAL, NOT_NEEDED, NOT_CHECKED = "entered", "general_rule", "not_needed", "not_checked"


class VisaError(ValueError):
    pass


# --- Places and their calendars ----------------------------------------------


@lru_cache(maxsize=1)
def _zones() -> dict[str, list[tuple[float, float, str]]]:
    """Country code -> [(lat, lng, zone name)], from the system's zone table."""
    out: dict[str, list] = {}
    for path in ("/usr/share/zoneinfo/zone1970.tab", "/usr/share/zoneinfo/zone.tab"):
        try:
            with open(path, encoding="utf-8") as table:
                lines = table.read().splitlines()
        except OSError:
            continue
        for line in lines:
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            found = (
                re.fullmatch(r"([+-]\d{4,6})([+-]\d{5,7})", parts[1]) if len(parts) > 2 else None
            )
            if not found:
                continue
            lat, lng = (_degrees(text, n) for text, n in zip(found.groups(), (2, 3), strict=True))
            for code in parts[0].split(","):
                out.setdefault(code, []).append((lat, lng, parts[2]))
        if out:
            break
    return out


def _degrees(text: str, whole: int) -> float:
    sign, digits = (-1 if text[0] == "-" else 1), text[1:]
    value = int(digits[:whole]) + int(digits[whole : whole + 2]) / 60
    return sign * value


def zone_of_place(place):
    """The time zone at a place: the nearest of its country's zones, or a
    guess from its longitude where the country is unknown."""
    best = None
    for lat, lng, name in _zones().get(place.country or "", []):
        east = (lng - place.lng + 180) % 360 - 180
        far = (lat - place.lat) ** 2 + (east * cos(radians(place.lat))) ** 2
        if best is None or far < best[0]:
            best = (far, name)
    if best:
        try:
            return ZoneInfo(best[1])
        except (KeyError, ValueError):
            pass
    return dt_timezone(timedelta(hours=round((place.lng or 0) / 15)))


def today_at(place, now: datetime | None = None) -> date:
    return (now or timezone.now()).astimezone(zone_of_place(place)).date()


def zone(country: str) -> str:
    """Where days are counted together: an area with a shared rule, or the country."""
    for rule in RULES:
        if country in rule.countries:
            return rule.zone
    return country


def zone_name(code: str, country: str) -> str:
    return _("the Schengen area") if code == "schengen" else countries.name(country)


# --- Travellers and their visits ---------------------------------------------


def travellers(user) -> list[Person]:
    """The user, then their contacts. Nobody else's limits are the user's to keep."""
    return [user.person, *Person.objects.filter(owner=user, left=False).order_by("name")]


def traveller(user, pk=None) -> Person:
    if pk in (None, "") or str(pk) == str(user.person.pk):
        return user.person
    found = (
        Person.objects.filter(owner=user, left=False, pk=pk).first() if str(pk).isdigit() else None
    )
    if found is None:
        raise VisaError(_("That isn't you or one of your contacts."))
    return found


def nationalities(user, person) -> list[str]:
    return user.profile.nationality_codes if person.user_id == user.pk else person.nationality_codes


def stays_of(user, person, since: date | None = None):
    """A traveller's stays, ideas aside. A contact's are those the user
    noted for them or put them on: all the user's own to see."""
    qs = Stay.objects.filter(Q(person=person) | Q(companions=person)).exclude(status=Status.IDEA)
    if person.user_id != user.pk:
        qs = qs.filter(Q(person__owner=user) | Q(person=user.person))
    else:
        # Their own, and stays of others they are on that they may see at
        # Details or above: being named on a stay doesn't show it by itself.
        from . import access

        seen = [
            s.pk
            for s in access.with_levels(user, access.visible_stays(user).filter(companions=person))
            if s.level >= access.Level.DETAILS
        ]
        qs = qs.filter(Q(person=person) | Q(pk__in=seen))
    if since:
        qs = qs.filter(end_date__gte=since)
    return qs.distinct().select_related("place").order_by("start_date", "end_date")


@dataclass
class Visit:
    """Stays one after the other in one zone: what a single entry covers."""

    person: Person
    zone: str
    stays: list = field(default_factory=list)

    @property
    def start(self) -> date:
        return self.stays[0].start_date

    @property
    def end(self) -> date:
        return max(s.end_date for s in self.stays)

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def country(self) -> str:
        return self.stays[0].place.country

    @property
    def countries(self) -> set[str]:
        return {s.place.country for s in self.stays}

    @property
    def where(self) -> str:
        return zone_name(self.zone, self.country)

    @property
    def entered_at(self) -> str:
        """Where they cross the border: the area with its first country."""
        if self.zone in BY_ZONE:
            return _("%(area)s (%(country)s)") % {
                "area": self.where,
                "country": countries.name(self.country),
            }
        return self.where


def visits(person, stays) -> list[Visit]:
    """Group stays into visits: the same zone, each starting no later than
    the day after the one before ends. Stays with no country stand alone."""
    out: list[Visit] = []
    for stay in stays:
        area = zone(stay.place.country) if stay.place.country else f"?{stay.pk}"
        last = out[-1] if out else None
        if last and last.zone == area and stay.start_date <= last.end + timedelta(days=1):
            last.stays.append(stay)
        else:
            out.append(Visit(person, area, [stay]))
    return out


def permit_for(user, visit: Visit) -> StayPermit | None:
    return (
        StayPermit.objects.filter(owner=user, person=visit.person, stay__in=visit.stays)
        .order_by("-updated")
        .first()
    )


# --- The last legal day ------------------------------------------------------


def _no_numbers(note: str) -> str:
    """A note is for words ("tourist stamp"). Anything shaped like a document
    number is refused, so one is never stored by accident."""
    note = " ".join((note or "").split())[:120]
    if numbers.has_number(note):
        raise VisaError(_("Leave passport and visa numbers out: only the date is needed."))
    return note


def save_permit(user, stay: Stay, person: Person, last_day, basis="", note="") -> StayPermit | None:
    """Set, change or (with no day) clear a traveller's last legal day for
    the visit this stay is in. A later day is an extension: the old one is
    kept beside it, and the reminders start again from the new one."""
    on_it = stay.person_id == person.pk or stay.companions.filter(pk=person.pk).exists()
    if not on_it or not stays_of(user, person).filter(pk=stay.pk).exists():
        raise VisaError(_("That person isn't on this stay."))
    visit = next(v for v in visits(person, stays_of(user, person)) if stay in v.stays)
    held = StayPermit.objects.filter(owner=user, person=person, stay__in=visit.stays)
    if not last_day:
        held.delete()
        return None
    if last_day < visit.start:
        raise VisaError(_("The last legal day is before the stay begins."))
    if basis and basis not in StayPermit.Basis.values:
        raise VisaError(_("Pick where the date comes from."))
    note = _no_numbers(note)
    permit = held.order_by("-updated").first()
    if permit is None:
        return StayPermit.objects.create(
            owner=user,
            stay=stay,
            person=person,
            last_day=last_day,
            basis=basis or StayPermit.Basis.STAMP,
            note=note,
        )
    held.exclude(pk=permit.pk).delete()
    if last_day > permit.last_day:
        permit.previous_last_day = permit.last_day
        basis = basis or StayPermit.Basis.EXTENSION
    permit.last_day, permit.note = last_day, note
    permit.basis = basis or permit.basis
    permit.save()
    return permit


def onward(user, visit: Visit, until: date | None = None):
    """The traveller's first booked transport on or after the visit's last
    day: how they leave. None when nothing is booked. A booking with nobody
    named on it is the user's own."""
    last = (until or visit.end) + timedelta(days=ONWARD_WITHIN)
    rows = Booking.objects.filter(
        owner=user,
        kind__in=TRANSPORT,
        starts_at__date__gte=visit.end - timedelta(days=1),
        starts_at__date__lte=last + timedelta(days=1),
    ).prefetch_related("people")
    found = None
    for booking in rows:
        named = {p.pk for p in booking.people.all()}
        mine = visit.person.pk in named or (not named and visit.person.user_id == user.pk)
        leaves = booking.local_start.date()
        if mine and visit.end <= leaves <= last and (found is None or leaves < found[1]):
            found = (booking, leaves)
    return found


# --- Counting days under a general rule --------------------------------------


def days_in(stays, rule: Rule, skip=()) -> dict[date, Stay]:
    """Each day present in the rule's zone and the stay it falls in. Entry
    and exit days count; a day in two stays counts once. `skip`: stays under
    a last legal day of their own, which the rule doesn't cover."""
    present: dict[date, Stay] = {}
    for stay in stays:
        if stay.place.country not in rule.countries or stay in skip:
            continue
        for n in range((stay.end_date - stay.start_date).days + 1):
            present.setdefault(stay.start_date + timedelta(days=n), stay)
    return present


def used_on(present, day: date, rule: Rule) -> int:
    """Days used in the window that ends on `day`."""
    first = day - timedelta(days=rule.window - 1)
    return sum(1 for d in present if first <= d <= day)


def count(present, rule: Rule, since: date) -> dict:
    """The worst day from `since` on: how many days used, when, and the
    first day over the limit, if any."""
    worst, worst_day, first_over = 0, None, None
    for day in sorted(d for d in present if d >= since):
        used = used_on(present, day, rule)
        if used > worst:
            worst, worst_day = used, day
        if used > rule.limit and first_over is None:
            first_over = day
    return {"used": worst, "on": worst_day, "first_over": first_over}


# --- Where each traveller stands ---------------------------------------------


def position(user, visit: Visit, today: date | None = None, now=None, all_stays=None) -> dict:
    """One traveller's standing for one visit. `today` fixes the date
    everywhere (tests); otherwise it is the date at the visit's place."""
    place = visit.stays[0].place
    today = today or today_at(place, now)
    held = nationalities(user, visit.person)
    out = {
        "person": visit.person,
        "visit": visit,
        "today": today,
        "status": NOT_CHECKED,
        "reason": "",
        "permit": None,
        "rule": None,
        "count": None,
        "onward": None,
    }
    permit = permit_for(user, visit)
    if permit:
        left = onward(user, visit, max(visit.end, permit.last_day))
        out.update(
            status=ENTERED,
            permit=permit,
            days_left=(permit.last_day - today).days,
            overrun=max(0, (visit.end - permit.last_day).days),
            onward=left,
        )
        return out
    if not visit.country:
        return out | {"reason": "no_country"}
    if not held:
        return out | {"reason": "no_nationality"}
    rule = BY_ZONE.get(visit.zone)
    if visit.country in held or (rule and rule.exempt & set(held)):
        return out | {"status": NOT_NEEDED}
    if rule is None:
        return out | {"reason": "no_rule"}
    stays = all_stays if all_stays is not None else list(stays_of(user, visit.person))
    covered = [s for v in visits(visit.person, stays) if permit_for(user, v) for s in v.stays]
    present = days_in(stays, rule, covered)
    return out | {"status": GENERAL, "rule": rule, "count": count(present, rule, visit.start)}


def positions(user, today: date | None = None, now=None, person=None) -> list[dict]:
    """Every traveller's current and coming visits abroad, soonest first."""
    out = []
    for who in [person] if person else travellers(user):
        stays = list(stays_of(user, who))
        for visit in visits(who, stays):
            day = today or today_at(visit.stays[0].place, now)
            if visit.end >= day:
                out.append(position(user, visit, today, now, stays))
    return sorted(out, key=lambda p: (p["visit"].start, p["person"].pk))


def for_stay(user, stay: Stay, now=None) -> list[dict]:
    """Where each traveller on this stay stands, the user first."""
    out = []
    for who in travellers(user):
        if stay.person_id != who.pk and who not in stay.companions.all():
            continue
        stays = list(stays_of(user, who))
        visit = next((v for v in visits(who, stays) if stay in v.stays), None)
        if visit:
            out.append(position(user, visit, None, now, stays))
    return out


def message(user, pos: dict) -> str:
    """One plain line on a traveller's standing. Never says "fine"."""
    visit, status = pos["visit"], pos["status"]
    if status == ENTERED:
        permit = pos["permit"]
        if pos["overrun"]:
            return _("The stay runs %(n)s days past the last legal day, %(day)s.") % {
                "n": pos["overrun"],
                "day": short_date(permit.last_day),
            }
        if pos["days_left"] < 0:
            return _("The last legal day, %(day)s, has passed.") % {
                "day": short_date(permit.last_day)
            }
        return _("Last legal day: %(day)s, as entered.") % {"day": short_date(permit.last_day)}
    if status == NOT_NEEDED:
        return _("No stay limit looked for: a passport of this country or area.")
    if status == GENERAL:
        rule, counted = pos["rule"], pos["count"]
        return _(
            "By the general rule, %(used)s of %(limit)s days in any %(window)s would be used, "
            "counted from the stays here only. Confirm with the official source, and enter "
            "the last legal day from the stamp or visa."
        ) % {"used": counted["used"], "limit": rule.limit, "window": rule.window}
    if pos["reason"] == "no_nationality":
        if visit.person.user_id == user.pk:
            return _(
                "Not checked: add your nationality in your details, or enter the last legal day."
            )
        return _("Not checked: add their nationality, or enter the last legal day.")
    return _("Not checked: enter the last legal day from the stamp or visa.")


def as_dict(user, pos: dict) -> dict:
    """A traveller's standing for the page and the connector."""
    visit, person, permit = pos["visit"], pos["person"], pos["permit"]
    out = {
        "person_id": person.pk,
        "name": person.name,
        "you": person.user_id == user.pk,
        "country": visit.country,
        "where": visit.where,
        "stay_ids": [s.pk for s in visit.stays],
        "from": visit.start.isoformat(),
        "to": visit.end.isoformat(),
        "days": visit.days,
        "status": pos["status"],
        "reason": pos["reason"],
        "message": message(user, pos),
        "last_legal_day": None,
    }
    if permit:
        booking = pos["onward"]
        out |= {
            "last_legal_day": permit.last_day.isoformat(),
            "basis": permit.basis,
            "basis_label": permit.get_basis_display(),
            "note": permit.note,
            "extended_from": (
                permit.previous_last_day.isoformat() if permit.previous_last_day else None
            ),
            "days_left": pos["days_left"],
            "days_past": pos["overrun"],
            "onward": (
                {"booking_id": booking[0].pk, "leaves": booking[1].isoformat()} if booking else None
            ),
        }
    if pos["rule"]:
        rule, counted = pos["rule"], pos["count"]
        out["general_rule"] = {
            "name": rule.name,
            "limit_days": rule.limit,
            "window_days": rule.window,
            "days_used": counted["used"],
            "first_day_over": counted["first_over"].isoformat() if counted["first_over"] else None,
            "source": rule.source,
            "source_checked": rule.checked.isoformat() if rule.checked else None,
        }
    return out


# --- To-do findings ----------------------------------------------------------

URGENT, SOON, INFO = Finding.Urgency.URGENT, Finding.Urgency.SOON, Finding.Urgency.INFO


def _who(user, person, text: str) -> str:
    """Titles name a contact, so the user knows whose day it is."""
    return text if person.user_id == user.pk else f"{person.name}: {text}"


def _finding(key, pos, urgency, title, detail, due=None, kind=Finding.Kind.STAY_LIMIT, sources=()):
    visit = pos["visit"]
    return {
        "key": key,
        "kind": kind,
        "urgency": urgency,
        "title": title,
        "detail": detail,
        "country": visit.country,
        "stay": visit.stays[0],
        "due": due,
        "sources": list(sources),
    }


def _entered(user, pos) -> list[dict]:
    """Reminders and warnings for a visit with a last legal day. The reminder
    is reworded only when it moves a step closer (30, 14, 3 days, passed),
    so each step is announced once; a new day starts them again."""
    visit, person, permit, today = pos["visit"], pos["person"], pos["permit"], pos["today"]
    where, day, left = visit.where, short_date(permit.last_day), pos["days_left"]
    closing = _(
        "This is the day you entered from the stamp or visa. If it has been extended, "
        "change it on the stay and the reminders start again."
    )
    out = []
    if pos["overrun"]:
        out.append(
            _finding(
                f"visa:over:{permit.pk}",
                pos,
                URGENT,
                _who(user, person, _("Stay in %(where)s runs past the last legal day, %(day)s"))
                % {"where": where, "day": day},
                _(
                    "The stay is planned until %(end)s, %(n)s days after the last legal day. "
                    "Leave by %(day)s, or get an extension before then. %(closing)s"
                )
                % {
                    "end": short_date(visit.end),
                    "n": pos["overrun"],
                    "day": day,
                    "closing": closing,
                },
                due=permit.last_day,
            )
        )
    booking = pos["onward"]
    if booking and booking[1] > permit.last_day:
        out.append(
            _finding(
                f"visa:onward:{permit.pk}",
                pos,
                URGENT,
                _who(user, person, _("Booked travel leaves %(where)s after the last legal day"))
                % {"where": where},
                _(
                    "%(booking)s leaves on %(leaves)s, and the last legal day is %(day)s. "
                    "Move the booking or get an extension. %(closing)s"
                )
                % {
                    "booking": booking[0].label,
                    "leaves": short_date(booking[1]),
                    "day": day,
                    "closing": closing,
                },
                due=permit.last_day,
            )
        )
    step = next((n for n in sorted(REMIND) if left <= n), None)
    if step is None or visit.end < today:
        return out
    if not booking and billing.has_feature(user, "money"):
        out.append(
            _finding(
                f"visa:leave:{permit.pk}",
                pos,
                URGENT if left <= REMIND[1] else SOON,
                _who(user, person, _("No travel booked out of %(where)s before %(day)s"))
                % {"where": where, "day": day},
                _(
                    "The last legal day is %(day)s and no flight, train, bus or ferry out is "
                    "among your bookings. Add it once it's booked. %(closing)s"
                )
                % {"day": day, "closing": closing},
                due=permit.last_day,
            )
        )
    close = visit.end >= permit.last_day - timedelta(days=7)
    if left < 0:
        if visit.start <= today:
            out.append(
                _finding(
                    f"visa:last:{permit.pk}",
                    pos,
                    URGENT,
                    _who(user, person, _("Last legal day in %(where)s was %(day)s"))
                    % {"where": where, "day": day},
                    _("By the stays here you are still there. %(closing)s") % {"closing": closing},
                    due=permit.last_day,
                )
            )
    elif close or not booking:
        out.append(
            _finding(
                f"visa:last:{permit.pk}",
                pos,
                URGENT if step == REMIND[-1] else SOON,
                _who(user, person, _("Last legal day in %(where)s: %(day)s (within %(n)s days)"))
                % {"where": where, "day": day, "n": step},
                closing,
                due=permit.last_day,
            )
        )
    return out


def _general(user, pos) -> list[dict]:
    """A general rule close to, or over, its limit."""
    visit, person, rule, counted = pos["visit"], pos["person"], pos["rule"], pos["count"]
    if counted["used"] < rule.limit - WARN_BEFORE:
        return []
    checked = (
        _("We last read the official source on %(date)s.") % {"date": short_date(rule.checked)}
        if rule.checked
        else _("We have not re-read the official source ourselves.")
    )
    tail = _(
        "Counted from the stays here only, entry and exit days included; days not entered "
        "here aren't counted. %(checked)s Not legal advice: confirm with the official source, "
        "and enter the last legal day from the stamp or visa, which always wins."
    ) % {"checked": checked}
    key = f"visa:rule:{rule.key}:{person.pk}:{visit.stays[0].pk}"
    if counted["first_over"]:
        return [
            _finding(
                key,
                pos,
                URGENT,
                _who(user, person, _("Over the %(limit)s-day limit in %(where)s from %(date)s"))
                % {
                    "limit": rule.limit,
                    "where": visit.where,
                    "date": short_date(counted["first_over"]),
                },
                _(
                    "%(used)s days would be used in the %(window)s days up to %(on)s; the limit "
                    "is %(limit)s in any %(window)s. %(tail)s"
                )
                % {
                    "used": counted["used"],
                    "window": rule.window,
                    "on": short_date(counted["on"]),
                    "limit": rule.limit,
                    "tail": tail,
                },
                due=visit.start,
                sources=[rule.source],
            )
        ]
    return [
        _finding(
            key,
            pos,
            SOON,
            _who(user, person, _("Close to the limit in %(where)s: %(used)s of %(limit)s days"))
            % {"where": visit.where, "used": counted["used"], "limit": rule.limit},
            _(
                "%(used)s of %(limit)s days would be used in the %(window)s days up to "
                "%(on)s. %(tail)s"
            )
            % {
                "used": counted["used"],
                "limit": rule.limit,
                "window": rule.window,
                "on": short_date(counted["on"]),
                "tail": tail,
            },
            sources=[rule.source],
        )
    ]


def _unchecked(user, pos) -> list[dict]:
    """A long visit nobody has checked: said plainly, never as "fine"."""
    visit, person = pos["visit"], pos["person"]
    if visit.days < LONG_VISIT or pos["reason"] in ("no_country", "no_nationality"):
        # With no nationality the one "add your nationality" item says that
        # nothing is checked; repeating it for every stay adds nothing.
        return []
    # Before it begins it stands for the entry reminder too (_entry), so it
    # says so and goes up with it, unless entry has been looked up.
    ahead = (visit.start - pos["today"]).days
    entry = ahead >= 0 and not _entry_known(user, visit)
    title = (
        _("Entry and stay limit not checked: %(days)s days in %(where)s")
        if entry
        else _("Stay limit not checked: %(days)s days in %(where)s")
    )
    near = entry and ahead <= ENTRY_SOON
    return [
        _finding(
            f"visa:unchecked:{person.pk}:{visit.stays[0].pk}",
            pos,
            SOON if near or visit.days > LONGER_VISIT else INFO,
            _who(user, person, title) % {"days": visit.days, "where": visit.where},
            _(
                "Nothing here has checked how long this passport may stay. Long stays often "
                "need a visa or have a day limit. Look up the official rule for the passport, "
                "then enter the last legal day from the stamp or visa on the stay: "
                "reminders run from that day."
            ),
            kind=Finding.Kind.STAY_LIMIT,
        )
    ]


def _home_countries(user, visit: Visit) -> set[str]:
    """Where the traveller lives: a visit there is no trip abroad."""
    person = visit.person
    if person.user_id == user.pk:
        home = user.profile.home_base
        return {home.country} if home else set()
    bases = KnownPlace.objects.filter(known__owner=user, known__person=person).select_related(
        "place"
    )
    return {b.place.country for b in bases if b.covers(visit.start, visit.end)}


def _entry_known(user, visit: Visit) -> bool:
    """Has anything been looked up about entering for this visit? An area with
    one border has one answer: it counts for any of its countries they visit.
    Research is about the user's own passport, never a contact's."""
    if visit.person.user_id != user.pk:
        return False
    from . import held_visas, visa_rules

    if held_visas.is_on():
        # With the Visas page, a note about entering in general proves nothing
        # about the visa: only a rule for one of their passports does, or an
        # item about the visa itself from an app they connected.
        pairs = [visa_rules.pair(visit.country, p) for p in nationalities(user, visit.person)]
        return bool(visa_rules.held(pairs, user)) or from_connected(user, visit)
    return _entry_items(user, visit).exclude(source=Finding.Source.RULES).exists()


def _entry_items(user, visit: Visit):
    recent = timezone.now() - timedelta(days=ENTRY_FROM * 2)
    return Finding.objects.filter(
        user=user, kind=Finding.Kind.ENTRY, country__in=visit.countries
    ).filter(Q(stay__in=visit.stays) | Q(stay=None, checked_at__gte=recent))


ABOUT_A_VISA = re.compile(
    r"visa|visado|visto|visum|authori[sz]ation|autori[sz]a|e-?ta\b|permit|تأشير", re.I
)


def from_connected(user, visit: Visit) -> bool:
    """Has an app the user connected put the visa for this visit on the list?"""
    if visit.person.user_id != user.pk:
        return False
    items = _entry_items(user, visit).filter(source=Finding.Source.CONNECTOR)
    return any(ABOUT_A_VISA.search(f"{f.title} {f.detail}") for f in items)


def _entry(user, rows, raised) -> list[dict]:
    """A visit abroad whose entry rules nobody has looked up: ask for it. A
    general rule on how long one may stay says nothing about getting in, so
    both can show. It never says that no visa is needed. One at a time for
    each traveller and country, or area with one border:
    the next visit gets its own once this one is ticked off or put away. The
    key holds the dates, so a visit that moves is asked about again and a
    settled one isn't, though the urgency goes up as it comes near."""
    from . import visa_checks, visa_rules

    settled = set(
        Finding.objects.filter(user=user, source=Finding.Source.RULES)
        .exclude(state=Finding.State.OPEN)
        .filter(key__startswith="visa:")
        .values_list("key", flat=True)
    )
    # A long visit has an item of its own already, which says the same.
    asked = {
        (pos["person"].pk, pos["visit"].zone) for pos, item in raised if item["key"] not in settled
    }
    out = []
    for pos in rows:
        visit, person = pos["visit"], pos["person"]
        ahead = (visit.start - pos["today"]).days
        unknown = pos["status"] == GENERAL or pos["reason"] == "no_rule"
        if not unknown or not 0 <= ahead <= ENTRY_FROM:
            continue
        if any(p is pos for p, _item in raised) or (person.pk, visit.zone) in asked:
            continue
        held = set(nationalities(user, person))
        if visit.country in FREE_MOVEMENT and held & FREE_MOVEMENT:
            continue
        if visit.zone in map(zone, _home_countries(user, visit)) or _entry_known(user, visit):
            continue
        key = visa_checks.key(visit)
        if key in settled:
            continue
        asked.add((person.pk, visit.zone))
        title = (
            _("Check whether you need a visa or travel permit for %(where)s")
            if person.user_id == user.pk
            else _("Check whether %(name)s needs a visa or travel permit for %(where)s")
        )
        detail = _(
            "%(site)s hasn't checked the entry rules for this country. Look at the "
            "government's own site before you book, and check again a month before "
            "you go."
        ) % {"site": settings.SITE_NAME}
        pairs = [visa_rules.pair(visit.country, p) for p in held]
        if broke := visa_rules.failed(pairs, user):
            # Said with its day, so that it doesn't read as if nobody had tried.
            detail = _(
                "The look-up on %(day)s didn't finish, so %(site)s can't say what this country "
                "asks. The next research run tries again. Until then, look at the government's "
                "own site before you book."
            ) % {"day": short_date(max(broke.values())), "site": settings.SITE_NAME}
        out.append(
            _finding(
                key,
                pos,
                # Nothing is known of getting in: that is to do soon, however
                # far off, and not a note among the advice.
                SOON,
                title % {"where": visit.entered_at, "name": person.name},
                detail,
                kind=Finding.Kind.ENTRY,
            )
        )
    return out


def _details(user, rows) -> list[dict]:
    """Ask once for what the checks need, saying nothing runs until then."""
    out, asked = [], set()
    for pos in rows:
        person = pos["person"]
        if person.pk in asked or pos["status"] == ENTERED or not pos["visit"].country:
            continue
        mine = person.user_id == user.pk
        if not mine:
            # A contact is checked only once the user gives them a nationality:
            # asking for each one buried the list.
            continue
        no_passport = mine and not user.profile.passport_dates_known
        if pos["reason"] != "no_nationality" and not no_passport:
            continue
        asked.add(person.pk)
        if not mine:
            title = _("%(name)s: add their nationality, or nothing is checked for them") % {
                "name": person.name
            }
            detail = _(
                "Stay limits depend on the passport. Until a nationality is on the contact, "
                "no limit is checked for %(name)s: only a last legal day you enter counts. "
                "Only you see it. Never a passport number."
            ) % {"name": person.name}
        elif pos["reason"] == "no_nationality":
            title = _("Add your nationality and passport expiry: nothing is checked until then")
            detail = _(
                "Stay limits and passport validity depend on your passport. Until your "
                "nationality and passport expiry are in your details, neither is checked for "
                "any trip. Only you see them. Never a passport number."
            )
        else:
            title = _("Add your passport expiry: passport validity is not checked until then")
            detail = _(
                "Many countries want a passport valid for months beyond the stay. Until the "
                "expiry date is in your details, that is not checked for any trip. Only you "
                "see it. Never a passport number."
            )
        out.append(
            _finding(
                f"visa:details:{person.pk}",
                pos,
                SOON if mine else INFO,
                title,
                detail,
                kind=Finding.Kind.DOCUMENT,
            )
            | {"stay": None, "country": ""}
        )
    return out


def findings(user, today: date | None = None, now=None) -> list[dict]:
    """Everything the to-do list should say about stay limits now."""
    from . import visa_checks  # it stands on this module

    rows = positions(user, today, now)
    entry, answered = visa_checks.todos(user, today or timezone.localdate(now))
    out, long_visits = _details(user, rows), []
    for pos in rows:
        if pos["status"] == ENTERED:
            out += _entered(user, pos)
        elif pos["status"] == GENERAL and pos["person"].user_id != user.pk:
            # The user's own rolling count is agent_rules.schengen's, as before.
            out += _general(user, pos)
        elif pos["status"] == NOT_CHECKED:
            if visa_checks.key(pos["visit"]) not in answered:
                long_visits += [(pos, item) for item in _unchecked(user, pos)]
    asking = [pos for pos in rows if visa_checks.key(pos["visit"]) not in answered]
    out += [item for _pos, item in long_visits] + entry + _entry(user, asking, long_visits)
    seen, unique = set(), []
    for item in out:  # two visits can share one rolling count: say it once
        if item["key"] not in seen:
            seen.add(item["key"])
            unique.append(item)
    return unique

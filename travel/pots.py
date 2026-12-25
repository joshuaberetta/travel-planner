"""Shared pots: people who share what they spend, all year.

A pot is a group trip with no route and no dates (`Trip.pot`): its members,
costs, splits, balances and payments are the group trip ones (travel/group.py,
travel/costs.py), so a cost is entered and settled the same way in both.
What a pot adds: it is made on its own rather than from a trip, an expense
can carry a trip label or none, and spending is totalled by label, month,
year and category.

Trips are private to each person, so a pot keeps its own labels (a name and
dates) that all members see. A pot never shows among anyone's trips.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import billing, costs, group
from .models import Trip
from .models_costs import PotLabel, TripCost, TripCostShare
from .models_group import TripMember

Role, Status = TripMember.Role, TripMember.Status


MEMBERS_SEE = [
    _l("The pot's name and who is in it"),
    _l("Every cost in it: what it was for, who paid and how it is split"),
    _l("Who owes whom, and payments marked as made"),
    _l("The pot's trip labels"),
]


class PotError(group.GroupError):
    pass


def my_pots(user):
    """Pots the user is in, the most recently used first."""
    return (
        Trip.objects.filter(
            shared=True, pot=True, members__user=user, members__status=Status.JOINED
        )
        .distinct()
        .order_by("-updated")
    )


def get_pot(user, code) -> Trip:
    """A pot the user is in; the same answer for a stranger as for none."""
    from . import services

    trip = group.get_trip(user, code)
    if not trip.pot:
        raise services.NotFound("No such pot")
    return trip


def can_start(user) -> bool:
    return billing.has_feature(user, "group_costs")


@transaction.atomic
def create(user, name: str) -> Trip:
    """A new pot with the user in it. Others are invited as on a group trip
    and join when they accept."""
    name = str(name or "").strip()[:200]
    if not name:
        raise PotError(_("Give the pot a name."))
    if not can_start(user):
        raise group.Denied(_("Shared pots are part of Plus."))
    pot = Trip.objects.create(owner=user, title=name, shared=True, pot=True)
    now = timezone.now()
    TripMember.objects.create(
        trip=pot, user=user, role=Role.ORGANISER, status=Status.JOINED, joined_at=now, seen_at=now
    )
    group.note(pot, user, "started the pot")
    return pot


# --- Labels -------------------------------------------------------------------


def labels(pot):
    return PotLabel.objects.filter(trip=pot)


def _day(value, what: str):
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise PotError(_("%(what)s: a date like 2027-03-06.") % {"what": what}) from None


def save_label(user, pot, name, start=None, end=None, label: PotLabel | None = None) -> PotLabel:
    """Add a trip label to the pot, or change one. Any member who can add
    costs can; everyone in the pot sees it."""
    if not group.can_post(user, pot):
        raise group.Denied(_("You can't add labels to this pot."))
    name = str(name or "").strip()[:80]
    if not name:
        raise PotError(_("Give the label a name."))
    start, end = _day(start, _("From")), _day(end, _("Until"))
    if start and end and end < start:
        raise PotError(_("The label ends before it starts."))
    same = labels(pot).filter(name__iexact=name)
    if label is not None:
        same = same.exclude(pk=label.pk)
    if same.exists():
        raise PotError(_("This pot already has a label with that name."))
    if label is None:
        label = PotLabel(trip=pot, created_by=user)
    label.name, label.start_date, label.end_date = name, start, end
    label.save()
    return label


def find_label(pot, value) -> PotLabel | None:
    """A label by id or by name; None for no label. Unknown: an error that
    names the ones there are."""
    text = str(value if value is not None else "").strip()
    if not text:
        return None
    known = list(labels(pot))
    for label in known:
        if text == str(label.pk) or text.casefold() == label.name.casefold():
            return label
    names = ", ".join(label.name for label in known) or _("none yet")
    raise PotError(
        _("No label “%(name)s” in this pot. They are: %(names)s.")
        % {
            "name": text,
            "names": names,
        }
    )


def label_for(pot, day: date) -> PotLabel | None:
    """The label whose dates hold `day`: the shortest when several do."""
    found = [
        label
        for label in labels(pot)
        if label.start_date and label.end_date and label.start_date <= day <= label.end_date
    ]
    return min(found, key=lambda x: (x.end_date - x.start_date, x.pk)) if found else None


# --- Defaults for a quick entry ---------------------------------------------------


def currency_on(user, day: date) -> tuple[str, str]:
    """(currency, country code) of where the user is staying on `day`, from
    their own stays: what they pay in there, not their home currency.
    ("", "") when they have no stay that day or the country isn't known."""
    from .country_currency import of_country
    from .models import Stay

    stays = (
        Stay.objects.filter(person__user=user, start_date__lte=day, end_date__gte=day)
        .select_related("place")
        .order_by("-start_date", "-pk")
    )
    for stay in stays:
        currency = of_country(stay.place.country)
        if currency:
            return currency, stay.place.country
    return "", ""


# A few plain words are enough to file an entry. First match wins, so the
# narrower words come first ("supermarket" before "market").
WORDS = (
    ("groceries", "grocer supermarket market bakery butcher"),
    ("health", "pharmacy chemist doctor dentist clinic hospital medicine physio optician"),
    (
        "food",
        "dinner lunch breakfast brunch restaurant cafe café coffee bar drinks pizza meal "
        "takeaway snack",
    ),
    ("lodging", "hotel hostel airbnb apartment rent room guesthouse"),
    (
        "transport",
        "taxi train bus metro flight ferry fuel petrol parking toll tram car bike ticket uber",
    ),
    ("insurance", "insurance"),
    ("fees", "visa fee atm bank"),
    ("activities", "museum tour concert cinema show class entry spa gym"),
    ("shopping", "shop shopping clothes shoes gift souvenir book"),
)


def guess_category(text: str) -> str:
    """A category from the words of a description, or "" when none fits."""
    words = set("".join(c if c.isalpha() else " " for c in str(text or "").casefold()).split())
    for category, known in WORDS:
        if words & set(known.split()) or any(
            w.startswith(k) for w in words for k in known.split() if len(k) > 5
        ):
            return category
    return ""


# --- Totals -------------------------------------------------------------------


def spending(pot, start: date | None = None, end: date | None = None, label=None, rows=None):
    """The pot's costs between two days (and with one label), newest first.
    Payments between members are kept: the caller leaves them out of totals."""
    rows = list(costs.costs(pot)) if rows is None else rows
    return [
        c
        for c in rows
        if (start is None or c.date >= start)
        and (end is None or c.date <= end)
        and (label is None or c.label_id == label.pk)
    ]


def totals(rows) -> dict:
    """What was spent, per currency: in all, and by label, month, year and
    category. A payment between members is never spending."""
    out = {
        key: defaultdict(lambda: defaultdict(Decimal))
        for key in ("label", "month", "year", "category")
    }
    spent: dict = defaultdict(Decimal)
    for c in rows:
        if c.is_payment:
            continue
        spent[c.currency] += c.amount
        out["label"][c.label.name if c.label_id else ""][c.currency] += c.amount
        out["month"][c.date.strftime("%Y-%m")][c.currency] += c.amount
        out["year"][str(c.date.year)][c.currency] += c.amount
        out["category"][c.category][c.currency] += c.amount
    return {
        "spent": dict(sorted(spent.items())),
        **{
            f"by_{key}": {k: dict(sorted(v.items())) for k, v in sorted(by.items())}
            for key, by in out.items()
        },
    }


# --- Moving a group trip's costs in ---------------------------------------------


@transaction.atomic
def move_costs(user, trip, pot, dry_run: bool = False) -> dict:
    """Move every cost and payment of a group trip into a pot, under a label
    named after the trip. The organiser of the trip does it, as a member of
    the pot, and everyone on those costs has to be in the pot already: a cost
    keeps who paid and each person's part, so balances move over unchanged."""
    if trip.pot or not pot.pot or trip.pk == pot.pk:
        raise PotError(_("Choose a group trip to move from, and a pot to move to."))
    if not group.can_manage(user, trip):
        raise group.Denied(_("Only the trip's organiser can move its costs."))
    if not costs.can_add(user, pot):
        raise group.Denied(_("You can't add costs to that pot."))
    rows = list(costs.costs(trip))
    if not rows:
        raise PotError(_("That trip has no costs to move."))
    old = costs.everyone(trip)
    new = {m.user_id: m for m in TripMember.objects.filter(trip=pot) if m.user_id}
    used = {c.paid_by_id for c in rows} | {s.member_id for c in rows for s in c.shares.all()}
    missing = sorted(
        costs.name(old[m]) for m in used if old[m].user_id is None or old[m].user_id not in new
    )
    if missing:
        raise PotError(
            _("Not in the pot yet: %(names)s. Everyone on the trip's costs has to be.")
            % {"names": ", ".join(missing)}
        )
    span = group.span(trip)
    result = {"costs": len(rows), "label": trip.title[:80]}
    if dry_run:
        return result
    label = labels(pot).filter(name__iexact=trip.title[:80]).first() or PotLabel.objects.create(
        trip=pot,
        name=trip.title[:80],
        start_date=span[0] if span else None,
        end_date=span[1] if span else None,
        created_by=user,
    )
    for c in rows:
        TripCost.objects.filter(pk=c.pk).update(
            trip=pot, label=label, paid_by=new[old[c.paid_by_id].user_id]
        )
        for s in c.shares.all():
            TripCostShare.objects.filter(pk=s.pk).update(member=new[old[s.member_id].user_id])
    what = f"{len(rows)} costs"
    group.note(trip, user, f"moved {what} to the pot “{pot.title}”")
    group.note(pot, user, f"moved {what} here from “{trip.title}”")
    return result

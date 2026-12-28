"""Budgets and spending (D3): exchange rates and totals.

Amounts are kept in the currency they were given in. Totals convert each
amount with the reference rate for its day (European Central Bank rates,
fetched from Frankfurter, a free service with no key) and cache every day
fetched, so each date is asked for once. Future dates use the latest rate.
If no rate can be had, the amount is left out of the totals and counted as
"not converted", never guessed.

Bookings with a cost count as spending too, unless an expense is linked to
the booking (then the expense counts instead), so nothing is entered twice.
"""

import logging
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import requests
from django.conf import settings
from django.core.cache import cache
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from django.utils.translation import gettext as _

from .currencies import CURRENCIES
from .models import Booking, ExchangeRate, Expense

log = logging.getLogger(__name__)
CENT = Decimal("0.01")
BOOKING_CATEGORY = {
    Booking.Kind.LODGING: Expense.Kind.LODGING,
    Booking.Kind.TICKET: Expense.Kind.ACTIVITIES,
    Booking.Kind.RESTAURANT: Expense.Kind.FOOD,
    Booking.Kind.EXPERIENCE: Expense.Kind.ACTIVITIES,
    Booking.Kind.OTHER: Expense.Kind.OTHER,
}


# --- Rates ---------------------------------------------------------------------


def _fetch(day: date) -> dict | None:
    """{currency: per euro} for `day` from the rates service, or None."""
    url = f"{settings.FX_RATES_URL.rstrip('/')}/{day.isoformat()}"
    try:
        resp = requests.get(url, timeout=settings.FX_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        return {k.upper(): Decimal(str(v)) for k, v in data["rates"].items()}
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        log.warning("Exchange rates for %s unavailable: %s", day, exc)
        return None


def rates_on(day: date, memo: dict | None = None) -> dict | None:
    """Rates per euro for `day` (today's for a future day), from the cache
    or fetched once. Falls back to the nearest cached day before it."""
    day = min(day, timezone.localdate())
    if memo is not None and day in memo:
        return memo[day]
    rows = ExchangeRate.objects.filter(date=day)
    rates = {r.currency: r.per_euro for r in rows}
    if not rates and not cache.get(f"fx-failed-{day}"):
        fetched = _fetch(day)
        if fetched:
            ExchangeRate.objects.bulk_create(
                [ExchangeRate(date=day, currency=c, per_euro=v) for c, v in fetched.items()],
                ignore_conflicts=True,
            )
            rates = fetched
        else:
            cache.set(f"fx-failed-{day}", True, 3600)  # don't ask again for an hour
    if not rates:
        nearest = ExchangeRate.objects.filter(date__lt=day).order_by("-date").values("date").first()
        if nearest:
            rates = {
                r.currency: r.per_euro for r in ExchangeRate.objects.filter(date=nearest["date"])
            }
    result = {**rates, "EUR": Decimal(1)} if rates else None
    if memo is not None:
        memo[day] = result
    return result


def _fetch_second(day: date) -> dict | None:
    """{currency: per euro} for `day` from the second source, for the
    currencies the first doesn't publish. Off unless FX_SECOND_URL is set:
    a URL with {date} in it, answering {"eur": {"usd": 1.07, ...}}."""
    template = getattr(settings, "FX_SECOND_URL", "")
    if not template:
        return None
    key = f"fx2-{day}"
    known = cache.get(key)
    if known is not None:
        return known or None
    try:
        resp = requests.get(template.format(date=day.isoformat()), timeout=settings.FX_TIMEOUT)
        resp.raise_for_status()
        rates = {
            k.upper(): Decimal(str(v))
            for k, v in resp.json()["eur"].items()
            if k.upper() in CURRENCIES and v
        }
    except (requests.RequestException, ValueError, KeyError, TypeError, ArithmeticError) as exc:
        log.warning("Second-source exchange rates for %s unavailable: %s", day, exc)
        rates = {}
    cache.set(key, rates, 3600)  # ask once an hour at most, found or not
    return rates or None


def rate_on(currency: str, day: date, memo: dict | None = None) -> tuple[Decimal | None, bool]:
    """(per euro, approximate) for one currency on `day`. The day's own rate
    when there is one, from the first source or else the second; failing
    that the nearest earlier day's, marked approximate. (None, False) when
    there is no rate at all: never a guess."""
    if currency == "EUR":
        return Decimal(1), False
    day = min(day, timezone.localdate())
    key = (currency, day)
    if memo is not None and key in memo:
        return memo[key]
    rates_on(day, memo)  # fetches the day from the first source, once
    row = ExchangeRate.objects.filter(date=day, currency=currency).first()
    found = (row.per_euro, False) if row else None
    if found is None:
        second = _fetch_second(day)
        if second and currency in second:
            ExchangeRate.objects.bulk_create(
                [ExchangeRate(date=day, currency=currency, per_euro=second[currency])],
                ignore_conflicts=True,
            )
            found = (second[currency], False)
    if found is None:
        earlier = (
            ExchangeRate.objects.filter(currency=currency, date__lt=day).order_by("-date").first()
        )
        found = (earlier.per_euro, True) if earlier else (None, False)
    if memo is not None:
        memo[key] = found
    return found


def convert_marked(
    amount: Decimal, source: str, target: str, day: date, memo=None
) -> tuple[Decimal | None, bool]:
    """(amount in `target`, approximate). (None, False) with no rate."""
    if amount is None:
        return None, False
    if source == target:
        return amount, False
    a, rough_a = rate_on(source, day, memo)
    b, rough_b = rate_on(target, day, memo)
    if not a or not b:
        return None, False
    return amount / a * b, rough_a or rough_b


def convert(amount: Decimal, source: str, target: str, day: date, memo=None) -> Decimal | None:
    return convert_marked(amount, source, target, day, memo)[0]


# --- Rows and totals -------------------------------------------------------------


PERSONAL, SHARED, WORK = "personal", "shared", "work"
KINDS = (PERSONAL, SHARED, WORK)


@dataclass
class Row:
    """One line in the totals: an expense, or a booking's cost."""

    description: str
    category: str
    date: date
    currency: str
    planned: Decimal | None
    actual: Decimal | None
    is_work: bool
    claim: str = ""
    share: Decimal = Decimal(1)  # your part of it (split equally)
    # On a booking counted in full: who else is on its stay. Nothing was split.
    others: int = 0
    expense: Expense | None = None
    booking: Booking | None = None
    # Your part of a cost in a shared pot or on a group trip: (its title, its
    # code, cost id).
    pot: tuple | None = None
    # What the card was charged, when known: (amount, currency). Counted
    # instead of a rate.
    charged: tuple | None = None
    trip_id: int | None = None
    # The days it is for, when not just the day it was paid: (first, last).
    period: tuple | None = None
    # Of one payment that was partly for work: WORK for that part, PERSONAL
    # for the rest. Two rows then stand for the one expense.
    part: str = ""
    # A month's slice of a row spread over its period (see `spread`): which
    # slice of how many, and the row it was cut from. `date` is then a day in
    # that month, and `paid` the day the money left.
    slice: tuple | None = None
    whole: "Row | None" = None
    paid: date | None = None
    # A category of the user's own, shown and added up in place of `category`.
    own: str = ""
    planned_home: Decimal | None = None
    actual_home: Decimal | None = None
    converted: bool = True

    @property
    def category_label(self) -> str:
        return self.own or Expense.Kind(self.category).label

    @property
    def category_key(self) -> str:
        """What the totals are kept under: the category, or a name of the
        user's own ("Coffee")."""
        return self.own or self.category

    @property
    def kind(self) -> str:
        """Only yours, shared (in a pot, or split with someone), or for work."""
        if self.pot:
            return SHARED
        return WORK if self.is_work else SHARED if self.share < 1 else PERSONAL

    @property
    def comes_back(self) -> bool:
        """An employer pays it back, or has: not your own spending."""
        return bool(self.claim)

    @property
    def owed_back(self) -> bool:
        return self.claim in (Expense.Claim.REIMBURSABLE, Expense.Claim.CLAIMED)


@dataclass
class Totals:
    currency: str
    planned: Decimal = Decimal(0)
    actual: Decimal = Decimal(0)
    # `actual` split three ways: only yours, your share in pots, and work
    # costs that stay yours. Money that comes back is in none of them.
    work: Decimal = Decimal(0)
    personal: Decimal = Decimal(0)
    shared: Decimal = Decimal(0)
    owed: Decimal = Decimal(0)  # reimbursable or claimed, not yet paid back
    paid_back: Decimal = Decimal(0)  # reimbursed
    upcoming: Decimal = Decimal(0)  # of `actual`: booked or paid for days still to come
    not_converted: int = 0
    by_category: dict = field(default_factory=lambda: defaultdict(lambda: [Decimal(0)] * 2))
    by_month: dict = field(default_factory=lambda: defaultdict(lambda: [Decimal(0)] * 2))
    by_trip: dict = field(default_factory=lambda: defaultdict(lambda: [Decimal(0)] * 2))

    @property
    def remaining(self) -> Decimal:
        return self.planned - self.actual

    @property
    def over(self) -> Decimal:
        return self.actual - self.planned

    @property
    def over_budget(self) -> bool:
        return self.planned > 0 and self.actual > self.planned


def _portion(amount, part: Decimal, whole: Decimal):
    return _money(amount * part / whole) if amount is not None else None


def _cut(row: Row, pieces: list) -> list[Row]:
    """One payment in pieces that add up to it: each (amount, what differs).
    The budget and what the card was charged are shared out the same way,
    the last piece taking what is left."""
    whole, out = row.actual, []
    planned_left = row.planned
    charged_left = row.charged[0] if row.charged else None
    for i, (size, changes) in enumerate(pieces):
        last = i == len(pieces) - 1
        piece = replace(row, actual=size, **changes)
        if row.planned is not None:
            piece.planned = planned_left if last else _portion(row.planned, size, whole)
            planned_left -= piece.planned
        if row.charged:
            there = charged_left if last else _portion(row.charged[0], size, whole)
            charged_left -= there
            piece.charged = (there, row.charged[1])
        out.append(piece)
    return out


def back_of(e) -> tuple:
    """For an expense with a cost: (how much is expected back, how much has
    come back, how much is still owed, how much of what was expected will not
    come and so is the user's own after all).

    A work cost that is paid back comes back for its work part; anything
    else for the part said, or all of it. Marked as paid back with nothing
    said, all of it came. Marked as paid back with less, the rest is yours."""
    whole = e.actual or Decimal(0)
    if not e.claim or not whole:
        return Decimal(0), Decimal(0), Decimal(0), Decimal(0)
    part = e.work_part if e.is_work else e.back_part
    expected = part if part and 0 < part < whole else whole
    settled = e.claim == Expense.Claim.REIMBURSED
    got = expected if settled else Decimal(0)
    if e.back_got is not None:
        got = max(Decimal(0), min(e.back_got, expected))
    owed = Decimal(0) if settled else expected - got
    return expected, got, owed, expected - got - owed


@dataclass
class Split:
    """One cost divided between the user and others: amounts in its currency."""

    mine: Decimal
    each: dict  # person id: their part
    unnamed: Decimal  # the part of each person who isn't named
    n_unnamed: int


def split_of(e, others=None, whole=None) -> Split | None:
    """How a cost is divided, or None when it is the user's alone. Equally
    unless the expense says otherwise; an equal part is not rounded, so that
    figures stay as they always were."""
    others = list(e.split_with.all()) if others is None else others
    n = e.split_unnamed or 0
    if not others and not n:
        return None
    whole = whole if whole is not None else (e.actual if e.actual is not None else e.planned)
    whole = whole if whole is not None else Decimal(1)
    parts = e.split_parts or {}
    if e.split_mode != "equal" and parts and not n and whole > 0:
        from . import costs

        keys = {"me": parts.get("me"), **{p.pk: parts.get(str(p.pk)) for p in others}}
        try:
            got = costs.split(whole, e.split_mode, keys)
        except costs.CostError:
            got = None  # no longer adds up (the amount changed): equally
        if got is not None:
            zero = Decimal(0)
            return Split(got.get("me", zero), {p.pk: got.get(p.pk, zero) for p in others}, zero, 0)
    part = whole / (len(others) + n + 1)
    return Split(part, {p.pk: part for p in others}, part, n)


def open_fraction(e) -> Decimal:
    """How much of a cost the user paid is still to come from the people it
    is split with, from 0 to 1: not their own part, nor parts settled or
    that won't come."""
    if not e.actual or e.actual <= 0 or not _paid_by_owner(e):
        return Decimal(0)
    others = list(e.split_with.all())
    s = split_of(e, others)
    if s is None:
        return Decimal(0)
    done = {p.pk for p in e.settled_with.all()} | {p.pk for p in e.lost_with.all()}
    left = max(0, s.n_unnamed - e.split_unnamed_back - e.split_unnamed_lost)
    still = sum((s.each[p.pk] for p in others if p.pk not in done), Decimal(0)) + s.unnamed * left
    return min(Decimal(1), still / e.actual)


def _paid_by_owner(e) -> bool:
    person = getattr(e.owner, "person", None)
    return bool(person and e.paid_by_id == person.pk)


def own_share(e) -> Decimal:
    """The user's part of a cost, from 0 to 1: their own part of a split,
    and, when they paid, the parts that won't be paid back."""
    others = list(e.split_with.all())
    s = split_of(e, others)
    if s is None:
        return Decimal(1)
    whole = e.actual if e.actual is not None else e.planned
    if not whole or whole <= 0:
        return Decimal(1) / (len(others) + s.n_unnamed + 1)
    mine = s.mine
    if _paid_by_owner(e):
        mine += sum((s.each[p.pk] for p in e.lost_with.all() if p.pk in s.each), Decimal(0))
        mine += s.unnamed * min(e.split_unnamed_lost, s.n_unnamed)
    return min(Decimal(1), mine / whole)


def expense_rows(expenses, only_work: bool = False) -> list[Row]:
    """A row per expense; more for one payment that is partly for work, or
    partly paid back: the pieces add up to the payment. `only_work` leaves
    out the piece that is only the user's own: for lists of claims."""
    expenses = (
        expenses.select_related("stay", "booking")
        .select_related("owner__person")
        .prefetch_related("receipts", "split_with", "lost_with")
    )
    rows = []
    for e in expenses:
        row = Row(
            description=e.description,
            category=e.category,
            own=e.own_category,
            date=e.date,
            currency=e.currency,
            planned=e.planned,
            actual=e.actual,
            is_work=e.is_work,
            claim=e.claim,
            share=own_share(e),
            charged=(e.charged, e.charged_currency) if e.charged and e.charged_currency else None,
            expense=e,
            trip_id=e.trip_id or (e.stay.trip_id if e.stay_id else None),
            period=(e.covers_from, e.covers_to) if e.covers_from and e.covers_to else None,
        )
        whole = e.actual
        if not whole or whole <= 0:
            rows.append(row)
            continue
        work = e.work_part if e.is_work and e.work_part and 0 < e.work_part < whole else None
        expected, got, owed, short = back_of(e)
        claim = Expense.Claim
        if e.claim:
            pieces = [
                (got, {"claim": claim.REIMBURSED, "part": WORK if e.is_work else ""}),
                (
                    owed,
                    {
                        "claim": e.claim if e.claim != claim.REIMBURSED else claim.CLAIMED,
                        "part": WORK if e.is_work else "",
                    },
                ),
                # Expected, and it did not come: the user's own after all.
                (short, {"claim": "", "part": WORK if e.is_work else PERSONAL}),
                (whole - expected, {"claim": "", "is_work": False, "part": PERSONAL}),
            ]
        elif work:
            pieces = [
                (work, {"part": WORK}),
                (whole - work, {"is_work": False, "part": PERSONAL}),
            ]
        else:
            pieces = [(whole, {})]
        pieces = [p for p in pieces if p[0] > 0]
        if len(pieces) == 1:
            rows.append(replace(row, **{k: v for k, v in pieces[0][1].items() if k != "part"}))
            continue
        cut = _cut(row, pieces)
        if only_work:
            cut = [r for r in cut if r.part != PERSONAL] or cut[:1]
        rows += cut
    return rows


def _nights(booking) -> tuple | None:
    """The nights a place to stay is for: check-in to the night before leaving."""
    if booking.kind != Booking.Kind.LODGING or booking.ends_at is None:
        return None
    first, last = booking.local_start.date(), booking.local_end.date() - timedelta(days=1)
    return (first, last) if last > first else None


def spread(rows: list[Row]) -> list[Row]:
    """Each row with a period, cut into a slice per month by the days of the
    period that fall in it: rent paid in December for mid-March to mid-April
    becomes a March slice and an April slice. The slices add up to the row to
    the cent. Each keeps the day it was paid, which sets its exchange rate."""
    out = []
    for r in rows:
        if not r.period:
            out.append(r)
            continue
        first, last = r.period
        cuts, day = [], first
        while day <= last:
            after = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
            end = min(last, after - timedelta(days=1))
            cuts.append((day, (end - day).days + 1))
            day = after
        days = (last - first).days + 1
        left = {"planned": r.planned, "actual": r.actual, "charged": r.charged and r.charged[0]}
        for i, (start, n) in enumerate(cuts):
            amounts = {}
            for name, rest in left.items():
                if rest is None:
                    amounts[name] = None
                    continue
                whole = getattr(r, name) if name != "charged" else r.charged[0]
                amounts[name] = rest if i == len(cuts) - 1 else _money(whole * n / days)
                left[name] = rest - amounts[name]
            out.append(
                replace(
                    r,
                    date=start,
                    planned=amounts["planned"],
                    actual=amounts["actual"],
                    charged=(amounts["charged"], r.charged[1]) if r.charged else None,
                    slice=(i, len(cuts)),
                    whole=r,
                    paid=r.date,
                )
            )
    return out


def booking_rows(user, bookings) -> list[Row]:
    """Bookings with a cost and no expense of their own."""
    bookings = (
        bookings.filter(owner=user, cost__isnull=False)
        .exclude(expenses__isnull=False)
        # In a shared pot: counted there, as your share (see `pot_rows`).
        .exclude(Exists(_in_pot().filter(booking=OuterRef("pk"))))
        .select_related("stay")
        .prefetch_related("stay__companions")
    )
    return [
        Row(
            description=b.label,
            category=BOOKING_CATEGORY.get(b.kind, Expense.Kind.TRANSPORT),
            date=b.local_start.date(),
            currency=b.currency,
            planned=None,
            actual=b.cost,
            is_work=bool(b.stay_id and b.stay.category == "work"),
            booking=b,
            others=len(b.stay.companions.all()) if b.stay_id else 0,
            trip_id=b.trip_id or (b.stay.trip_id if b.stay_id else None),
            period=_nights(b),
        )
        for b in bookings
        if b.currency
    ]


def _in_pot():
    """Costs that count in a shared pot: not payments, not removed."""
    from .models_costs import TripCost

    return TripCost.objects.filter(trip__pot=True, is_payment=False, deleted_at__isnull=True)


def pot_rows(user, trip=None) -> list[Row]:
    """Your share of each cost split with others, in the shared pots and on
    the group trips you are in: each counts once, as what it cost you,
    whoever paid. A cost moved from a group trip into a pot is then the
    pot's alone. For one trip: that group trip's own costs, and the pot
    costs that are the price of a booking of yours on that trip."""
    from .models_costs import TripCost, TripCostShare

    shared = TripCost.objects.filter(is_payment=False, deleted_at__isnull=True)
    shares = TripCostShare.objects.filter(
        member__user=user, cost__in=shared, amount__gt=0
    ).select_related("cost__trip", "cost__booking__stay")
    if trip is not None:
        shares = shares.filter(
            Q(cost__trip=trip, cost__trip__pot=False)
            | Q(
                Q(cost__booking__trip=trip) | Q(cost__booking__stay__trip=trip),
                cost__trip__pot=True,
                cost__booking__owner=user,
            )
        )
    rows = []
    for s in shares:
        c = s.cost
        b = c.booking if c.booking_id and c.booking.owner_id == user.pk else None
        code, amount = c.currency, s.amount
        if c.charged and c.charged_currency and c.amount:
            # What the card was charged is known: count that, not a rate.
            code, amount = c.charged_currency, _money(s.amount * c.charged / c.amount)
        rows.append(
            Row(
                description=c.description,
                category=c.category,
                own=c.own_category,
                date=c.date,
                currency=code,
                planned=None,
                actual=amount,
                is_work=False,
                # A pot that has ended still counts as what you spent; it has no page.
                pot=(c.trip.title, c.trip.code if c.trip.shared else "", c.pk),
                trip_id=(
                    (b.trip_id or (b.stay.trip_id if b.stay_id else None))
                    if b
                    else (None if c.trip.pot else c.trip_id)
                ),
            )
        )
    return rows


def of_kind(rows: list[Row], kind: str | None) -> list[Row]:
    """Only the rows of one kind (personal, shared or work); all for none."""
    return [r for r in rows if r.kind == kind] if kind in KINDS else rows


def rows_for(
    user,
    start: date | None = None,
    end: date | None = None,
    trip=None,
    by_use: bool = False,
    bucket=None,
) -> list[Row]:
    """Everything that costs money, between two days. By the day it was paid;
    or, with `by_use`, spread over the days it is for (see `spread`).

    This is the personal view: an expense kept under a budget of its own
    ("Business") is left out. With `bucket`, only that budget's expenses."""
    if bucket is not None:
        rows = expense_rows(Expense.objects.filter(owner=user, bucket=bucket))
    else:
        expenses = Expense.objects.filter(owner=user, bucket__isnull=True)
        bookings = Booking.objects.filter(owner=user)
        if trip is not None:
            expenses = expenses.filter(models_q_trip(trip))
            bookings = bookings.filter(models_q_trip(trip))
        rows = expense_rows(expenses) + booking_rows(user, bookings) + pot_rows(user, trip)
    if by_use:
        rows = spread(rows)
    rows = [
        r for r in rows if (start is None or r.date >= start) and (end is None or r.date <= end)
    ]
    return sorted(rows, key=lambda r: (r.date, r.description))


def models_q_trip(trip):
    return Q(trip=trip) | Q(stay__trip=trip)


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def total(rows: list[Row], currency: str) -> Totals:
    """Convert each row to `currency` (your share) and add them up."""
    t = Totals(currency=currency)
    today = timezone.localdate()
    memo = {}
    for r in rows:
        day = r.paid or r.date  # the rate of the day the money left
        planned = convert(r.planned, r.currency, currency, day, memo)
        actual = convert(r.actual, r.currency, currency, day, memo)
        if r.charged and r.actual is not None:
            # What the card was charged is known: count that, not a rate.
            actual = convert(r.charged[0], r.charged[1], currency, day, memo)
        if (r.planned is not None and planned is None) or (r.actual is not None and actual is None):
            r.converted = False
            t.not_converted += 1
            continue
        r.planned_home = _money(planned * r.share) if planned is not None else None
        r.actual_home = _money(actual * r.share) if actual is not None else None
        p, a = r.planned_home or Decimal(0), r.actual_home or Decimal(0)
        if r.comes_back:
            # An employer pays this back, or has: it is owed to you (or was),
            # and no part of your budget, your spending or their breakdowns.
            if r.owed_back:
                t.owed += a
            else:
                t.paid_back += a
            continue
        t.planned += p
        t.actual += a
        if r.date > today:
            t.upcoming += a
        if r.kind == WORK:
            t.work += a
        elif r.kind == SHARED:
            t.shared += a
        else:
            t.personal += a
        for bucket, key in (
            (t.by_category, r.category_key),
            (t.by_month, r.date.replace(day=1)),
            (t.by_trip, r.trip_id),
        ):
            bucket[key][0] += p
            bucket[key][1] += a
    return t


def owed(user, currency: str, trip=None) -> tuple[list[Row], Totals]:
    """Every cost of the user's that someone still pays back, whenever it
    was paid: a claim from last year is still owed this year. Returns the
    rows still owed (what is left of each), newest first, and their
    totals."""
    found = Expense.objects.filter(owner=user).exclude(claim__in=("", Expense.Claim.REIMBURSED))
    if trip is not None:
        found = found.filter(Q(trip=trip) | Q(stay__trip=trip))
    rows = [r for r in expense_rows(found.order_by("-date", "-pk"), only_work=True) if r.owed_back]
    return rows, total(rows, currency)


# --- Settling up -----------------------------------------------------------------


@dataclass
class Balance:
    person: object  # Person
    amount: Decimal  # > 0: they owe you; < 0: you owe them
    expense_ids: list = field(default_factory=list)
    expense: object = None  # for people not named: the one expense

    @property
    def name(self) -> str:
        return self.person.name if self.person else _("People not named")

    @property
    def owes_you(self) -> bool:
        return self.amount > 0

    @property
    def size(self) -> Decimal:
        return abs(self.amount)


def balances(user, currency: str) -> tuple[list[Balance], int]:
    """Who owes whom from split expenses not yet settled, in `currency`.
    You paid: each person you split with owes you their part. They paid
    and split it with you: you owe them yours. What you are owed and what
    you owe are kept apart, also with the same person: never netted. People
    not named come one line per expense, with no person. Returns (balances,
    expenses left out for want of a rate)."""
    me = user.person.pk
    expenses = (
        Expense.objects.filter(owner=user, actual__isnull=False)
        .filter(Q(split_with__isnull=False) | Q(split_unnamed__gt=0))
        .distinct()
        .select_related("paid_by")
        .prefetch_related("split_with", "settled_with", "lost_with")
    )
    owed, owing, unnamed = {}, {}, []
    memo, missing = {}, 0
    for e in expenses:
        if not e.actual or e.actual <= 0:
            continue
        others = list(e.split_with.all())
        done = {p.pk for p in e.settled_with.all()} | {p.pk for p in e.lost_with.all()}
        open_ = [p for p in others if p.pk not in done]
        left = max(0, e.split_unnamed - e.split_unnamed_back - e.split_unnamed_lost)
        mine = e.paid_by_id == me
        payer_open = e.paid_by_id in {p.pk for p in open_}
        if not (mine and (open_ or left)) and not payer_open:
            continue  # settled, or between others
        whole = convert(e.actual, e.currency, currency, e.date, memo)
        if whole is None:
            missing += 1
            continue
        s, rate = split_of(e, others), whole / e.actual
        if mine:
            for p in open_:
                b = owed.setdefault(p.pk, Balance(p, Decimal(0)))
                b.amount += s.each[p.pk] * rate
                b.expense_ids.append(e.pk)
            if left:
                unnamed.append(Balance(None, s.unnamed * left * rate, [e.pk], e))
        else:
            b = owing.setdefault(e.paid_by_id, Balance(e.paid_by, Decimal(0)))
            b.amount -= s.mine * rate
            b.expense_ids.append(e.pk)
    result = []
    for b in [*owed.values(), *unnamed, *owing.values()]:
        b.amount = _money(b.amount)
        if b.amount:
            result.append(b)
    return sorted(result, key=lambda b: (not b.owes_you, -abs(b.amount), b.name)), missing


def own_categories(user) -> list[str]:
    """The categories this user has made up, on their own expenses and in
    the pots and group trips they are part of, by name."""
    from .models_costs import TripCost

    names = set(
        Expense.objects.filter(owner=user)
        .exclude(own_category="")
        .values_list("own_category", flat=True)
    ) | set(
        TripCost.objects.filter(trip__members__user=user)
        .exclude(own_category="")
        .values_list("own_category", flat=True)
    )
    names |= {str(n) for n in getattr(user.profile, "expense_categories", None) or []}
    return sorted(names, key=str.casefold)


MAX_OWN_CATEGORIES = 60


def in_use(user) -> set[str]:
    """The made-up categories on at least one of the user's own expenses."""
    return set(
        Expense.objects.filter(owner=user)
        .exclude(own_category="")
        .values_list("own_category", flat=True)
    )


def keep_categories(user, add=(), remove=()) -> dict:
    """Add names to, and take names off, the user's own list of categories:
    theirs alone. Taking one off leaves the expenses that carry it as they
    are, so it stays offered while it is in use. Returns what was added,
    what was already there or is a fixed category, and what was taken off."""
    profile = user.profile
    kept = [str(n) for n in profile.expense_categories or []]
    out = {"added": [], "skipped": [], "removed": []}
    for raw in add:
        name = clean_own_category(user, raw)
        known = {k.casefold() for k in kept}
        if not name or name.casefold() in known or len(kept) >= MAX_OWN_CATEGORIES:
            out["skipped"].append(" ".join(str(raw).split())[:40])
            continue
        kept.append(name)
        out["added"].append(name)
    for raw in remove:
        said = " ".join(str(raw).split()).casefold()
        for name in [k for k in kept if k.casefold() == said]:
            kept.remove(name)
            out["removed"].append(name)
    profile.expense_categories = sorted(kept, key=str.casefold)
    profile.save(update_fields=["expense_categories"])
    return out


def clean_own_category(user, name) -> str:
    """A made-up category as it is kept: tidy, spelled as the user spelled it
    before ("coffee" is their "Coffee"), and empty when it is just one of the
    fixed categories."""
    name = " ".join(str(name or "").split())[:40]
    if not name:
        return ""
    fixed = {str(v).casefold() for pair in Expense.Kind.choices for v in pair}
    if name.casefold() in fixed:
        return ""
    for known in own_categories(user):
        if known.casefold() == name.casefold():
            return known
    return name[:1].upper() + name[1:]


def fixed_category(name) -> str:
    """The fixed category a name stands for ("Food" or "food"), or ""."""
    said = " ".join(str(name or "").split()).casefold()
    for key, label in Expense.Kind.choices:
        if said in (key, str(label).casefold()):
            return key
    return ""

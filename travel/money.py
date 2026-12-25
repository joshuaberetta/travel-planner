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
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import requests
from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Exists, OuterRef, Q
from django.utils import timezone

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
    # Your part of a cost in a shared pot: (pot's title, pot's code, cost id).
    pot: tuple | None = None
    # What the card was charged, when known: (amount, currency). Counted
    # instead of a rate.
    charged: tuple | None = None
    trip_id: int | None = None
    planned_home: Decimal | None = None
    actual_home: Decimal | None = None
    converted: bool = True

    @property
    def category_label(self) -> str:
        return Expense.Kind(self.category).label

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


def expense_rows(expenses) -> list[Row]:
    expenses = (
        expenses.select_related("stay", "booking")
        .prefetch_related("receipts")
        .annotate(n_split=Count("split_with"))
    )
    return [
        Row(
            description=e.description,
            category=e.category,
            date=e.date,
            currency=e.currency,
            planned=e.planned,
            actual=e.actual,
            is_work=e.is_work,
            claim=e.claim,
            share=Decimal(1) / (1 + e.n_split),
            charged=(e.charged, e.charged_currency) if e.charged and e.charged_currency else None,
            expense=e,
            trip_id=e.trip_id or (e.stay.trip_id if e.stay_id else None),
        )
        for e in expenses
    ]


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
        )
        for b in bookings
        if b.currency
    ]


def _in_pot():
    """Costs that count in a shared pot: not payments, not removed."""
    from .models_costs import TripCost

    return TripCost.objects.filter(trip__pot=True, is_payment=False, deleted_at__isnull=True)


def pot_rows(user, trip=None) -> list[Row]:
    """Your share of each cost in the shared pots you are in: each counts
    once, as what it cost you, whoever paid. For one trip: only the costs
    that are the price of a booking of yours on that trip."""
    from .models_costs import TripCostShare

    shares = TripCostShare.objects.filter(
        member__user=user, cost__in=_in_pot(), amount__gt=0
    ).select_related("cost__trip", "cost__booking__stay")
    if trip is not None:
        shares = shares.filter(
            Q(cost__booking__trip=trip) | Q(cost__booking__stay__trip=trip),
            cost__booking__owner=user,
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
                date=c.date,
                currency=code,
                planned=None,
                actual=amount,
                is_work=False,
                # A pot that has ended still counts as what you spent; it has no page.
                pot=(c.trip.title, c.trip.code if c.trip.shared else "", c.pk),
                trip_id=(b.trip_id or (b.stay.trip_id if b.stay_id else None)) if b else None,
            )
        )
    return rows


def of_kind(rows: list[Row], kind: str | None) -> list[Row]:
    """Only the rows of one kind (personal, shared or work); all for none."""
    return [r for r in rows if r.kind == kind] if kind in KINDS else rows


def rows_for(user, start: date | None = None, end: date | None = None, trip=None) -> list[Row]:
    expenses = Expense.objects.filter(owner=user)
    bookings = Booking.objects.filter(owner=user)
    if trip is not None:
        expenses = expenses.filter(models_q_trip(trip))
        bookings = bookings.filter(models_q_trip(trip))
    rows = expense_rows(expenses) + booking_rows(user, bookings) + pot_rows(user, trip)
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
        planned = convert(r.planned, r.currency, currency, r.date, memo)
        actual = convert(r.actual, r.currency, currency, r.date, memo)
        if r.charged and r.actual is not None:
            # What the card was charged is known: count that, not a rate.
            actual = convert(r.charged[0], r.charged[1], currency, r.date, memo)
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
            (t.by_category, r.category),
            (t.by_month, r.date.replace(day=1)),
            (t.by_trip, r.trip_id),
        ):
            bucket[key][0] += p
            bucket[key][1] += a
    return t


# --- Settling up -----------------------------------------------------------------


@dataclass
class Balance:
    person: object  # Person
    amount: Decimal  # > 0: they owe you; < 0: you owe them
    expense_ids: list = field(default_factory=list)

    @property
    def owes_you(self) -> bool:
        return self.amount > 0

    @property
    def size(self) -> Decimal:
        return abs(self.amount)


def balances(user, currency: str) -> tuple[list[Balance], int]:
    """Who owes whom from split expenses not yet settled, in `currency`.
    You paid: each person you split with owes you their share. They paid
    and split it with you: you owe them yours. Returns (balances,
    expenses left out for want of a rate)."""
    me = user.person.pk
    expenses = (
        Expense.objects.filter(owner=user, actual__isnull=False, split_with__isnull=False)
        .distinct()
        .select_related("paid_by")
        .prefetch_related("split_with", "settled_with")
    )
    out: dict = {}
    memo, missing = {}, 0
    for e in expenses:
        others = list(e.split_with.all())
        settled = {p.pk for p in e.settled_with.all()}
        open_ = [p for p in others if p.pk not in settled]
        if e.paid_by_id == me:
            owing = open_
        elif e.paid_by_id in {p.pk for p in open_}:
            owing = None  # you owe the payer
        else:
            continue  # settled, or between others
        amount = convert(e.actual, e.currency, currency, e.date, memo)
        if amount is None:
            missing += 1
            continue
        share = amount / (len(others) + 1)
        if owing is not None:
            for p in owing:
                b = out.setdefault(p.pk, Balance(p, Decimal(0)))
                b.amount += share
                b.expense_ids.append(e.pk)
        else:
            b = out.setdefault(e.paid_by_id, Balance(e.paid_by, Decimal(0)))
            b.amount -= share
            b.expense_ids.append(e.pk)
    result = []
    for b in out.values():
        b.amount = _money(b.amount)
        if b.amount:
            result.append(b)
    return sorted(result, key=lambda b: (-abs(b.amount), b.person.name)), missing

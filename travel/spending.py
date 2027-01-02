"""One summary of a person's money, read by the Money page, by Home and by the
connector: what was spent, what comes back and who owes whom. They turn it
into their own words; none of them works a figure out again.

Everything here is plain values: no text for the page, no links."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db.models.functions import ExtractYear

from . import given as for_others
from . import loans, money, work
from .models import Booking, Expense


@dataclass
class Owed:
    """What comes back to the user: costs someone pays back, money lent, and
    what friends owe from split costs. What the user owes is never taken off."""

    claims: list  # money.Row: what is left of each, one row per expense
    totals: money.Totals  # of the claims
    lent: list  # loans.State, also the ones that are done
    friends: Decimal  # owed from split costs
    by: dict  # {who pays it back ("" when not said): amount}; friends not in it

    @property
    def total(self) -> Decimal:
        return self.totals.owed + _left(self.lent) + self.friends


@dataclass
class Overview:
    rows: list  # money.Row, oldest first
    all_totals: money.Totals  # of the three kinds together
    totals: money.Totals  # of the kind asked for
    work_owed: Decimal  # of `all_totals.owed`, what is for work
    balances: list  # money.Balance, all years
    balances_missing: int  # split costs left out for want of a rate

    @property
    def back(self) -> Decimal:
        """Of these rows, what is paid back or has been."""
        return sum(
            (r.actual_home for r in self.rows if r.converted and r.comes_back and r.actual_home),
            Decimal(0),
        )


def _left(lent) -> Decimal:
    return sum((s.left_home or 0 for s in lent), Decimal(0))


def split_owed(balances) -> Decimal:
    """What people owe the user from split costs."""
    return sum((b.amount for b in balances if b.owes_you), Decimal(0))


def split_owing(balances) -> Decimal:
    """What the user owes people from split costs. Never netted with the other."""
    return sum((b.size for b in balances if not b.owes_you), Decimal(0))


def _rows(user, start, end, trip, bucket, by_use, claim, given) -> list:
    if given:
        rows = money.expense_rows(for_others.expenses(user, start, end))
        return sorted(rows, key=lambda r: (r.date, r.description))
    if claim:
        return money.expense_rows(Expense.objects.filter(owner=user, claim=claim), only_work=True)
    return money.rows_for(user, start, end, trip=trip, by_use=by_use, bucket=bucket)


def overview(
    user,
    start: date | None = None,
    end: date | None = None,
    *,
    trip=None,
    bucket=None,
    by_use: bool = False,
    claim: str = "",
    given: bool = False,
    kind: str = "",
) -> Overview:
    """What was spent, and who owes whom. Between two days, for a trip or in
    one named budget; or only the costs with one `claim` state, or only those
    `given` to others. `kind` narrows the rows to personal, shared or work."""
    home = user.profile.home_currency
    rows = _rows(user, start, end, trip, bucket, by_use, claim, given)
    all_totals = money.total(rows, home)
    # Under Work, only what is for work: a friend's share to ask back is not.
    work_owed = money.total([r for r in rows if r.is_work and r.owed_back], home).owed
    if kind:
        rows = money.of_kind(rows, kind)
    balances, missing = money.balances(user, home)
    return Overview(
        rows=rows,
        all_totals=all_totals,
        totals=money.total(rows, home) if kind else all_totals,
        work_owed=work_owed,
        balances=balances,
        balances_missing=missing,
    )


def _by_payer(rows, lent=()) -> dict:
    """A cost paid for a business and money lent to it stand under one name."""
    sums: dict = {}
    for s in lent:
        if s.left_home:
            sums[s.loan.to] = sums.get(s.loan.to, Decimal(0)) + s.left_home
    for r in rows:
        if r.owed_back and r.expense and r.converted:
            name = work.payer(r.expense)
            sums[name] = sums.get(name, Decimal(0)) + (r.actual_home or Decimal(0))
    return sums


def owed(user, balances=None, only_work: bool = False) -> Owed:
    """Everything still owed to the user, also from earlier years. With
    `only_work`, the work costs alone. `balances` when they are known already."""
    home = user.profile.home_currency
    claims, totals = money.owed(user, home)
    if only_work:
        claims = [r for r in claims if r.is_work]
        return Owed(claims, money.total(claims, home), [], Decimal(0), _by_payer(claims))
    if balances is None:
        balances = money.balances(user, home)[0]
    lent = loans.states(user)
    return Owed(claims, totals, lent, split_owed(balances), _by_payer(claims, lent))


def owed_in(found: Overview) -> Owed:
    """What is owed back among these rows alone: of a trip, a budget, a claim."""
    # Spread over months, an expense is still one thing to claim.
    claims, seen = [], set()
    for r in found.rows:
        if r.owed_back and r.expense and r.expense.pk not in seen:
            seen.add(r.expense.pk)
            claims.append(r.whole or r)
    return Owed(claims, found.all_totals, [], Decimal(0), _by_payer(found.rows))


def years(user) -> set:
    """The years there is anything in: paid, booked, or what it was for."""
    expenses = Expense.objects.filter(owner=user)
    out = set(expenses.annotate(y=ExtractYear("date")).values_list("y", flat=True).distinct())
    out |= {b.local_start.year for b in Booking.objects.filter(owner=user, cost__isnull=False)}
    for first, last in expenses.filter(covers_to__isnull=False).values_list(
        "covers_from", "covers_to"
    ):
        out |= set(range(first.year, last.year + 1))
    return out

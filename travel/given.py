"""Spending on other people: a treat, a gift, a donation.

It is the user's own spending like any other: it keeps its category, counts
once in every total and budget, and is never shown as owed. This only adds
up how much of it was for someone else. Only the user sees it: the person
treated is never told, and nothing here is shown to followers.
"""

from datetime import date
from decimal import Decimal

from django.utils import timezone

from . import money
from .models import Expense

CENT = Decimal("0.01")


def lost_part(e: Expense) -> Decimal:
    """The others' parts of a split that won't come back, in its currency."""
    others = list(e.split_with.all())
    s = money.split_of(e, others)
    if s is None or not money._paid_by_owner(e):
        return Decimal(0)
    lost = sum((s.each[p.pk] for p in e.lost_with.all() if p.pk in s.each), Decimal(0))
    return lost + s.unnamed * min(e.split_unnamed_lost, s.n_unnamed)


def amount_of(e: Expense) -> Decimal:
    """How much of an expense was for others, in its own currency. Nothing
    once it is to be paid back: it is then owed, not given."""
    if not e.given or not e.actual or e.actual <= 0 or e.claim:
        return Decimal(0)
    own = e.actual * money.own_share(e)  # never more than the user's own spending
    if e.given_amount is not None:
        return min(e.given_amount, own)  # typed: it stays as typed
    if e.given == Expense.Given.TREAT and e.given_table and e.given_treated:
        return min(from_count(e.actual, e.given_treated, e.given_table), own)
    if e.given == Expense.Given.TREAT:
        # A split whose others won't pay: their parts are the treat.
        lost = lost_part(e)
        if lost > 0:
            return min(lost, own)
    return own


def from_count(actual: Decimal, treated: int, table: int) -> Decimal:
    """“4 of us, my treat”: the equal parts of the people treated."""
    return (actual * treated / table).quantize(CENT)


def _home(e: Expense, home: str) -> Decimal | None:
    part = amount_of(e)
    if part <= 0:
        return Decimal(0)
    if e.charged and e.charged_currency == home and e.actual:
        return (e.charged * part / e.actual).quantize(CENT)  # what the card was charged
    return money.convert(part, e.currency, home, e.date)


def expenses(user, start: date | None = None, end: date | None = None):
    found = Expense.objects.filter(owner=user, claim="").exclude(given="")
    if start:
        found = found.filter(date__gte=start)
    if end:
        found = found.filter(date__lte=end)
    return found.prefetch_related("split_with", "lost_with").order_by("-date", "-pk")


def totals(user, home: str, year: int | None = None) -> dict:
    """This month's and the year's, in the home currency, by kind. The month
    is only given for the year we are in."""
    today = timezone.localdate()
    year = year or today.year
    kinds = [k for k, _label in Expense.Given.choices]
    out = {
        "year": dict.fromkeys(kinds, Decimal(0)),
        "month": dict.fromkeys(kinds, Decimal(0)),
        "not_converted": 0,
    }
    for e in expenses(user, date(year, 1, 1), date(year, 12, 31)):
        value = _home(e, home)
        if value is None:
            out["not_converted"] += 1
            continue
        out["year"][e.given] += value
        if year == today.year and e.date.month == today.month:
            out["month"][e.given] += value
    out["year_total"] = sum(out["year"].values(), Decimal(0))
    out["month_total"] = sum(out["month"].values(), Decimal(0)) if year == today.year else None
    return out


def make_treat(user, expense: Expense) -> bool:
    """Parts that won't be paid back, counted as a treat from now on. They
    were the user's own spending already: no total changes."""
    if expense.owner_id != user.pk or expense.given or lost_part(expense) <= 0:
        return False
    expense.given, expense.given_amount = Expense.Given.TREAT, None
    expense.given_table = expense.given_treated = None
    expense.save(update_fields=["given", "given_amount", "given_table", "given_treated"])
    return True

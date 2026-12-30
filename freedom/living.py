"""What the user's life costs a month, from Vagemo's own budget and spending.
The only place here that reads them, and only through what travel has already."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from travel import budgets, money

FEWEST, MOST = 3, 12  # whole months for an average


@dataclass
class Spent:
    average: Decimal | None  # over `months` whole months; None with fewer than three
    months: int
    last: Decimal | None  # last month's
    partly: bool  # some costs had no exchange rate and are not in it


def monthly_budget(user, currency: str, today: date) -> Decimal | None:
    """The overall figure for every month. Budgets by category alone are not one."""
    line = next(
        (b for b in budgets.monthly(user, today) if not b.category and not b.own_category), None
    )
    return line and money.convert(line.amount, line.currency, currency, today)


def spending(user, currency: str, today: date) -> Spent:
    """What was really spent: the user's own share, by the days it was for.
    Named budgets and costs that are paid back are left out, as in Money. The
    average starts at the first month with any spending, a year back at most."""
    this = today.replace(day=1)
    months, cursor = [], this
    for _n in range(MOST):
        cursor = (cursor - timedelta(days=1)).replace(day=1)
        months.insert(0, cursor)
    rows = money.rows_for(user, months[0], this - timedelta(days=1), by_use=True)
    totals = money.total(rows, currency)
    spent = {m: totals.by_month[m][1] if m in totals.by_month else Decimal(0) for m in months}
    while months and spent[months[0]] <= 0:
        months.pop(0)
    average = None
    if len(months) >= FEWEST:
        average = money._money(sum((spent[m] for m in months), Decimal(0)) / len(months))
    return Spent(
        average, len(months), spent[months[-1]] if months else None, totals.not_converted > 0
    )

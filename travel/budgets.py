"""Budgets, kept light: a figure for a trip or for every month, overall and
optionally per category, held against what the money pages already count.

The rules, in one place:
- Spending is the user's own share, at each day's rate; work costs that are
  paid back stay out. As everywhere else in Money.
- A month is read by the days things are for (rent paid ahead lands in its
  months); a trip counts everything on it, whenever it was paid.
- A category of the user's own ("Coffee") counts inside the category its
  expenses are filed under ("Eating out") and can have a line of its own.
  The overall figure counts every cost once.
- Where a budget is set it is the budget: "planned" amounts on single
  expenses are not added on top. Without one, they add up as before.
- A trip's budget and the monthly one are two views of the same spending,
  never added together.
- Changing the monthly budget starts a new line from this month: past
  months keep the figure they had.
"""

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from . import money, trips
from .currencies import CURRENCIES
from .models import Expense
from .models_budget import Budget
from .services import ServiceError

NEAR = Decimal("0.8")  # "nearly used" from here
MAX_LINES = 30
ZERO = Decimal(0)


class BudgetError(ServiceError):
    pass


def month_of(day: date | None = None) -> date:
    return (day or timezone.localdate()).replace(day=1)


def _month_end(month: date) -> date:
    return month.replace(day=calendar.monthrange(month.year, month.month)[1])


# --- What is set -----------------------------------------------------------------


def monthly(user, month: date | None = None) -> list[Budget]:
    """The monthly lines that hold in `month`: for each, the latest change
    made in or before it."""
    month = month_of(month)
    latest = {}
    for line in Budget.objects.filter(owner=user, trip__isnull=True, starts__lte=month).order_by(
        "starts", "pk"
    ):
        latest[(line.category, line.own_category.casefold())] = line
    return _sorted([line for line in latest.values() if line.amount is not None])


def for_trip(user, trip) -> list[Budget]:
    return _sorted(Budget.objects.filter(owner=user, trip=trip, amount__isnull=False))


def _sorted(lines) -> list[Budget]:
    order = {key: n for n, key in enumerate(Expense.Kind.values)}
    return sorted(
        lines,
        key=lambda b: (
            bool(b.key),
            bool(b.own_category),
            order.get(b.category, 0),
            b.own_category.casefold(),
        ),
    )


def trips_with(user) -> list:
    """The user's trips that have a budget, newest first."""
    ids = (
        Budget.objects.filter(owner=user, trip__isnull=False, amount__isnull=False)
        .values_list("trip_id", flat=True)
        .distinct()
    )
    from .models import Trip

    return list(Trip.objects.filter(owner=user, pot=False, pk__in=ids).order_by("-pk"))


# --- Saving ----------------------------------------------------------------------


def _amount(value) -> Decimal:
    try:
        amount = Decimal(str(value).replace(",", ".").strip())
    except (ArithmeticError, ValueError):
        raise BudgetError(_("A budget is an amount, such as 300.")) from None
    if not amount.is_finite() or amount <= 0 or amount >= Decimal("1e10"):
        raise BudgetError(_("A budget is an amount above zero."))
    return money._money(amount)


def _currency(user, value) -> str:
    code = str(value or "").strip().upper() or user.profile.home_currency
    if code not in CURRENCIES:
        raise BudgetError(_("%(code)s is not a currency we know.") % {"code": code})
    return code


def category_of(user, name) -> tuple[str, str]:
    """What a name stands for: (fixed category, own category). Both empty
    for the overall budget."""
    name = " ".join(str(name or "").split())
    if not name:
        return "", ""
    fixed = money.fixed_category(name)
    if fixed:
        return fixed, ""
    own = money.clean_own_category(user, name)
    if not own:
        raise BudgetError(_("Say which category the budget is for."))
    return "", own


@transaction.atomic
def save_line(user, amount, currency="", category="", trip=None) -> Budget:
    """Set one line: the overall budget, or one category's."""
    fixed, own = category_of(user, category)
    amount, currency = _amount(amount), _currency(user, currency)
    if trip is not None:
        line, _made = Budget.objects.update_or_create(
            owner=user,
            trip=trip,
            category=fixed,
            own_category=own,
            defaults={"amount": amount, "currency": currency},
        )
        return line
    held = len(monthly(user))
    line, made = Budget.objects.update_or_create(
        owner=user,
        trip=None,
        category=fixed,
        own_category=own,
        starts=month_of(),
        defaults={"amount": amount, "currency": currency},
    )
    if made and held >= MAX_LINES:
        raise BudgetError(_("That is as many budget lines as fit. Remove one first."))
    return line


@transaction.atomic
def remove_line(user, category="", trip=None) -> bool:
    """Take one line away. A monthly one stops with this month; what it was
    in earlier months stays."""
    fixed, own = category_of(user, category)
    if trip is not None:
        gone, _by = Budget.objects.filter(
            owner=user, trip=trip, category=fixed, own_category__iexact=own
        ).delete()
        return bool(gone)
    if not any(
        b.category == fixed and b.own_category.casefold() == own.casefold() for b in monthly(user)
    ):
        return False
    this = month_of()
    mine = Budget.objects.filter(
        owner=user, trip__isnull=True, category=fixed, own_category__iexact=own
    )
    mine.filter(starts=this).delete()
    if mine.exists():  # it held in earlier months: stop it from this one
        Budget.objects.create(
            owner=user,
            category=fixed,
            own_category=own,
            starts=this,
            amount=None,
            currency=mine.order_by("-starts").first().currency,
        )
    return True


@transaction.atomic
def save_all(user, lines, currency="", trip=None) -> list[Budget]:
    """The whole budget as the page sends it: every line given is set, and
    every line not given goes. `lines` are (category name, amount) pairs,
    the overall one with an empty name."""
    currency = _currency(user, currency)
    wanted = {}
    for name, amount in lines:
        if amount is None or str(amount).strip() == "":
            continue
        wanted[category_of(user, name)] = _amount(amount)
    if len(wanted) > MAX_LINES:
        raise BudgetError(_("That is as many budget lines as fit. Remove one first."))
    have = for_trip(user, trip) if trip is not None else monthly(user)
    for line in have:
        if not any(
            line.category == fixed and line.own_category.casefold() == own.casefold()
            for fixed, own in wanted
        ):
            remove_line(user, line.key, trip)
    for (fixed, own), amount in wanted.items():
        save_line(user, amount, currency, own or fixed, trip)
    return for_trip(user, trip) if trip is not None else monthly(user)


# --- What is left ----------------------------------------------------------------


@dataclass
class Line:
    key: str  # "" overall, a fixed category, or the user's own name
    label: str
    amount: Decimal
    spent: Decimal = ZERO  # up to today
    booked: Decimal = ZERO  # already paid or booked for days still to come
    inside: str = ""  # an own category counted inside this fixed one, which has a line too
    rest: bool = False  # "everything else": the overall budget less its categories

    @property
    def left(self) -> Decimal:
        return self.amount - self.spent - self.booked

    @property
    def over(self) -> bool:
        return self.left < 0

    @property
    def near(self) -> bool:
        used = self.spent + self.booked
        return not self.over and self.amount > 0 and used >= self.amount * NEAR


@dataclass
class Status:
    currency: str
    lines: list = field(default_factory=list)  # overall first, when there is one
    days_left: int = 0  # of a month or trip that is running or still to come
    per_day: Decimal | None = None  # of what is left overall (or of the first line)
    not_converted: int = 0
    month: date | None = None
    trip: object = None
    # The categories add up to more than the overall budget.
    over_allocated: Decimal = ZERO

    @property
    def overall(self):
        return next((line for line in self.lines if not line.key and not line.rest), None)

    @property
    def signs(self) -> list:
        """The lines nearly used or passed: what the quiet sign is about."""
        return [line for line in self.lines if line.over or line.near]


def _label(line: Budget) -> str:
    if line.own_category:
        return line.own_category
    if line.category:
        return str(Expense.Kind(line.category).label)
    return ""


def _parents(user, names) -> dict:
    """The fixed category each of the user's own is filed under, going by
    their latest expense with it."""
    out = {}
    for name in names:
        latest = (
            Expense.objects.filter(owner=user, own_category__iexact=name)
            .order_by("-date", "-pk")
            .values_list("category", flat=True)
            .first()
        )
        if latest:
            out[name.casefold()] = latest
    return out


def status(user, trip=None, month: date | None = None, lines=None) -> Status | None:
    """The budget for a trip, or for a month, against what was spent. None
    when no budget is set."""
    today = timezone.localdate()
    if trip is not None:
        lines = for_trip(user, trip) if lines is None else lines
    else:
        month = month_of(month)
        lines = monthly(user, month) if lines is None else lines
    if not lines:
        return None
    currency = lines[0].currency
    if trip is not None:
        rows = money.rows_for(user, trip=trip)
    else:
        rows = money.rows_for(user, month, _month_end(month), by_use=True)
    totals = money.total(rows, currency)
    out = Status(currency=currency, month=None if trip else month, trip=trip)
    out.not_converted = totals.not_converted
    counted = [r for r in rows if r.converted and not r.comes_back and r.actual_home]
    fixed = {b.category for b in lines if b.category and not b.own_category}
    own = {b.own_category.casefold() for b in lines if b.own_category}
    parents = _parents(user, [b.own_category for b in lines if b.own_category])

    def add(line: Line, matches) -> None:
        for r in counted:
            if matches(r):
                if r.date > today:
                    line.booked += r.actual_home
                else:
                    line.spent += r.actual_home

    allocated = ZERO
    for b in lines:
        amount = b.amount
        if b.currency != currency:
            amount = money.convert(amount, b.currency, currency, today)
            if amount is None:
                out.not_converted += 1
                continue
            amount = money._money(amount)
        line = Line(key=b.key, label=_label(b), amount=amount)
        if b.own_category:
            name = b.own_category.casefold()
            add(line, lambda r, name=name: r.own.casefold() == name)
            parent = parents.get(name, "")
            if parent in fixed:
                line.inside = str(Expense.Kind(parent).label)
        elif b.category:
            add(line, lambda r, key=b.category: r.category == key)
        else:
            add(line, lambda r: True)
        if line.key and not line.inside:
            allocated += line.amount
        out.lines.append(line)
    # One of the user's own sits right under the category it is counted inside.
    nested = [line for line in out.lines if line.inside]
    for line in nested:
        out.lines.remove(line)
    for line in reversed(nested):
        at = next(n for n, parent in enumerate(out.lines) if parent.label == line.inside)
        out.lines.insert(at + 1, line)
    overall = out.overall
    if overall and len(out.lines) > 1:
        if allocated > overall.amount:
            out.over_allocated = allocated - overall.amount
        rest = Line(
            key="",
            label=_("Everything else"),
            amount=max(overall.amount - allocated, ZERO),
            rest=True,
        )
        add(rest, lambda r: r.category not in fixed and r.own.casefold() not in own)
        if rest.amount or rest.spent or rest.booked:
            out.lines.append(rest)
    # About so much a day for the days still to come.
    first = overall or out.lines[0] if out.lines else None
    if trip is not None:
        summary = trips.trip_summary(user, trip)
        start, end = summary.start, summary.end
    else:
        start, end = month, _month_end(month)
    if first and start and end and end >= today:
        out.days_left = (end - max(start, today)).days + 1
        if first.left > 0:
            out.per_day = money._money(first.left / out.days_left)
    return out


def touched(user, expense) -> list[dict]:
    """After an expense is saved: what is left in the budgets it counts
    against, this month's and its trip's."""
    out = []
    trip = expense.trip or (expense.stay.trip if expense.stay_id else None)
    views = [(None, month_of(expense.date))]
    if trip is not None:
        views.append((trip, None))
    for a_trip, month in views:
        state = status(user, trip=a_trip, month=month)
        if state is None:
            continue
        for line in state.lines:
            hit = (
                (not line.key and not line.rest)
                or line.key == expense.category
                or (expense.own_category and line.key.casefold() == expense.own_category.casefold())
            )
            if hit:
                out.append(
                    {
                        "budget": a_trip.title if a_trip else month.strftime("%Y-%m"),
                        "for": line.label or "everything",
                        "left": str(line.left),
                        "currency": state.currency,
                        **({"over": True} if line.over else {}),
                    }
                )
    return out


# --- A figure to start from ------------------------------------------------------


def _round(amount: Decimal) -> Decimal:
    step = Decimal(50) if amount >= 1000 else Decimal(10) if amount >= 100 else Decimal(5)
    return max((amount / step).quantize(Decimal(1)) * step, step)


def suggest_monthly(user, currency: str) -> dict:
    """What the last three whole months came to on average, overall and per
    category, rounded. Empty unless two of them had spending."""
    this = month_of()
    months = []
    cursor = this
    for _n in range(3):
        cursor = (cursor - timedelta(days=1)).replace(day=1)
        months.append(cursor)
    sums, used = {}, 0
    for month in months:
        totals = money.total(money.rows_for(user, month, _month_end(month), by_use=True), currency)
        if totals.actual > 0:
            used += 1
        sums[""] = sums.get("", ZERO) + totals.actual
        for key, (_planned, actual) in totals.by_category.items():
            sums[key] = sums.get(key, ZERO) + actual
    if used < 2:
        return {}
    return {key: _round(value / used) for key, value in sums.items() if value > 0}


def suggest_trip(user, trip, currency: str) -> Decimal | None:
    """The trip's planned lines added up: what they had in mind already."""
    planned = money.total(money.rows_for(user, trip=trip), currency).planned
    return money._money(planned) if planned > 0 else None


def export_for(user) -> dict:
    return {
        "budgets": [
            {
                "for": b.trip.title if b.trip_id else "every month",
                "category": b.key,
                "amount": str(b.amount) if b.amount is not None else None,
                "currency": b.currency,
                "from": b.starts.isoformat() if b.starts else None,
            }
            for b in Budget.objects.filter(owner=user).select_related("trip")
        ]
    }


# --- For the pages ---------------------------------------------------------------


def edit_url(trip=None) -> str:
    from .pages import url

    return url("budget") + (f"?trip={trip.pk}" if trip is not None else "")


def card(user, trip=None) -> dict:
    """The budget as Money and the trip page show it: a bar per line. With
    no budget set, only where to set one."""
    from .dates import write
    from .pagedata import amount

    state = status(user, trip=trip)
    out = {"edit_url": edit_url(trip), "lines": [], "trip": trip is not None}
    if state is None:
        return out

    def part(value: Decimal, whole: Decimal) -> int:
        if whole <= 0:
            return 100 if value > 0 else 0
        return max(0, min(100, round(value / whole * 100)))

    def row(line: Line) -> dict:
        spent = part(line.spent, line.amount)
        return {
            "key": "rest" if line.rest else line.key,
            "label": line.label,
            "overall": not line.key and not line.rest,
            "amount": amount(line.amount),
            "spent": amount(line.spent),
            "booked": amount(line.booked) if line.booked else "",
            "left": amount(abs(line.left)),
            "over": line.over,
            "near": line.near,
            "inside": line.inside,
            "spent_part": spent,
            "booked_part": min(part(line.booked, line.amount), 100 - spent),
        }

    out |= {
        "currency": state.currency,
        "month": write(state.month, "F") if state.month else "",
        "lines": [row(line) for line in state.lines],
        "per_day": amount(state.per_day) if state.per_day else "",
        "days_left": state.days_left,
        "not_converted": state.not_converted,
        "over_allocated": amount(state.over_allocated) if state.over_allocated else "",
    }
    return out


def in_totals(totals: dict, spent: Decimal, user, trip, home: str) -> dict:
    """A trip's money cards with its budget in place of the planned lines
    added up: where a budget is set, it is the budget."""
    from .pagedata import amount

    overall = next((b for b in for_trip(user, trip) if not b.key), None)
    if overall is None:
        return totals
    budget = money.convert(overall.amount, overall.currency, home, timezone.localdate())
    if budget is None:
        return totals
    budget = money._money(budget)
    return {
        **totals,
        "planned": amount(budget),
        "has_budget": True,
        "over_budget": spent > budget,
        "over": amount(spent - budget),
        "remaining": amount(budget - spent),
    }

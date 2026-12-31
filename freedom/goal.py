"""The freedom goal: an amount to have, and when it could be there.

One plain sum from the user's own numbers, at a low and at a high return, both
after inflation. No chances and nothing at random. `reach` and `needed` are all
the arithmetic there is."""

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from travel import money
from travel.amounts import read_ratio

from . import checks, living, seal, worth
from .checks import CENT, Problems, _said, _signed, text
from .models import Goal, GoalTarget
from .worth import WorthError

FAR = 600  # months: fifty years
OLD = 45  # days after which a check is called old
ZERO = Decimal(0)


# --- The arithmetic ----------------------------------------------------------------


def monthly_rate(yearly) -> Decimal:
    """From percent a year to a part a month."""
    return (1 + Decimal(yearly) / 100) ** (Decimal(1) / 12) - 1


def path(now, monthly, yearly, months: int):
    """What there is after each month: it grows, then the month's amount is added."""
    rate, have = monthly_rate(yearly), Decimal(now)
    for _n in range(months):
        have = have * (1 + rate) + monthly
        yield have


def reach(now, monthly, target, yearly) -> int | None:
    """The first month the target is there: 0 for now, None after fifty years."""
    if now >= target:
        return 0
    for n, have in enumerate(path(now, monthly, yearly, FAR), 1):
        if have.quantize(CENT) >= target:
            return n
    return None


def needed(now, target, yearly, months: int) -> Decimal | None:
    """What to put in each month to be there after so many. 0 when it gets
    there by itself."""
    if months < 1:
        return None
    rate = monthly_rate(yearly)
    grown = (1 + rate) ** months
    if rate == 0:
        each = (target - now) / months
    else:
        each = (target - now * grown) * rate / (grown - 1)
    return max(each, ZERO).quantize(CENT)


def later(day: date, months: int) -> date:
    n = day.year * 12 + day.month - 1 + months
    year, month = n // 12, n % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def whole_months(start: date, end: date) -> int:
    n = (end.year - start.year) * 12 + end.month - start.month
    return n if end >= later(start, n) else n - 1


# --- The user's goal ----------------------------------------------------------------


def current(user) -> Goal | None:
    return Goal.objects.filter(owner=user, closed__isnull=True).first()


def _percent(value) -> Decimal | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    said = str(value).strip().rstrip("%\u066a").strip()
    minus = said[:1] in ("-", "\u2212")
    found = read_ratio(said[1:] if minus else said)
    if found is None or found > 100:
        return None
    return (-found if minus else found).quantize(CENT)


@transaction.atomic
def save(user, **given) -> Goal:
    """Set the goal, or change it: what isn't given stays, and empty text
    clears what may be empty. A change of the target is kept with its day."""
    seal.before_saving()
    get_user_model().objects.select_for_update().get(pk=user.pk)
    goal = current(user)
    new = goal is None
    if new:
        goal = Goal(owner=user, currency=user.profile.home_currency)
    before, wrong, today = goal.amount, {}, timezone.localdate()

    def take(key, needs, check, words, read=_signed):
        value = given.get(key)
        if value is None and not (new and needs):
            return
        if not _said(value):
            if needs:
                wrong[key] = words
            else:
                setattr(goal, key, None)
            return
        found = read(value)
        if found is None or not check(found):
            wrong[key] = words
        else:
            setattr(goal, key, found.quantize(CENT))

    amount = _("Write an amount, such as 250.")
    take("amount", True, lambda n: n > 0, amount)
    take("monthly", True, lambda n: n >= 0, amount)
    take("living", False, lambda n: n > 0, amount)
    take("income", False, lambda n: n >= 0, amount)
    rate = _("Write a percentage between -20 and 20.")
    for key in ("low", "high"):
        take(key, True, lambda n: -20 <= n <= 20, rate, _percent)
    share = _("Write a percentage above 0, up to 20.")
    take("share", False, lambda n: 0 < n <= 20, share, _percent)
    if not {"low", "high"} & set(wrong) and goal.low > goal.high:
        wrong["high"] = _("The high return is below the low one.")
    if given.get("target_date") is not None:
        try:
            day = worth._day(given["target_date"])
        except WorthError as exc:
            wrong["target_date"] = str(exc)
        else:
            if day and day != goal.target_date and day <= today:
                wrong["target_date"] = _("Choose a day that is still to come.")
            goal.target_date = day
    if wrong:
        raise Problems(wrong)
    goal.save()
    if goal.amount != before:
        GoalTarget.objects.update_or_create(goal=goal, date=today, defaults={"amount": goal.amount})
    return goal


def close(user) -> None:
    """Put the goal aside. It stays in the download, and a new one can start."""
    goal = current(user)
    if goal is None:
        raise WorthError(_("There is no goal to close."))
    Goal.objects.filter(pk=goal.pk).update(closed=timezone.localdate())


def remove(user, pk) -> None:
    """Delete one that was closed."""
    if not str(pk).isdigit():
        raise WorthError(_("No goal of yours like that."))
    if not Goal.objects.filter(owner=user, pk=pk, closed__isnull=False).delete()[0]:
        raise WorthError(_("No goal of yours like that."))


# --- Where it stands ------------------------------------------------------------------


@dataclass
class Way:
    """The goal at one return."""

    yearly: Decimal
    months: int | None  # until it is reached, from the check
    day: date | None
    needed: Decimal | None  # each month, for the target date


@dataclass
class Standing:
    goal: Goal
    have: Decimal | None  # in the goal's currency; None with no check or no rate
    day: date | None  # of the check it is from
    age: int
    ways: list[Way]
    pays: Decimal | None  # a month, from the target
    living: Decimal | None
    living_from: str  # typed, budget, spending or ""
    budget: Decimal | None
    spent: living.Spent
    left_by_living: Decimal | None = None  # by the cost of living typed for the goal
    left_by_budget: Decimal | None = None
    left_last_month: Decimal | None = None

    @property
    def old(self) -> bool:
        return self.age > OLD


def counted(state) -> Decimal:
    """What counts towards the goal in one check, a debt with its minus."""
    return sum((here for row, here in state.rows if row.holding.counts), ZERO)


def standing(user, history=None, goal=None) -> Standing | None:
    goal = goal or current(user)
    if goal is None:
        return None
    today = timezone.localdate()
    history = checks.history(user) if history is None else history
    have = day = None
    if history:
        newest = history[-1]
        have = money.convert(counted(newest), newest.currency, goal.currency, today)
        have = None if have is None else have.quantize(CENT)
        day = newest.check.date
    ways = []
    if have is not None:
        for yearly in (goal.low, goal.high):
            n = reach(have, goal.monthly, goal.amount, yearly)
            ways.append(
                Way(
                    yearly,
                    n,
                    None if n is None else later(day, n),
                    needed(have, goal.amount, yearly, whole_months(day, goal.target_date))
                    if goal.target_date
                    else None,
                )
            )
    budget = living.monthly_budget(user, goal.currency, today)
    spent = living.spending(user, goal.currency, today)
    cost, source = next(
        (
            (n, name)
            for n, name in (
                (goal.living, "typed"),
                (budget, "budget"),
                (spent.average, "spending"),
            )
            if n is not None
        ),
        (None, ""),
    )
    out = Standing(
        goal=goal,
        have=have,
        day=day,
        age=(today - day).days if day else 0,
        ways=ways,
        pays=(goal.amount * goal.share / 100 / 12).quantize(CENT) if goal.share else None,
        living=cost,
        living_from=source,
        budget=budget,
        spent=spent,
    )
    if goal.income is not None:
        if goal.living is not None:
            out.left_by_living = (goal.income - goal.living).quantize(CENT)
        out.left_by_budget = None if budget is None else (goal.income - budget).quantize(CENT)
        out.left_last_month = None if spent.last is None else goal.income - spent.last
    return out


def line(found: Standing, history) -> list[dict]:
    """For the chart: what counted at each check, then both ways on from the
    newest, to a little after the last of them gets there or the target date."""
    goal, out, memo = found.goal, [], {}
    for state in history:
        have = money.convert(counted(state), state.currency, goal.currency, state.check.date, memo)
        if have is not None:
            out.append({"day": state.check.date, "have": have})
    if found.have is None:
        return out
    ends = [w.months for w in found.ways if w.months is not None]
    if goal.target_date:
        ends.append(whole_months(found.day, goal.target_date))
    last = min(max([*ends, 12]) + 3, FAR) if ends else 240
    ways = [list(path(found.have, goal.monthly, w.yearly, last)) for w in found.ways]
    out[-1] = {"day": found.day, "have": found.have, "low": found.have, "high": found.have}
    every = max(1, last // 60)
    for n in range(every, last + 1, every):
        out.append({"day": later(found.day, n), "low": ways[0][n - 1], "high": ways[1][n - 1]})
    return out


def as_data(found: Standing) -> dict:
    """For the connector."""
    g = found.goal
    return {
        "amount": text(g.amount),
        "currency": g.currency,
        "target_date": g.target_date.isoformat() if g.target_date else None,
        "monthly_amount_planned": text(g.monthly),
        "counts_now": text(found.have),
        "from_check_of": found.day.isoformat() if found.day else None,
        "check_is_old": found.old,
        "at_each_return": [
            {
                "yearly_return_after_inflation": text(w.yearly),
                "months_from_check": w.months,
                "reached": w.day.isoformat() if w.day else None,
                "not_within_fifty_years": w.months is None,
                "needed_each_month_for_target_date": text(w.needed),
            }
            for w in found.ways
        ],
        "yearly_share_taken_out": text(g.share),
        "target_pays_each_month": text(found.pays),
        "cost_of_living_a_month": text(found.living),
        "cost_of_living_from": found.living_from or None,
        "monthly_budget": text(found.budget),
        "average_spent_a_month": text(found.spent.average),
        "average_over_months": found.spent.months if found.spent.average is not None else 0,
        "monthly_income": text(g.income),
        "left_to_put_in_by_typed_cost_of_living": text(found.left_by_living),
        "left_to_put_in_by_budget": text(found.left_by_budget),
        "left_last_month_by_spending": text(found.left_last_month),
        "target_changes": [
            {"date": t.date.isoformat(), "amount": text(t.amount)} for t in targets(g)
        ],
        "what_this_is": "A sum from the user's own numbers, in today's money. Not advice, and "
        "returns can be negative.",
    }


def targets(goal: Goal) -> list[GoalTarget]:
    return list(goal.targets.order_by("date"))


def export_for(user) -> list[dict]:
    return [
        {
            "amount": text(g.amount),
            "currency": g.currency,
            "target_date": g.target_date.isoformat() if g.target_date else None,
            "monthly_amount_planned": text(g.monthly),
            "yearly_return_low": text(g.low),
            "yearly_return_high": text(g.high),
            "yearly_share_taken_out": text(g.share),
            "cost_of_living_a_month": text(g.living),
            "monthly_income": text(g.income),
            "closed": g.closed.isoformat() if g.closed else None,
            "target_changes": [
                {"date": t.date.isoformat(), "amount": text(t.amount)} for t in targets(g)
            ],
        }
        for g in Goal.objects.filter(owner=user).order_by("pk")
    ]


def check_is_due(user) -> bool:
    """From the first Sunday of a month until it has a check. Said on the page
    itself and nowhere else."""
    today = timezone.localdate()
    first = today.replace(day=1)
    sunday = 1 + (6 - first.weekday())
    days = checks.Check.objects.filter(owner=user)
    return today.day >= sunday and days.exists() and not days.filter(date__gte=first).exists()

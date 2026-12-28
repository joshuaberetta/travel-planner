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
- Beside the personal budget a user can keep budgets of their own, by name
  ("Business", "Wedding"): a figure for every month or one total, or no
  figure at all. An expense is in one budget, the personal one unless said,
  and counts only there: not in Money's totals, a trip's or the month's.
"""

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from . import money, trips
from .currencies import CURRENCIES
from .language import WHOLE_UNITS
from .models import Expense
from .models_budget import Bucket, Budget
from .services import NotFound, ServiceError

NEAR = Decimal("0.8")  # "nearly used" from here
MAX_LINES = 30
MAX_BUCKETS = 12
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


def trip_for(user, pk):
    """The trip a budget of the user's can be for: one of their own, or a
    group trip they have joined. Each member's budget is theirs alone."""
    from . import group
    from .models import Trip

    try:
        return trips.get_trip(user, pk)
    except NotFound:
        trip = Trip.objects.filter(pk=pk, pot=False, shared=True).first()
        if trip is None or group.membership(user, trip) is None:
            raise
        return trip


def trip_titles(user) -> dict:
    """Title by id of every trip the user's money can be on."""
    from . import group
    from .models import Trip

    out = dict(Trip.objects.filter(owner=user, pot=False).values_list("pk", "title"))
    for trip in Trip.objects.filter(pot=False, shared=True, members__user=user).distinct():
        if trip.pk not in out and group.membership(user, trip):
            out[trip.pk] = trip.title
    return out


def trip_url(user, trip) -> str:
    """The trip's page as this person may open it."""
    from .pages import url

    return url("trip_detail" if trip.owner_id == user.pk else "group_trip", trip.code)


def parents(user) -> dict:
    """For the budget form: the fixed category each of the user's own counts inside."""
    return _parents(user, money.own_categories(user))


def month_from(text) -> date | None:
    """ "2026-11" as the first of that month; None for anything else."""
    found = re.fullmatch(r"(\d{4})-(\d{2})", str(text or ""))
    if not found or not 1 <= int(found[2]) <= 12 or int(found[1]) < 2000:
        return None
    return date(int(found[1]), int(found[2]), 1)


def _months_around(month: date, earlier: bool) -> dict:
    """Links to the month before and after: never past this month."""
    out = {}
    if earlier:
        out["prev"] = (month - timedelta(days=1)).replace(day=1).strftime("%Y-%m")
    if month < month_of():
        out["next"] = (_month_end(month) + timedelta(days=1)).strftime("%Y-%m")
    return out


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


def lines_for(user, name) -> list[Budget]:
    """The budget lines that hold one of the user's own categories now: this
    month's, and any trip's."""
    said = str(name).casefold()
    trips = Budget.objects.filter(
        owner=user, trip__isnull=False, amount__isnull=False, own_category__iexact=name
    ).select_related("trip")
    return [b for b in monthly(user) if b.own_category.casefold() == said] + list(trips)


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


# What people put between thousands, besides , and . (the last is the Arabic sign).
GROUPING = " \u00a0\u202f\u2009'\u2019\u066c"
ARABIC_DIGITS = {0x0660 + i: str(i) for i in range(10)} | {0x06F0 + i: str(i) for i in range(10)}


def read_ratio(value) -> Decimal | None:
    """A rate or a number of hours as typed: "0,85" and "0.85" are the same,
    and three digits after the sign are still decimals. With both signs, or
    one more than once, it is read as an amount is."""
    text = str(value or "").strip().translate(ARABIC_DIGITS).replace("\u066b", ".")
    for sign in GROUPING:
        text = text.replace(sign, "")
    if re.fullmatch(r"\d+([.,]\d+)?", text):
        return Decimal(text.replace(",", "."))
    return read_amount(text)


def read_amount(value) -> Decimal | None:
    """An amount as people type it, in any of the app's languages: "1,500",
    "1.500", "1 500", "1500.50", "1.500,50" and "1,500.50" are all fifteen
    hundred and something. None when it can't be told what was meant.

    With both signs, the last one is the decimal sign. With one sign, three
    digits after it make it a thousands sign and one or two a decimal sign.
    """
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        text = str(value)
        return Decimal(text) if re.fullmatch(r"\d+(\.\d+)?", text) else None
    text = str(value or "").strip().translate(ARABIC_DIGITS)
    for sign in GROUPING:
        text = text.replace(sign, "")
    if "\u066b" in text:
        # The Arabic decimal sign says which part is which.
        whole, _sep, cents = text.partition("\u066b")
        whole = whole.replace(",", "").replace(".", "")
        ok = whole.isdigit() and cents.isdigit() and whole.isascii() and cents.isascii()
        return Decimal(f"{whole}.{cents}") if ok else None
    if not re.fullmatch(r"\d[\d.,]*", text) or text[-1] in ".,":
        return None
    signs = [c for c in text if c in ".,"]
    if not signs:
        return Decimal(text)
    last = signs[-1]
    other = "," if last == "." else "."
    whole, _sep, cents = text.rpartition(last)
    if other in cents:
        return None
    if other in whole or len(signs) > 1:
        # Two kinds of sign, or one kind more than once: thousands, in threes.
        if other in whole:
            groups = whole.split(other)
            if last in whole or len(cents) > 2:
                return None
        else:
            groups, cents = text.split(last), ""
        if not 1 <= len(groups[0]) <= 3 or any(len(g) != 3 for g in groups[1:]):
            return None
        return Decimal("".join(groups) + ("." + cents if cents else ""))
    if len(cents) == 3 and 1 <= len(whole) <= 3 and whole != "0":
        return Decimal(whole + cents)
    if len(cents) <= 2 or whole == "0":
        return Decimal(f"{whole}.{cents}")
    return None


def _amount(value) -> Decimal:
    amount = read_amount(value)
    if amount is None and str(value).strip().startswith("-"):
        raise BudgetError(_("A budget is an amount above zero."))
    if amount is None:
        raise BudgetError(_("Write the amount as a number, such as 300 or 1,500.50."))
    if amount <= 0:
        raise BudgetError(_("A budget is an amount above zero."))
    if amount >= Decimal("1e10"):
        raise BudgetError(_("That amount is too large for a budget."))
    return money._money(amount)


def _whole(amount, currency: str) -> None:
    """Yen and the like have no smaller unit: a budget in them is a whole amount."""
    if amount is not None and currency in WHOLE_UNITS and amount != amount.to_integral_value():
        raise BudgetError(
            _("%(code)s has no smaller unit: write a whole amount.") % {"code": currency}
        )


def _currency(user, value) -> str:
    code = str(value or "").strip().upper() or user.profile.home_currency
    if code not in CURRENCIES:
        raise BudgetError(_("%(code)s is not a currency we know.") % {"code": code})
    return code


def category_of(user, name, trip=None) -> tuple[str, str]:
    """What a name stands for: (fixed category, own category). Both empty
    for the overall budget. One the user has taken off their list still
    counts where this budget has a line for it."""
    name = " ".join(str(name or "").split())
    if not name:
        return "", ""
    fixed = money.fixed_category(name)
    if fixed:
        return fixed, ""
    known = {n.casefold(): n for n in money.own_categories(user)}
    own = known.get(name.casefold())
    if not own:
        lines = for_trip(user, trip) if trip is not None else monthly(user)
        own = next(
            (b.own_category for b in lines if b.own_category.casefold() == name.casefold()), None
        )
    if not own:
        if known:
            raise BudgetError(
                _("No category called “%(name)s”. Your own are: %(names)s.")
                % {"name": name[:40], "names": ", ".join(known.values())}
            )
        raise BudgetError(
            _("No category called “%(name)s”. Use one of the fixed ones, or add your own first.")
            % {"name": name[:40]}
        )
    return "", own


@transaction.atomic
def save_line(user, amount, currency="", category="", trip=None) -> Budget:
    """Set one line: the overall budget, or one category's."""
    fixed, own = category_of(user, category, trip)
    amount, currency = _amount(amount), _currency(user, currency)
    _whole(amount, currency)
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
    fixed, own = category_of(user, category, trip)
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
        wanted[category_of(user, name, trip)] = _amount(amount)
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
    back: Decimal = ZERO  # a named budget: costs in it that are paid back to the owner
    rest: bool = False  # "everything else": the overall budget less its categories

    @property
    def left(self) -> Decimal:
        return self.amount - self.spent - self.booked

    @property
    def over(self) -> bool:
        return self.left < 0

    @property
    def used_up(self) -> bool:
        """Exactly all of it: nothing left, nothing over."""
        return self.amount > 0 and self.left == 0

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
    # Paid in this month or on this trip and coming back: counted nowhere.
    coming_back: Decimal = ZERO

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
    out.coming_back = sum(
        (r.actual_home for r in rows if r.converted and r.owed_back and r.actual_home), ZERO
    )
    # And what friends still owe on costs split with them, as Money counts it.
    out.coming_back += sum(
        (
            r.actual_home / r.share * money.open_fraction(r.expense)
            for r in rows
            if r.expense and r.converted and r.actual_home and 0 < r.share < 1 and not r.comes_back
        ),
        ZERO,
    ).quantize(Decimal("0.01"))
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
        ],
        "named_budgets": [
            {
                "id": b.pk,
                "name": b.name,
                "for": "every month" if b.period == Bucket.Period.MONTH else "one total",
                "amount": str(b.amount) if b.amount is not None else None,
                "currency": b.currency,
                "closed": b.closed,
                "counts_paid_back_costs": b.counts_back,
            }
            for b in Bucket.objects.filter(owner=user)
        ],
    }


# --- Budgets of the user's own, by name -------------------------------------------


def buckets(user, closed: bool = False) -> list[Bucket]:
    """The user's named budgets; the closed ones too when asked."""
    found = Bucket.objects.filter(owner=user)
    return list(found if closed else found.filter(closed=False))


def get_bucket(user, ref) -> Bucket:
    """One of the user's named budgets, by id or by name."""
    found = Bucket.objects.filter(owner=user)
    said = " ".join(str(ref if ref is not None else "").split())
    bucket = None
    if said.isdigit():
        bucket = found.filter(pk=int(said)).first()
    bucket = bucket or found.filter(name__iexact=said).first()
    if bucket is None:
        names = ", ".join(b.name for b in found) or _("none yet")
        raise BudgetError(
            _("No budget of yours called “%(name)s”. Yours are: %(names)s.")
            % {"name": said[:40], "names": names}
        )
    return bucket


def _bucket_name(user, name, but=None) -> str:
    name = " ".join(str(name or "").split())[:40]
    if not name:
        raise BudgetError(_("Give the budget a name, such as Business."))
    if name.casefold() in ("personal", str(_("Personal")).casefold()):
        raise BudgetError(_("Personal is the budget you already have. Choose another name."))
    same = Bucket.objects.filter(owner=user, name__iexact=name)
    if same.exclude(pk=but.pk if but else None).exists():
        raise BudgetError(_("You already have a budget called “%(name)s”.") % {"name": name})
    return name


@transaction.atomic
def save_bucket(
    user,
    name=None,
    period=None,
    amount=None,
    currency=None,
    bucket=None,
    closed=None,
    counts_back=None,
) -> Bucket:
    """Add a named budget, or change `bucket`: only what is given changes.
    An empty amount means no figure, only a place to keep these costs apart."""
    made = bucket is None
    if made:
        if Bucket.objects.filter(owner=user).count() >= MAX_BUCKETS:
            raise BudgetError(_("That is as many budgets as fit. Remove one first."))
        bucket = Bucket(owner=user, currency=_currency(user, currency), period=Bucket.Period.MONTH)
    if made or name is not None:
        bucket.name = _bucket_name(user, name, None if made else bucket)
    if period is not None and str(period).strip():
        if period not in Bucket.Period.values:
            raise BudgetError(_("A budget is for every month, or one total."))
        bucket.period = period
    if amount is not None:
        bucket.amount = _amount(amount) if str(amount).strip() else None
    if currency is not None and str(currency).strip():
        bucket.currency = _currency(user, currency)
    _whole(bucket.amount, bucket.currency)
    if closed is not None:
        bucket.closed = bool(closed)
    if counts_back is not None:
        bucket.counts_back = bool(counts_back)
    bucket.save()
    return bucket


@transaction.atomic
def remove_bucket(user, bucket) -> int:
    """Take a named budget away. Its expenses stay, back in the personal
    budget; how many is returned."""
    held = Expense.objects.filter(owner=user, bucket=bucket).count()
    Bucket.objects.filter(owner=user, pk=bucket.pk).delete()
    return held


def bucket_status(user, bucket, month: date | None = None) -> Line:
    """A named budget against what was spent in it: this month for a monthly
    one, everything for a total. Its `amount` is zero when it has no figure."""
    today = timezone.localdate()
    if bucket.period == Bucket.Period.MONTH:
        month = month_of(month)
        rows = money.rows_for(user, month, _month_end(month), by_use=True, bucket=bucket)
    else:
        rows = money.rows_for(user, bucket=bucket)
    money.total(rows, bucket.currency)
    line = Line(key=str(bucket.pk), label=bucket.name, amount=bucket.amount or ZERO)
    for r in rows:
        if not (r.converted and r.actual_home):
            continue
        if r.comes_back:
            line.back += r.actual_home
        if not r.comes_back or bucket.counts_back:
            if r.date > today:
                line.booked += r.actual_home
            else:
                line.spent += r.actual_home
    return line


def bucket_cards(user) -> list[dict]:
    """The named budgets as Money shows them, the open ones."""
    return bucket_cards_for(user, buckets(user))


def bucket_cards_for(user, found, month: date | None = None) -> list[dict]:
    from .dates import write
    from .pagedata import amount
    from .pages import url

    out = []
    month = month_of(month)
    for b in found:
        line = bucket_status(user, b, month)
        monthly_one = b.period == Bucket.Period.MONTH
        around = {}
        if monthly_one:
            before = Expense.objects.filter(owner=user, bucket=b).filter(
                Q(date__lt=month) | Q(covers_from__lt=month)
            )
            around = _months_around(month, before.exists())
        used = line.spent + line.booked
        whole = line.amount
        out.append(
            {
                "id": b.pk,
                "name": b.name,
                "closed": b.closed,
                "monthly": b.period == Bucket.Period.MONTH,
                "month": write(month, "F Y" if month != month_of() else "F") if monthly_one else "",
                "prev_url": (
                    url("money") + f"?budget={b.pk}&month={around['prev']}"
                    if "prev" in around
                    else ""
                ),
                "next_url": (
                    url("money") + f"?budget={b.pk}&month={around['next']}"
                    if "next" in around
                    else ""
                ),
                "currency": b.currency,
                "amount": amount(whole, b.currency) if whole else "",
                "spent": amount(used, b.currency),
                "left": amount(abs(line.left), b.currency) if whole else "",
                "over": bool(whole) and line.over,
                "near": bool(whole) and line.near and not line.used_up,
                "used_up": bool(whole) and line.used_up,
                "part": max(0, min(100, round(used / whole * 100))) if whole else 0,
                # Costs here that are paid back to the owner: counted or not, said.
                "back": amount(line.back, b.currency) if line.back else "",
                "counts_back": b.counts_back,
                "url": url("money") + f"?budget={b.pk}",
                "edit_url": url("bucket_edit", b.pk),
            }
        )
    return out


# --- For the pages ---------------------------------------------------------------


def edit_url(trip=None) -> str:
    from .pages import url

    return url("budget") + (f"?trip={trip.pk}" if trip is not None else "")


def card(user, trip=None, month: date | None = None) -> dict:
    """The budget as Money and the trip page show it: a bar per line. With
    no budget set, only where to set one."""
    from . import pagedata
    from .dates import write
    from .pages import url

    state = status(user, trip=trip, month=month)
    out = {"edit_url": edit_url(trip), "lines": [], "trip": trip is not None}
    if trip is None:
        now = month_of(month)
        before = (now - timedelta(days=1)).replace(day=1)
        around = _months_around(now, bool(monthly(user, before)))
        out |= {f"{k}_url": url("money") + f"?month={v}" for k, v in around.items()}
        if state is None and now != month_of():
            # A month without a budget, reached from one that had it.
            out |= {"month": write(now, "F Y"), "empty_month": True}
    if state is None:
        return out

    def part(value: Decimal, whole: Decimal) -> int:
        if whole <= 0:
            return 100 if value > 0 else 0
        return max(0, min(100, round(value / whole * 100)))

    def amount(value) -> str:
        return pagedata.amount(value, state.currency)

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
            "used_up": line.used_up,
            "inside": line.inside,
            "spent_part": spent,
            "booked_part": min(part(line.booked, line.amount), 100 - spent),
        }

    out |= {
        "currency": state.currency,
        "month": (
            write(state.month, "F" if state.month == month_of() else "F Y") if state.month else ""
        ),
        "past": bool(state.month and state.month != month_of()),
        "lines": [row(line) for line in state.lines],
        "per_day": amount(state.per_day) if state.per_day else "",
        "days_left": state.days_left,
        "not_converted": state.not_converted,
        "over_allocated": amount(state.over_allocated) if state.over_allocated else "",
        "coming_back": amount(state.coming_back) if state.coming_back else "",
    }
    return out


def in_totals(totals: dict, user, trip) -> dict:
    """A trip's money cards where the trip has a budget: the budget card
    says what is left, so the planned amounts added up are not shown too."""
    if any(not b.key for b in for_trip(user, trip)):
        return {**totals, "has_planned": False}
    return totals


def brief(user) -> list[dict]:
    """For Home: one line for this month's budget, and one for each trip
    that is running and has a budget. Nothing without a budget."""
    from .dates import write
    from .pagedata import amount
    from .pages import url

    today = timezone.localdate()
    running = [
        t
        for t in trips_with(user)
        if (s := trips.trip_summary(user, t)).start and s.start <= today <= (s.end or s.start)
    ]
    out = []
    for trip in [None, *running]:
        state = status(user, trip=trip)
        if state is None:
            continue
        line = state.overall or state.lines[0]
        worst = next((x for x in state.lines if x.over), None) or next(
            (x for x in state.lines if x.near), None
        )
        out.append(
            {
                "title": trip.title if trip else write(state.month, "F"),
                "trip": trip is not None,
                "url": url("trip_detail", trip.code) if trip else url("money"),
                "label": "" if line is state.overall else line.label,
                "spent": amount(line.spent + line.booked, state.currency),
                "amount": amount(line.amount, state.currency),
                "currency": state.currency,
                "over": line.over,
                "near": line.near and not line.used_up,
                "used_up": line.used_up,
                # A category in trouble while the line shown is fine.
                "also": worst.label if worst and worst is not line and not line.over else "",
                "also_over": bool(worst and worst.over),
            }
        )
    # The user's own budgets by name that have a figure.
    for card in bucket_cards(user):
        if card["amount"]:
            out.append(
                {
                    "title": card["name"],
                    "trip": True,  # shown by its name alone, as a trip is
                    "url": card["url"],
                    "label": "",
                    "spent": card["spent"],
                    "amount": card["amount"],
                    "currency": card["currency"],
                    "over": card["over"],
                    "near": card["near"],
                    "used_up": card["used_up"],
                    "also": "",
                    "also_over": False,
                }
            )
    return out

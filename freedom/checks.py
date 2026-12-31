"""The monthly check: what each account was worth on one day.

All sums are done here, in Python: the database only holds sealed text."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from travel import loans, money
from travel.amounts import read_amount

from . import seal, worth
from .models import Check, CheckValue, Holding
from .worth import WorthError

CENT = Decimal("0.01")
MOST = 600  # fifty years of months
LARGEST = Decimal("1e12")
Kind, Source = Holding.Kind, CheckValue.Source


@dataclass
class State:
    """A check with its sums, in `currency`."""

    check: Check
    currency: str
    rows: list  # (value row, its worth in `currency`, a debt with its minus)
    total: Decimal
    by_kind: dict
    before: "State | None" = None
    new_money: Decimal | None = None

    @property
    def free(self) -> Decimal:
        """What could be used: money and investments, after the debts."""
        return sum((self.by_kind[k] for k in (Kind.INVESTED, Kind.CASH, Kind.DEBT)), Decimal(0))

    @property
    def change(self) -> Decimal | None:
        return None if self.before is None else self.total - self.before.total

    @property
    def only_one(self) -> list[str]:
        """The accounts that hold something in this check or the one before, and
        aren't in the other: their whole worth would pass for a change."""
        if self.before is None:
            return []
        mine = {row.holding_id: row.holding.name for row, here in self.rows if here}
        theirs = {row.holding_id: row.holding.name for row, here in self.before.rows if here}
        return sorted(
            name for pk, name in (mine | theirs).items() if (pk in mine) != (pk in theirs)
        )

    @property
    def market(self) -> Decimal | None:
        """The part of the change that wasn't put in: prices, interest, rates.
        Only when the user said how much was put in, and both checks hold the
        same accounts."""
        if self.change is None or self.new_money is None or self.only_one:
            return None
        return self.change - self.new_money


def history(user) -> list[State]:
    """Every check, oldest first, in the main currency of the newest one. An
    older one in another currency is changed at the rate of its own day, and
    left out when there is none."""
    found = list(
        Check.objects.filter(owner=user)
        .order_by("date")
        .select_related("import_of")
        .prefetch_related("values__holding")
    )
    out: list[State] = []
    memo: dict = {}
    for check in found:
        rate = Decimal(1)
        if check.currency != found[-1].currency:
            rate = money.convert(Decimal(1), check.currency, found[-1].currency, check.date, memo)
            if rate is None:
                continue
        rows, by_kind = [], dict.fromkeys(Kind.values, Decimal(0))
        for row in check.values.all():
            worth_now = (row.value * rate).quantize(CENT)
            if row.holding.kind == Kind.DEBT:
                worth_now = -worth_now
            rows.append((row, worth_now))
            by_kind[row.holding.kind] += worth_now
        out.append(
            State(
                check=check,
                currency=found[-1].currency,
                rows=rows,
                total=sum(by_kind.values(), Decimal(0)),
                by_kind=by_kind,
                before=out[-1] if out else None,
                new_money=None
                if check.new_money is None
                else (check.new_money * rate).quantize(CENT),
            )
        )
    return out


def get(user, code) -> Check:
    found = Check.objects.filter(owner=user, code=str(code or "")).first()
    if found is None:
        raise WorthError(_("No check of yours with that code."))
    return found


def is_day(value) -> bool:
    try:
        return worth._day(value) is not None
    except WorthError:
        return False


def last_amounts(user, before=None) -> dict[int, tuple[Decimal, date]]:
    """For each account, by id, its newest amount and the day it is from."""
    rows = CheckValue.objects.filter(check_of__owner=user).select_related("check_of")
    if before is not None:
        rows = rows.filter(check_of__date__lt=before)
    return {r.holding_id: (r.amount, r.check_of.date) for r in rows.order_by("check_of__date")}


def lent(user, currency: str) -> Decimal | None:
    """What is still to come back of the money the user lent, for "Owed to me".
    None when there is nothing, or no rate for part of it."""
    today, total, memo = timezone.localdate(), Decimal(0), {}
    for state in loans.states(user):
        if state.left > 0:
            part = money.convert(state.left, state.loan.currency, currency, today, memo)
            if part is None:
                return None
            total += part
    return total.quantize(CENT) or None


@dataclass
class Given:
    """One account's line, as typed."""

    amount: object = None
    # In the main currency, instead of the day's rate. Empty text takes a typed
    # one away again; None leaves it.
    value: object = None
    left_out: bool = False


class Problems(WorthError):
    """What is wrong, line by line ("" for the whole), so that nothing typed is
    lost. The words of the error itself name no account."""

    def __init__(self, by_line: dict):
        self.by_line = by_line
        super().__init__(by_line.get("") or _("Some lines need a look. Nothing was saved."))


def _signed(value) -> Decimal | None:
    """An amount that may have a minus: an account in the red, money taken out."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = f"{Decimal(str(value)):.2f}"  # a number is what it says: no thousands to guess
    text = str(value).strip()
    minus = text[:1] in ("-", "\u2212")
    found = read_amount(text[1:] if minus else text)
    if found is None or found >= LARGEST:
        return None
    return -found if minus else found


def _said(value) -> bool:
    return value is not None and str(value).strip() != ""


@dataclass
class Draft:
    """A check that is ready to be written."""

    check: Check
    rows: list = field(default_factory=list)  # CheckValue


def read(user, day, given: dict[str, Given], new_money=None, note=None, check=None) -> Draft:
    """Look at what was typed and work out each value. Saves nothing.

    `given` is by account code. For a new check every open account needs a
    line, or has to be left out by name: a missing one is asked for, never
    guessed. For a check that exists, accounts without a line stay as they are."""
    wrong: dict[str, str] = {}
    if not (day := worth._day(day)):
        raise Problems({"": _("Choose the day of this check.")})
    if day > timezone.localdate():
        wrong[""] = _("That day hasn't come yet.")
    same_day = Check.objects.filter(owner=user, date=day)
    if check is not None:
        same_day = same_day.exclude(pk=check.pk)
    if same_day.exists():
        wrong[""] = _("There is a check for that day already. Change that one instead.")
    if check is None:
        if Check.objects.filter(owner=user).count() >= MOST:
            wrong[""] = _("That is as many checks as fit.")
        check = Check(owner=user, currency=user.profile.home_currency)
    moved = check.pk is not None and check.date != day
    held = {r.holding_id: r for r in check.values.select_related("holding")} if check.pk else {}
    check.date = day
    if new_money is not None:
        check.new_money = _signed(new_money) if _said(new_money) else None
        if _said(new_money) and check.new_money is None:
            wrong["new_money"] = _("Write an amount, such as 250.")
    if note is not None:
        check.note = " ".join(str(note).split())[:300]

    holdings = {h.code: h for h in worth.holdings(user)}
    if unknown := set(given) - set(holdings):
        wrong[sorted(unknown)[0]] = _("No account of yours with that code.")
    draft, memo = Draft(check), {}
    for code, holding in holdings.items():
        line, old = given.get(code), held.get(holding.pk)
        if line is None:
            if old is None:
                if not check.pk and not holding.closed:
                    wrong[code] = _("Give its total, or leave it out of this check.")
                continue
            line = Given(amount=old.amount)
        if line.left_out:
            continue
        if not _said(line.amount):
            wrong[code] = _("Give its total, or leave it out of this check.")
            continue
        amount = _signed(line.amount)
        value = _signed(line.value) if _said(line.value) else None
        if amount is None or (_said(line.value) and value is None):
            wrong[code] = _("Write an amount, such as 250.")
            continue
        if holding.kind == Kind.DEBT and (amount < 0 or (value or 0) < 0):
            wrong[code] = _("Write what is owed, without a minus. It is taken off for you.")
            continue
        amount = amount.quantize(CENT)
        if line.value is None and old and old.rate_source == Source.TYPED and old.amount == amount:
            value = old.value
        row = CheckValue(holding=holding, amount=amount)
        if holding.currency == check.currency:
            row.value, row.rate_source = amount, Source.SAME
        elif value is not None:
            row.value, row.rate_source = value.quantize(CENT), Source.TYPED
        elif old and old.amount == amount and old.rate_source != Source.TYPED and not moved:
            # Not touched: worth what it was, whatever the rates say by now.
            row.value, row.rate, row.rate_source = old.value, old.rate, old.rate_source
        else:
            rate, near = money.convert_marked(
                Decimal(1), holding.currency, check.currency, day, memo
            )
            if rate is None:
                wrong[code] = _(
                    "There is no rate for that day. Type its value in %(currency)s."
                ) % {"currency": check.currency}
                continue
            row.rate, row.value = rate.quantize(Decimal("1e-10")), (amount * rate).quantize(CENT)
            row.rate_source = Source.NEAR if near else Source.DAY
        draft.rows.append(row)
    if not draft.rows and not wrong:
        wrong[""] = _("Give the total of at least one account.")
    if wrong:
        raise Problems(wrong)
    return draft


@transaction.atomic
def save(user, day, given, new_money=None, note=None, code="") -> Check:
    seal.before_saving()
    # One at a time for each person, so two at once can't both be the first of a day.
    get_user_model().objects.select_for_update().get(pk=user.pk)
    draft = read(user, day, given, new_money, note, get(user, code) if code else None)
    draft.check.save()
    draft.check.values.all().delete()
    for row in draft.rows:
        row.check_of = draft.check
    CheckValue.objects.bulk_create(draft.rows)
    return draft.check


def remove(user, code) -> None:
    get(user, code).delete()


def text(number: Decimal | None) -> str | None:
    """For the connector and the download: 1234.50."""
    return None if number is None else f"{number.quantize(CENT):f}"


def as_data(state: State, values: bool = True) -> dict:
    out = {
        "code": state.check.code,
        "date": state.check.date.isoformat(),
        "currency": state.currency,
        "total": text(state.total),
        "by_kind": {k: text(v) for k, v in state.by_kind.items() if v},
        "free_after_debts": text(state.free),
        "change_since_check_before": text(state.change),
        "new_money": text(state.new_money),
        "change_not_put_in": text(state.market),
    }
    if state.new_money is not None and state.only_one:
        out["change_not_put_in_reason"] = (
            "Not in both this check and the one before: "
            + ", ".join(state.only_one)
            + ". So what prices and rates did can't be told apart from what was put in."
        )
    if state.check.import_of_id:
        out["import"] = state.check.import_of.code
        if state.check.given_total is not None:
            out["own_total_given"] = text(state.check.given_total)  # in the check's currency
    if values:
        out["note"] = state.check.note or ""
        out["values"] = [
            {
                "account": row.holding.code,
                "name": row.holding.name,
                "kind": row.holding.kind,
                "amount": f"{row.amount:f}",
                "currency": row.holding.currency,
                "worth": text(here),
                "rate_source": row.rate_source,
            }
            for row, here in state.rows
        ]
    return out

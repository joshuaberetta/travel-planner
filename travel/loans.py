"""Money lent: to a business of the user's own, or to a person, and what has
come back of it. A loan is never spending and a repayment is never income:
it is only owed to the user until it is back. No interest and no schedule.
Private to the owner."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from . import amounts, money
from .currencies import CURRENCIES
from .models_budget import Loan, LoanRepayment
from .services import ServiceError

MOST = 200


class LoanError(ServiceError):
    pass


@dataclass
class State:
    loan: Loan
    back: Decimal  # repaid so far
    left: Decimal  # still owed (nothing once written off)
    left_home: Decimal | None  # in the home currency, when there is a rate


def _amount(value) -> Decimal:
    amount = value if isinstance(value, Decimal) else amounts.read_amount(str(value or ""))
    if amount is None:
        raise LoanError(_("Write the amount as a number, such as 300 or 1,500.50."))
    if amount <= 0:
        raise LoanError(_("An amount above zero."))
    if amount >= Decimal("10000000000"):
        raise LoanError(_("That amount is too large."))
    return amount.quantize(Decimal("0.01"))


def _day(value, default=None) -> date:
    if isinstance(value, date):
        return value
    if not value:
        return default or timezone.localdate()
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise LoanError(_("Write the day as year-month-day, such as 2026-03-14.")) from None


def get(user, pk) -> Loan:
    loan = Loan.objects.filter(owner=user, pk=pk).first()
    if loan is None:
        raise LoanError(_("No loan of yours with that id."))
    return loan


def state(loan, home: str, memo=None) -> State:
    back = sum((r.amount for r in loan.repayments.all()), Decimal(0))
    left = Decimal(0) if loan.written_off else max(Decimal(0), loan.amount - back)
    return State(loan, back, left, money.convert(left, loan.currency, home, loan.date, memo))


def states(user) -> list[State]:
    home, memo = user.profile.home_currency, {}
    found = Loan.objects.filter(owner=user).prefetch_related("repayments")
    return [state(loan, home, memo) for loan in found]


def save(user, to=None, amount=None, currency=None, day=None, note=None, loan=None) -> Loan:
    """Add a loan, or change one: only what is given changes."""
    new = loan is None
    if new:
        if Loan.objects.filter(owner=user).count() >= MOST:
            raise LoanError(_("That is as many loans as fit. Remove one first."))
        loan = Loan(owner=user, currency=user.profile.home_currency, date=timezone.localdate())
    if to is not None or new:
        loan.to = " ".join(str(to or "").split())[:80]
        if not loan.to:
            raise LoanError(_("Say who the money was lent to."))
    if amount is not None or new:
        loan.amount = _amount(amount)
    if currency:
        code = str(currency).strip().upper()
        if code not in CURRENCIES:
            raise LoanError(_("Choose a currency from the list."))
        loan.currency = code
    if day:
        loan.date = _day(day)
    if note is not None:
        loan.note = " ".join(str(note).split())[:200]
    if not new:
        back = sum((r.amount for r in loan.repayments.all()), Decimal(0))
        if back > loan.amount:
            raise LoanError(_("More than that has come back already."))
    loan.save()
    return loan


def repay(user, loan, amount, day=None, note="") -> LoanRepayment:
    """Some of a loan came back. Never more than is still owed."""
    amount = _amount(amount)
    with transaction.atomic():
        loan = Loan.objects.select_for_update().get(pk=loan.pk, owner=user)
        back = sum((r.amount for r in loan.repayments.all()), Decimal(0))
        if amount > loan.amount - back:
            raise LoanError(
                _("Only %(left)s %(currency)s is still owed.")
                % {"left": f"{loan.amount - back:.2f}", "currency": loan.currency}
            )
        return LoanRepayment.objects.create(
            loan=loan, amount=amount, date=_day(day), note=" ".join(str(note or "").split())[:200]
        )


def take_back(user, loan, repayment_id) -> None:
    """A repayment entered by mistake."""
    found = LoanRepayment.objects.filter(loan=loan, loan__owner=user, pk=repayment_id)
    if not found.delete()[0]:
        raise LoanError(_("No such repayment on this loan."))


def write_off(user, loan, off=True) -> Loan:
    loan.written_off = bool(off)
    loan.save(update_fields=["written_off"])
    return loan


def export_for(user) -> dict:
    return {
        "loans": [
            {
                "id": s.loan.pk,
                "to": s.loan.to,
                "amount": str(s.loan.amount),
                "currency": s.loan.currency,
                "date": s.loan.date.isoformat(),
                "note": s.loan.note,
                "written_off": s.loan.written_off,
                "repayments": [
                    {"amount": str(r.amount), "date": r.date.isoformat(), "note": r.note}
                    for r in s.loan.repayments.all()
                ],
            }
            for s in states(user)
        ]
    }


def in_pots(user) -> list[dict]:
    """Where the user stands in each shared pot, per currency: owed money
    there, or owing it. Settled there, and shown here so that everything
    owed is in one place. Never netted against anything else."""
    from . import costs, group, pots

    out = []
    for pot in pots.my_pots(user):
        me = group.membership(user, pot)
        if me is None:
            continue
        for currency, by in costs.balances(pot).items():
            mine = by.get(me.pk)
            if mine:
                out.append(
                    {
                        "pot": pot.title,
                        "code": pot.code,
                        "currency": currency,
                        "amount": abs(mine),
                        "owed_to_user": mine > 0,
                    }
                )
    return out


def coming_back(user, home: str) -> Decimal:
    """Everything still to come back, whenever it was paid: costs someone
    pays back, money lent, and what friends owe from split costs. The one
    figure Money and Home both show."""
    claims = money.owed(user, home)[1].owed
    lent = sum((s.left_home or 0 for s in states(user)), Decimal(0))
    friends = sum((b.amount for b in money.balances(user, home)[0] if b.owes_you), Decimal(0))
    return claims + lent + friends

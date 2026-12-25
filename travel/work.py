"""The three kinds of expense, and work expenses' way to being paid back.

Every expense is only yours (personal), shared in a pot, or for work. A work
expense is private like any expense of yours: no pot member sees it and it
touches no pot's totals. One that an employer pays back is not your own
spending: it is owed back until reimbursed (see money.total).
"""

from django.db import transaction
from django.db.models import Count
from django.utils.translation import gettext as _

from . import costs, group, money, receipts, services
from .models import Expense

Claim = Expense.Claim


class WorkError(services.ServiceError):
    pass


def names(user) -> list[str]:
    """Who the user's work expenses have been for, the most used first."""
    found = (
        Expense.objects.filter(owner=user, is_work=True)
        .exclude(work_for="")
        .values("work_for")
        .annotate(n=Count("pk"))
        .order_by("-n", "work_for")
    )
    return [f["work_for"] for f in found]


def name_for(user, given) -> str:
    """`given` as the user already writes it, so one name isn't kept in two
    spellings ("acme" finds "Acme"); a new name is kept as typed."""
    given = " ".join(str(given or "").split())[:80]
    return next((n for n in names(user) if n.casefold() == given.casefold()), given)


def set_work(user, expense, work: bool, channel="web", work_for=None) -> Expense:
    """Make one of your own expenses a work one, or only yours again."""
    data = {}
    if expense.is_work != work:
        # A work expense is taken as paid back unless said otherwise.
        data = {"is_work": work, "claim": Claim.REIMBURSABLE if work else ""}
    if work and work_for is not None and name_for(user, work_for) != expense.work_for:
        data["work_for"] = name_for(user, work_for)
    return services.save_expense(user, data, expense, channel) if data else expense


def mark(user, expenses, claim: str, channel="web") -> list:
    """Set the claim status of several work expenses at once. Returns the
    ones that changed."""
    not_work = [e.description for e in expenses if not e.is_work or e.owner_id != user.pk]
    if not_work:
        raise WorkError(_("Not work expenses: %(names)s.") % {"names": ", ".join(not_work)})
    change = [e for e in expenses if e.claim != claim]
    with transaction.atomic():
        for e in change:
            services.save_expense(user, {"claim": claim}, e, channel)
    return change


def to_pot(user, expense, pot, channel="web"):
    """Move one of your own expenses into a shared pot, split equally:
    everyone there then sees it. Returns the pot cost."""
    if expense.actual is None:
        raise WorkError(_("It is only a budget so far. Say what it cost first."))
    if expense.receipts.all():
        raise WorkError(
            _(
                "It has receipts, which only you see. Remove them first, then add "
                "them in the pot if the others should see them."
            )
        )
    me = group.membership(user, pot)
    data = {
        "description": expense.description,
        "amount": expense.actual,
        "currency": expense.currency,
        "date": expense.date,
        "category": expense.category,
        "notes": expense.notes,
        "paid_by": me.pk if me else None,
        "split": costs.Split.EQUAL,
        "parts": {m.pk: None for m in costs.people(pot)},
    }
    if expense.charged and expense.charged_currency:
        data["charged"] = (expense.charged, expense.charged_currency)
    with transaction.atomic():
        cost = costs.save_cost(user, pot, data)
        booking = expense.booking if expense.booking_id else None
        services.delete(user, expense, channel)
        if booking is not None and booking.cost is not None and booking.currency:
            # The booking's price is now this pot cost, counted once.
            cost.booking = costs.own_booking(user, pot, booking.pk, cost)
            cost.save(update_fields=["booking"])
    return cost


def from_pot(user, pot, cost, kind: str, channel="web", work_for="") -> Expense:
    """Take a pot cost you paid out of the pot, as your own personal or work
    expense. The others no longer see it, and the pot's balance forgets it."""
    me = group.membership(user, pot)
    if cost is None or cost.is_payment or cost.trip_id != pot.pk or not pot.pot:
        raise WorkError(_("No such cost in this pot."))
    if me is None or cost.paid_by_id != me.pk:
        raise WorkError(_("Only whoever paid it can take it out of the pot as their own."))
    work = kind == money.WORK
    data = {
        "description": cost.description,
        "actual": str(cost.amount),
        "currency": cost.currency,
        "date": cost.date.isoformat(),
        "category": cost.category,
        "notes": cost.notes,
        "paid_by": user.person.pk,
        "is_work": work,
        "claim": Claim.REIMBURSABLE if work else "",
        "work_for": name_for(user, work_for) if work else "",
    }
    if cost.charged and cost.charged_currency:
        data |= {"charged": str(cost.charged), "charged_currency": cost.charged_currency}
    what = f"{cost.description}, {cost.amount:,.2f} {cost.currency}"
    with transaction.atomic():
        expense = services.save_expense(user, data, None, channel)
        for receipt in cost.receipts.all():
            # Its receipts go along, then out of the pot with it.
            with receipt.image.open("rb") as f:
                body = f.read()
            try:
                receipts.add(user, expense, receipt.image.name.rsplit("/", 1)[-1], body)
            except receipts.ReceiptError:
                pass  # one that no longer reads: the expense still moves
            receipt.delete()
        # Gone from the pot for good, not kept under Removed: "Put back" would
        # have it in both places.
        cost.delete()
        group.note(pot, user, f"took a cost out of the pot: {what}")
        return expense

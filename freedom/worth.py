"""Net worth: the accounts whose totals make it up. Every function starts from
the signed-in user; there is no way to name another."""

from datetime import date

from django.db import transaction
from django.utils.translation import gettext as _

from travel.currencies import CURRENCIES
from travel.services import ServiceError

from . import seal
from .models import Goal, Holding

MOST = 60
KINDS = tuple(Holding.Kind.values)


class WorthError(ServiceError):
    pass


def holdings(user, closed: bool = True) -> list[Holding]:
    found = Holding.objects.filter(owner=user)
    return list(found if closed else found.filter(closed=False))


def get(user, code) -> Holding:
    found = Holding.objects.filter(owner=user, code=str(code or "")).first()
    if found is None:
        raise WorthError(_("No account of yours with that code."))
    return found


def _name(user, value, but=None) -> str:
    name = " ".join(str(value or "").split())[:80]
    if not name:
        raise WorthError(_("Give the account a name."))
    if any(h.name.casefold() == name.casefold() for h in holdings(user) if h != but):
        raise WorthError(_("You have an account by that name already."))
    return name


def _day(value) -> date | None:
    if not value or isinstance(value, date):
        return value or None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise WorthError(_("Write the day as year-month-day, such as 2026-03-14.")) from None


@transaction.atomic
def save(
    user, name=None, currency=None, kind=None, counts=None, locked_until=None, closed=None, code=""
) -> Holding:
    """Add an account, or change one: only what is given changes (None leaves
    it; an empty locked_until clears it)."""
    seal.before_saving()
    if code:
        holding, new = get(user, code), False
    else:
        held = holdings(user)
        if len(held) >= MOST:
            raise WorthError(_("That is as many accounts as fit."))
        last = max((h.position for h in held), default=0)
        holding, new = Holding(owner=user, position=last + 1), True
        currency = currency or user.profile.home_currency
        kind = kind or Holding.Kind.INVESTED
        if counts is None:
            counts = kind == Holding.Kind.INVESTED
    if name is not None or new:
        holding.name = _name(user, name, holding)
    if currency:
        given = str(currency).strip().upper()
        if given not in CURRENCIES:
            raise WorthError(_("Choose a currency from the list."))
        if not new and given != holding.currency and used(holding):
            raise WorthError(
                _("Its earlier totals are in its present currency. Close it and add a new one.")
            )
        holding.currency = given
    if kind is not None:
        if kind not in KINDS:
            raise WorthError(_("Choose a kind from the list."))
        debt = Holding.Kind.DEBT
        if not new and (kind == debt) != (holding.kind == debt) and used(holding):
            raise WorthError(
                _("A debt can't become something else once it has totals. Add a new account.")
            )
        holding.kind = kind
    if counts is not None:
        holding.counts = bool(counts)
    if locked_until is not None:
        holding.locked_until = _day(locked_until)
    if closed is not None:
        holding.closed = bool(closed)
    holding.save()
    return holding


@transaction.atomic
def move(user, code, up: bool) -> None:
    """One place up or down among those shown with it (open, or closed)."""
    holding = get(user, code)
    rows = [h for h in holdings(user) if h.closed == holding.closed]
    at = rows.index(holding)
    to = at - 1 if up else at + 1
    if not 0 <= to < len(rows):
        return
    rows.insert(to, rows.pop(at))
    places = sorted(h.position for h in rows)
    if len(set(places)) < len(places):
        places = range(1, len(rows) + 1)
    for row, place in zip(rows, places, strict=True):
        Holding.objects.filter(pk=row.pk).update(position=place)


def used(holding) -> bool:
    """Whether a check has a total for it."""
    return holding.pk is not None and holding.values.exists()


def remove(user, code) -> None:
    holding = get(user, code)
    if used(holding):
        raise WorthError(_("It is in earlier checks. Close it instead: they stay as they are."))
    holding.delete()


def as_data(holding: Holding) -> dict:
    return {
        "code": holding.code,
        "name": holding.name,
        "currency": holding.currency,
        "kind": holding.kind,
        "counts_towards_goal": holding.counts,
        "locked_until": holding.locked_until.isoformat() if holding.locked_until else None,
        "closed": holding.closed,
    }


def export_for(user) -> dict:
    """For the account download, whether or not they are still invited."""
    if not (
        Holding.objects.filter(owner=user).exists() or Goal.objects.filter(owner=user).exists()
    ):
        return {}
    if not seal.key_fits():
        return {"unreadable": "Kept, but sealed with a key the server doesn't have now."}
    from . import checks, goal

    return {
        "accounts": [as_data(h) for h in holdings(user)],
        "checks": [checks.as_data(s) for s in checks.history(user)],
        "goals": goal.export_for(user),
    }

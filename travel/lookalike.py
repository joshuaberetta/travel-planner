"""Has this expense been entered already?

The same amount and currency within a day of it, wherever it was put first:
the person's own expenses, a pot cost they paid, the price of one of their
bookings, or, when it goes into a pot or a group trip, any cost there
(whoever added it, as everyone in it sees those anyway). Nothing here shows
anyone another person's private expense.

The website asks before saving a second one; the connector has its own
wording for the same check (travel/mcp_money.py).
"""

from datetime import date as Date
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.utils.translation import gettext as _

from . import dates
from .models import Booking, Expense
from .models_costs import TripCost


def lines(user, amount, currency, day, trip=None, booking=None) -> list[str]:
    """A line for each entry that looks like this one; none if it can't be told."""
    try:
        amount = Decimal(str(amount).replace(",", "."))
        day = day if isinstance(day, Date) else Date.fromisoformat(str(day))
    except (InvalidOperation, TypeError, ValueError):
        return []
    code = str(currency or "").strip().upper()
    near = (day - timedelta(days=1), day + timedelta(days=1))

    def line(what, when, where):
        return _("“%(what)s”, %(date)s, %(where)s") % {
            "what": what,
            "date": dates.short_date(when),
            "where": where,
        }

    found = [
        line(e.description, e.date, _("in your own expenses"))
        for e in Expense.objects.filter(owner=user, actual=amount, currency=code, date__range=near)
    ]
    costs = TripCost.objects.filter(
        deleted_at__isnull=True, is_payment=False, amount=amount, currency=code, date__range=near
    ).select_related("trip")
    mine = costs.filter(trip__pot=True, paid_by__user=user)
    here = costs.filter(trip=trip) if trip is not None else costs.none()
    for c in (mine | here).distinct():
        found.append(line(c.description, c.date, _("in “%(pot)s”") % {"pot": c.trip.title}))
    if booking is None:
        for b in Booking.objects.filter(owner=user, cost=amount, currency=code):
            if near[0] <= b.local_start.date() <= near[1]:
                found.append(line(b.label, b.local_start.date(), _("as a booking's price")))
    return found

"""The private dashboard (D4): what needs doing next, and money at a glance.

Owner-only, like trips, bookings and money. Rules are simple on purpose:

- a confirmed stay coming up, away from home, with exact dates and no
  lodging (a lodging booking on it, or covering its first night, or a
  lodging expense on it) needs lodging, unless marked "no lodging to book";
- a tentative stay starting soon needs confirming or dropping;
- reimbursable work spending needs claiming; claims older than a month
  need chasing;
- a trip that hasn't ended and has spent more than its budget is over;
- shared costs not yet settled show who owes whom.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from . import money, trips
from .geo import haversine_km
from .language import amount as show
from .models import Booking, DatePrecision, Expense, Status, Stay

LODGING_DAYS = 180  # look this far ahead for stays without lodging
CONFIRM_DAYS = 30  # tentative stays starting this soon
CHASE_DAYS = 30  # claims older than this
HOME_KM = 50  # stays this close to home don't need lodging
BOOKING_DAYS = 30  # upcoming bookings shown


@dataclass
class Action:
    kind: str  # lodging | confirm | claim | chase | over_budget
    text: str
    url: str
    when: date | None = None
    amount: str = ""
    # A partner link that would settle it (travel.affiliate): its words and
    # our /go/ address.
    offer: tuple[str, str] | None = None


def _away_from_home(user, stay) -> bool:
    home = getattr(user.profile, "home_base", None)
    if home is None:
        return True
    return haversine_km(home.lat, home.lng, stay.place.lat, stay.place.lng) > HOME_KM


def _has_lodging(user, stay) -> bool:
    if stay.bookings.filter(owner=user, kind=Booking.Kind.LODGING).exists():
        return True
    if stay.expenses.filter(owner=user, category=Expense.Kind.LODGING).exists():
        return True
    # A lodging booking not linked to the stay but covering its first night.
    night = datetime.combine(stay.start_date, time(20), tzinfo=ZoneInfo("UTC"))
    return Booking.objects.filter(
        owner=user,
        kind=Booking.Kind.LODGING,
        starts_at__lte=night,
        ends_at__gte=night,
    ).exists()


def _lodging_offer(user, stay):
    from . import affiliate

    found = [o for o in affiliate.offers(user, stay) if o.kind == "lodging"]
    return (found[0].text, found[0].url) if found else None


def actions(user) -> list[Action]:
    today = timezone.localdate()
    out = []
    mine = (
        Stay.objects.filter(person__user=user, end_date__gte=today)
        .select_related("place")
        .order_by("start_date")
    )
    for stay in mine.filter(
        status=Status.CONFIRMED,
        date_precision=DatePrecision.EXACT,
        no_lodging_needed=False,
        start_date__lte=today + timedelta(days=LODGING_DAYS),
    ):
        if stay.nights and _away_from_home(user, stay) and not _has_lodging(user, stay):
            out.append(
                Action(
                    "lodging",
                    _("No lodging booked for %(label)s") % {"label": stay.label},
                    reverse("travel:booking_create") + f"?stay={stay.pk}",
                    stay.start_date,
                    offer=_lodging_offer(user, stay),
                )
            )
    for stay in mine.filter(
        status=Status.TENTATIVE, start_date__lte=today + timedelta(days=CONFIRM_DAYS)
    ):
        out.append(
            Action(
                "confirm",
                _("Confirm or drop %(label)s") % {"label": stay.label},
                reverse("travel:stay_edit", args=[stay.code]),
                stay.start_date,
            )
        )
    home = user.profile.home_currency
    claims = Expense.objects.filter(owner=user, actual__isnull=False)
    to_claim = claims.filter(claim=Expense.Claim.REIMBURSABLE)
    if to_claim:
        t = money.total(money.expense_rows(to_claim), home)
        out.append(
            Action(
                "claim",
                ngettext(
                    "%(count)s work expense to claim",
                    "%(count)s work expenses to claim",
                    len(to_claim),
                )
                % {"count": len(to_claim)},
                reverse("travel:money") + "?claim=reimbursable",
                amount=f"{show(t.actual)} {home}",
            )
        )
    stale = claims.filter(
        claim=Expense.Claim.CLAIMED, updated__lt=timezone.now() - timedelta(days=CHASE_DAYS)
    )
    if stale:
        t = money.total(money.expense_rows(stale), home)
        out.append(
            Action(
                "chase",
                ngettext(
                    "%(count)s claim not paid back after %(days)s days",
                    "%(count)s claims not paid back after %(days)s days",
                    len(stale),
                )
                % {"count": len(stale), "days": CHASE_DAYS},
                reverse("travel:money") + "?claim=claimed",
                amount=f"{show(t.actual)} {home}",
            )
        )
    for b in money.balances(user, home)[0]:
        out.append(
            Action(
                "settle",
                (_("%(name)s owes you") % {"name": b.person.name})
                if b.owes_you
                else (_("You owe %(name)s") % {"name": b.person.name}),
                reverse("travel:money"),
                amount=f"{show(b.size)} {home}",
            )
        )
    for s in trip_budgets(user):
        if s["totals"].over_budget:
            out.append(
                Action(
                    "over_budget",
                    _("%(title)s is over budget") % {"title": s["summary"].trip.title},
                    reverse("travel:money") + f"?trip={s['summary'].trip.pk}",
                    s["summary"].start,
                    amount=f"{show(s['totals'].over)} {home}",
                )
            )
    return sorted(out, key=lambda a: (a.when is None, a.when or date.max))


def trip_budgets(user) -> list[dict]:
    """Trips that haven't ended, with their budget and spending."""
    upcoming, _past = trips.list_trips(user)
    home = user.profile.home_currency
    out = []
    for summary in upcoming:
        totals = money.total(money.rows_for(user, trip=summary.trip), home)
        if totals.planned or totals.actual:
            out.append({"summary": summary, "totals": totals})
    return out


def upcoming_bookings(user):
    now = timezone.now()
    return (
        Booking.objects.filter(owner=user, starts_at__gte=now - timedelta(hours=12))
        .filter(starts_at__lte=now + timedelta(days=BOOKING_DAYS))
        .select_related("stay", "trip")
    )

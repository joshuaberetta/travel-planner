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

from . import budgets, money, trips
from .dates import write
from .geo import haversine_km
from .language import amount as show
from .models import Booking, DatePrecision, Expense, Status, Stay

LODGING_DAYS = 180  # look this far ahead for stays without lodging
CONFIRM_DAYS = 30  # tentative stays starting this soon
CHASE_DAYS = 30  # claims older than this
HOME_KM = 50  # stays this close to home don't need lodging
BOOKING_DAYS = 30  # upcoming bookings shown
CANCEL_DAYS = 14  # a free-cancellation deadline shows this far ahead


@dataclass
class Action:
    kind: str  # lodging | confirm | cancel | claim | chase | over_budget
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


def name_hint(user) -> str:
    """Words for someone whose shown name is still their username: nobody chose it."""
    person = getattr(user, "person", None)
    if person is None or person.name != user.get_username():
        return ""
    return _("Choose the name people see (now your username, %(name)s)") % {"name": person.name}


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
                    reverse("travel:booking_create") + f"?stay={stay.pk}&kind=lodging",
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
                reverse("travel:stay_detail", args=[stay.code]),
                stay.start_date,
            )
        )
    now = timezone.now()
    closing = Booking.objects.filter(
        owner=user,
        cancel_by__gte=now,
        cancel_by__lte=now + timedelta(days=CANCEL_DAYS),
        starts_at__gte=now,
    ).order_by("cancel_by")
    for b in closing:
        back = b.refund if b.refund is not None else b.cost
        out.append(
            Action(
                "cancel",
                _("Free cancellation of “%(booking)s” ends %(when)s")
                % {"booking": b.label, "when": write(b.local_cancel_by, "D j M, H:i")},
                reverse("travel:booking_detail", args=[b.code]),
                b.local_cancel_by.date(),
                amount=f"{show(back)} {b.currency}" if back is not None else "",
            )
        )
    home = user.profile.home_currency
    claims = Expense.objects.filter(owner=user, actual__isnull=False)
    # A friend's share or an insurer's part is to ask back too, but is not work.
    asked = claims.filter(claim=Expense.Claim.REIMBURSABLE, is_work=False)
    if asked:
        t = money.total(money.expense_rows(asked, only_work=True), home)
        out.append(
            Action(
                "claim",
                _("To ask back, not work: %(count)s") % {"count": len(asked)},
                reverse("travel:money") + "?claim=reimbursable",
                amount=f"{show(t.owed)} {home}",
            )
        )
    to_claim = claims.filter(claim=Expense.Claim.REIMBURSABLE, is_work=True)
    if to_claim:
        t = money.total(money.expense_rows(to_claim, only_work=True), home)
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
                amount=f"{show(t.owed)} {home}",
            )
        )
    stale = claims.filter(
        claim=Expense.Claim.CLAIMED, updated__lt=timezone.now() - timedelta(days=CHASE_DAYS)
    )
    if stale:
        t = money.total(money.expense_rows(stale, only_work=True), home)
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
                amount=f"{show(t.owed)} {home}",
            )
        )
    for b in money.balances(user, home)[0]:
        out.append(
            Action(
                "settle",
                _("Others owe you")
                if b.person is None
                else (_("%(name)s owes you") % {"name": b.name})
                if b.owes_you
                else (_("You owe %(name)s") % {"name": b.name}),
                reverse("travel:money"),
                amount=f"{show(b.size)} {home}",
            )
        )
    for s in trip_budgets(user):
        if s["set"] and s["totals"].over_budget:
            out.append(
                Action(
                    "over_budget",
                    _("%(title)s is over budget") % {"title": s["summary"].trip.title},
                    reverse("travel:money") + f"?trip={s['summary'].trip.pk}",
                    s["summary"].start,
                    amount=f"{show(s['totals'].over)} {home}",
                )
            )
    # Someone asked what the user thinks of their options, and has no answer yet.
    from . import decide_share

    for decision in decide_share.waiting(user):
        out.append(
            Action(
                "compare",
                _("%(name)s asks what you think: %(title)s")
                % {"name": decision.owner.person.name, "title": decision.title},
                reverse("travel:decision_detail", args=[decision.code]),
                today,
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
        # A budget set for the trip is its budget, in place of planned lines.
        overall = next((b for b in budgets.for_trip(user, summary.trip) if not b.key), None)
        is_set = False
        if overall is not None:
            set_to = money.convert(overall.amount, overall.currency, home, timezone.localdate())
            if set_to is not None:
                totals.planned, is_set = set_to, True
        if totals.planned or totals.actual:
            out.append({"summary": summary, "totals": totals, "set": is_set})
    return out


def upcoming_bookings(user):
    """What starts in the next weeks, and what has started and isn't over:
    a hire stays here until it is returned, a room until check-out."""
    from django.db.models import Q

    from . import handovers

    now = timezone.now()
    return handovers.sort_bookings(
        Booking.objects.filter(owner=user)
        .filter(Q(starts_at__gte=now - timedelta(hours=12)) | Q(ends_at__gte=now))
        .filter(starts_at__lte=now + timedelta(days=BOOKING_DAYS))
        .select_related("stay__place", "trip")
        .prefetch_related("files")
    )


def all_clear(user, has_money: bool) -> list[str]:
    """With nothing to do: what was actually looked at, and only that. An
    empty account gets no claim that lodging is booked."""
    today = timezone.localdate()
    said = []
    coming = Stay.objects.filter(
        person__user=user,
        end_date__gte=today,
        status=Status.CONFIRMED,
        date_precision=DatePrecision.EXACT,
        no_lodging_needed=False,
        start_date__lte=today + timedelta(days=LODGING_DAYS),
    )
    if any(stay.nights and _away_from_home(user, stay) for stay in coming.select_related("place")):
        said.append(_("Lodging is sorted for your coming stays."))
    if has_money:
        if Expense.objects.filter(owner=user, is_work=True, actual__isnull=False).exists():
            said.append(_("Your work claims are in."))
        if any(s["set"] for s in trip_budgets(user)):
            said.append(_("No trip is over budget."))
    return [str(line) for line in said]


FIRST_DAYS = 30


def first_steps(user) -> list[dict]:
    """Three things to start with, on the welcome page and on Home, for an
    account with no plans yet or in its first month. Empty once all are done, or later on."""
    from django.db.models import Q

    from .models import Follow

    has_stay = Stay.objects.filter(person__user=user).exists()
    new = (timezone.now() - user.date_joined).days <= FIRST_DAYS
    if has_stay and not new:
        return []
    steps = [
        {
            "done": has_stay,
            "title": _("Add a stay"),
            "text": _("A city and about when is enough. Everything else builds on it."),
            "url": reverse("travel:stay_create"),
        },
        {
            "done": bool(user.profile.home_base_id),
            "title": _("Set your home base"),
            "text": _(
                "Where you live. Stays near it don't count as trips, and you aren't "
                "reminded to book lodging there."
            ),
            "url": reverse("travel:profile"),
        },
        {
            # Someone else asking to follow them is not their step yet.
            "done": Follow.objects.filter(
                Q(follower=user) | Q(followed=user, status=Follow.Status.APPROVED)
            ).exists(),
            "title": _("Follow someone"),
            "text": _(
                "A friend you travel with. You each choose what the other sees, and "
                "you hear when your plans cross."
            ),
            "url": reverse("travel:people") + "#see",
        },
    ]
    if all(step["done"] for step in steps):
        return []
    return [{**step, "title": str(step["title"]), "text": str(step["text"])} for step in steps]

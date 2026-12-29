"""One read-only page for each item, at a path of its own: what tapping a
booking, an event, a cost, a step or a person opens. Changing it is a button
away on the same page.

A link to one of these pages shows nothing by itself. It opens for the owner
and for whoever already sees the item in the app, trimmed as it is there;
anyone else gets the same "not found" as for a page that was never made.
"""

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_safe

from . import access, billing, known, loans, pagedata_detail, wallet
from .models import Booking, Expense, Finding, KnownPerson
from .models_budget import Loan
from .models_group import TripStop, TripTask
from .pages import render_page
from .views_costs import _cost
from .views_group import _one, _trip


def _render(request, data: dict):
    return render_page(request, "Detail", data, title=data["title"])


@login_required
@require_safe
def booking_detail(request, pk):
    booking = (
        Booking.objects.filter(code=pk).select_related("owner__person", "stay__person", "trip")
    ).first()
    sight = access.booking_sight(request.user, booking) if booking else ""
    if not sight:
        raise Http404
    if sight == access.OWNER:
        return _own_booking(request, booking)
    return _booking_page(request, booking, sight)


@billing.requires("money")
def _own_booking(request, booking):
    return _booking_page(request, booking, access.OWNER)


def _booking_page(request, booking, sight):
    data = pagedata_detail.booking(booking, request.user, sight)
    return _render(request, {**data, "wallet": wallet.links("booking", booking.code)})


@login_required
@require_safe
def event_detail(request, pk):
    user = request.user
    event = access.visible_events(user).filter(code=pk).select_related("trip", "stay").first()
    level = access.level_for(user, event) if event else access.Level.NONE
    if level < access.Level.DETAILS:
        raise Http404
    data = pagedata_detail.event(event, user, level)
    if level >= access.Level.FULL:
        data["wallet"] = wallet.links("event", event.code)
    return _render(request, data)


@login_required
@billing.requires("money")
@require_safe
def expense_detail(request, pk):
    expense = get_object_or_404(Expense, owner=request.user, code=pk)
    return _render(request, pagedata_detail.expense(expense, request.user))


@login_required
@require_safe
def todo_detail(request, pk):
    finding = get_object_or_404(Finding, user=request.user, code=pk)
    return _render(request, pagedata_detail.todo(finding, request.user))


@login_required
@require_safe
def person_detail(request, pk):
    user = request.user
    person = get_object_or_404(known.people(user), code=pk)
    record = KnownPerson.objects.filter(owner=user, person=person).first()
    theirs = access.visible_stays(user).filter(person=person, end_date__gte=timezone.localdate())
    stays = [
        s
        for s in access.with_levels(user, theirs.order_by("start_date", "pk"))
        if s.level >= access.Level.LOCATION
    ]
    return _render(request, pagedata_detail.person(person, user, record, stays[:10]))


@login_required
@billing.requires("money")
@require_safe
def loan_detail(request, pk):
    loan = get_object_or_404(Loan, owner=request.user, code=pk)
    state = loans.state(loan, request.user.profile.home_currency)
    return _render(request, pagedata_detail.loan(state))


# --- On a group trip: for everyone on it ---------------------------------------


@login_required
@require_safe
def group_stop(request, code, pk):
    trip = _trip(request, code)
    stop = _one(TripStop, trip, pk)
    stop.trip = trip
    return _render(request, pagedata_detail.group_stop(trip, stop, request.user))


@login_required
@require_safe
def group_task(request, code, pk):
    trip = _trip(request, code)
    task = _one(TripTask, trip, pk)
    task.trip = trip
    return _render(request, pagedata_detail.group_task(trip, task, request.user))


@login_required
@require_safe
def group_cost(request, code, pk):
    trip = _trip(request, code)
    cost = _cost(trip, pk)
    cost.trip = trip
    return _render(request, pagedata_detail.group_cost(trip, cost, request.user))

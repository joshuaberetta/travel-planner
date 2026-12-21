"""Budgets and expenses (D3): owner-only money pages."""

from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models.functions import ExtractYear
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from . import billing, money, services, trips
from .models import Booking, Expense, Stay, Trip


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@login_required
@billing.requires("money")
def money_overview(request):
    user = request.user
    home = user.profile.home_currency
    trip = None
    if _int(request.GET.get("trip")):
        try:
            trip = trips.get_trip(user, _int(request.GET["trip"]))
        except services.NotFound as exc:
            raise Http404 from exc
    this_year = timezone.localdate().year
    year = _int(request.GET.get("year")) or this_year
    claim = request.GET.get("claim")
    if claim not in (Expense.Claim.REIMBURSABLE, Expense.Claim.CLAIMED):
        claim = None
    if claim:
        rows = money.expense_rows(Expense.objects.filter(owner=user, claim=claim))
    elif trip:
        rows = money.rows_for(user, trip=trip)
    else:
        rows = money.rows_for(user, date(year, 1, 1), date(year, 12, 31))
    totals = money.total(rows, home)
    years = set(
        Expense.objects.filter(owner=user)
        .annotate(y=ExtractYear("date"))
        .values_list("y", flat=True)
        .distinct()
    )
    years |= {b.local_start.year for b in Booking.objects.filter(owner=user, cost__isnull=False)}
    years |= {this_year, year}
    titles = dict(Trip.objects.filter(owner=user).values_list("pk", "title"))
    owed, owed_missing = money.balances(user, home)
    return render(
        request,
        "travel/money.html",
        {
            "trip": trip,
            "claim": claim and Expense.Claim(claim).label,
            "year": year,
            "years": sorted(years),
            "rows": rows,
            "totals": totals,
            "home": home,
            "balances": owed,
            "balances_missing": owed_missing,
            "categories": [
                (label, *totals.by_category[key])
                for key, label in Expense.Kind.choices
                if key in totals.by_category
            ],
            "months": sorted(totals.by_month.items()),
            "by_trip": sorted(
                ((titles.get(pk, "No trip"), pk, *v) for pk, v in totals.by_trip.items()),
                key=lambda t: (t[1] is None, t[0]),
            ),
        },
    )


def _get(request, pk):
    try:
        return services.get_editable(request.user, Expense, pk)
    except services.NotFound as exc:
        raise Http404 from exc


def _back(expense):
    trip_id = expense.trip_id or (expense.stay.trip_id if expense.stay_id else None)
    if trip_id:
        return reverse("travel:money") + f"?trip={trip_id}"
    return reverse("travel:money") + f"?year={expense.date.year}"


def _form_page(request, form, title, expense=None):
    if request.method == "POST":
        try:
            saved = services.save_form(request.user, form, channel="web")
        except services.ServiceError:
            pass  # the form shows its errors
        else:
            messages.success(request, f"Saved “{saved}”.")
            return redirect(_back(saved))
    return render(
        request, "travel/expense_edit.html", {"form": form, "title": title, "expense": expense}
    )


def _initial(request) -> dict:
    """Prefill from ?trip=, ?stay= or ?booking=."""
    user, get, initial = request.user, request.GET, {}
    if _int(get.get("trip")) and Trip.objects.filter(owner=user, pk=_int(get["trip"])).exists():
        initial["trip"] = _int(get["trip"])
    if _int(get.get("stay")):
        try:
            stay = services.get_editable(user, Stay, _int(get["stay"]))
        except services.NotFound:
            stay = None
        if stay:
            initial.update(
                stay=stay.pk,
                trip=stay.trip_id,
                date=stay.start_date,
                is_work=stay.category == "work",
            )
    if _int(get.get("booking")):
        b = Booking.objects.filter(owner=user, pk=_int(get["booking"])).first()
        if b:
            initial.update(
                booking=b.pk,
                description=b.label,
                category=money.BOOKING_CATEGORY.get(b.kind, Expense.Kind.TRANSPORT),
                date=b.local_start.date(),
                actual=b.cost,
                stay=b.stay_id,
                trip=b.trip_id or (b.stay.trip_id if b.stay_id else None),
                is_work=bool(b.stay_id and b.stay.category == "work"),
            )
            if b.currency:
                initial["currency"] = b.currency
    return initial


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def expense_create(request):
    form = services.expense_form(request.user, request.POST or None, initial=_initial(request))
    return _form_page(request, form, "New budget line or expense")


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def expense_edit(request, pk):
    expense = _get(request, pk)
    form = services.expense_form(request.user, request.POST or None, instance=expense)
    return _form_page(request, form, f"Edit {expense}", expense)


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def expense_delete(request, pk):
    expense = _get(request, pk)
    if request.method == "POST":
        back = _back(expense)
        label = services.delete(request.user, expense, channel="web")
        messages.success(request, f"Deleted “{label}”.")
        return redirect(back)
    return render(request, "travel/confirm_delete.html", {"object": expense, "kind": "expense"})


@login_required
@billing.requires("money")
@require_POST
def settle(request, person_pk):
    """Mark this person settled on every open shared expense (logged)."""
    owed, _ = money.balances(request.user, request.user.profile.home_currency)
    balance = next((b for b in owed if b.person.pk == person_pk), None)
    if balance is None:
        raise Http404
    for expense in Expense.objects.filter(owner=request.user, pk__in=balance.expense_ids):
        settled = [p.pk for p in expense.settled_with.all()] + [person_pk]
        services.save_expense(request.user, {"settled_with": settled}, expense, channel="web")
    messages.success(request, f"Settled up with {balance.person.name}.")
    return redirect("travel:money")

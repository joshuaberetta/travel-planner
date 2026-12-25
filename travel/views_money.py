"""Budgets and expenses (D3): owner-only money pages."""

from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models.functions import ExtractYear
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from . import billing, costs, forms_json, money, pagedata, pots, services, trips
from .dates import write
from .models import Booking, Expense, Stay, Trip
from .pages import render_page, url
from .views import confirm_delete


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
    today = timezone.localdate()
    this_year = today.year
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
    titles = dict(Trip.objects.filter(owner=user, pot=False).values_list("pk", "title"))
    owed, owed_missing = money.balances(user, home)
    amount = pagedata.amount

    def row(r) -> dict:
        home_value = r.actual_home if r.actual_home is not None else r.planned_home
        return {
            "key": (
                f"p{r.pot[2]}" if r.pot else f"e{r.expense.pk}" if r.expense else f"b{r.booking.pk}"
            ),
            "pot": ({"title": r.pot[0], "url": url("group_costs", r.pot[1])} if r.pot else None),
            "date": write(r.date, "j M"),
            "description": r.description,
            "is_work": r.is_work,
            "claim": r.expense.get_claim_display() if r.claim and r.expense else "",
            "from_booking": bool(r.booking),
            "upcoming": r.date > today,
            "people": r.others + 1 if r.others else 0,
            "category": r.category_label,
            "planned": f"{amount(r.planned)} {r.currency}" if r.planned is not None else "",
            "actual": f"{amount(r.actual)} {r.currency}" if r.actual is not None else "",
            "converted": r.converted,
            "share": amount(home_value) if r.converted else "",
            "edit_url": url("expense_edit", r.expense.code) if r.expense else None,
            "booking_url": url("booking_edit", r.booking.code) if r.booking else None,
            "track_url": (
                url("expense_create") + f"?booking={r.booking.pk}" if r.booking else None
            ),
        }

    def pair(label, values, link=None) -> dict:
        return {
            "label": label,
            "planned": amount(values[0]),
            "actual": amount(values[1]),
            "url": link,
        }

    by_trip = sorted(
        ((titles.get(pk, _("No trip")), pk, v) for pk, v in totals.by_trip.items()),
        key=lambda t: (t[1] is None, t[0]),
    )
    plain = not trip and not claim
    return render_page(
        request,
        "money/Money",
        {
            "trip": (
                {"id": trip.pk, "title": trip.title, "url": url("trip_detail", trip.code)}
                if trip
                else None
            ),
            "claim": Expense.Claim(claim).label if claim else "",
            "year": year,
            "years": sorted(years),
            "home": home,
            "totals": pagedata.totals_card(totals, home),
            "work": amount(totals.work),
            "personal": amount(totals.personal),
            "add_url": url("expense_create") + (f"?trip={trip.pk}" if trip else ""),
            "pots": (
                {
                    "list": [
                        {
                            "title": p.title,
                            "url": url("group_costs", p.code),
                            "people": [costs.name(m) for m in costs.people(p)],
                        }
                        for p in pots.my_pots(user)
                    ],
                    "can_start": pots.can_start(user),
                    "new_url": url("pot_new"),
                    "pricing": url("pricing"),
                }
                if plain
                else None
            ),
            "balances": [
                {
                    "person": b.person.name,
                    "owes_you": b.owes_you,
                    "size": amount(b.size),
                    "items": len(b.expense_ids),
                    "settle_url": url("settle", b.person.pk),
                }
                for b in owed
            ]
            if plain
            else [],
            "balances_missing": owed_missing if plain else 0,
            "rows": [row(r) for r in rows],
            "categories": [
                pair(label, totals.by_category[key])
                for key, label in Expense.Kind.choices
                if key in totals.by_category
            ],
            "months": [pair(write(month, "F"), v) for month, v in sorted(totals.by_month.items())]
            if plain
            else [],
            "by_trip": [
                pair(title, v, f"{url('money')}?trip={pk}" if pk else None)
                for title, pk, v in by_trip
            ]
            if plain
            else [],
        },
        title=_("Money"),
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
            messages.success(request, _("Saved “%(saved)s”.") % {"saved": saved})
            return redirect(_back(saved))
    return render_page(
        request,
        "money/ExpenseForm",
        {
            "heading": title,
            "form": forms_json.describe(form),
            "cancel": _back(expense) if expense else url("money"),
            "delete_url": url("expense_delete", expense.code) if expense else None,
        },
        title=title,
        status=422 if form.is_bound else 200,
    )


def _initial(request) -> dict:
    """Prefill from ?trip=, ?stay= or ?booking=."""
    user, get, initial = request.user, request.GET, {}
    if (
        _int(get.get("trip"))
        and Trip.objects.filter(owner=user, pot=False, pk=_int(get["trip"])).exists()
    ):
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
    return _form_page(request, form, _("New budget line or expense"))


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def expense_edit(request, pk):
    expense = _get(request, pk)
    form = services.expense_form(request.user, request.POST or None, instance=expense)
    return _form_page(request, form, _("Edit %(expense)s") % {"expense": expense}, expense)


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def expense_delete(request, pk):
    expense = _get(request, pk)
    if request.method == "POST":
        back = _back(expense)
        label = services.delete(request.user, expense, channel="web")
        messages.success(request, _("Deleted “%(label)s”.") % {"label": label})
        return redirect(back)
    return confirm_delete(request, expense, "expense", url("expense_edit", expense.code))


@login_required
@billing.requires("money")
@require_POST
def settle(request, person_pk):
    """Mark this person settled on every open shared expense (logged)."""
    owed, _rest = money.balances(request.user, request.user.profile.home_currency)
    balance = next((b for b in owed if b.person.pk == person_pk), None)
    if balance is None:
        raise Http404
    for expense in Expense.objects.filter(owner=request.user, pk__in=balance.expense_ids):
        settled = [p.pk for p in expense.settled_with.all()] + [person_pk]
        services.save_expense(request.user, {"settled_with": settled}, expense, channel="web")
    messages.success(request, _("Settled up with %(name)s.") % {"name": balance.person.name})
    return redirect("travel:money")

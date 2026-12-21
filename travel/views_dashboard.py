"""The private dashboard (D4)."""

from datetime import date

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone

from . import billing, dashboard, money


@login_required
def dashboard_view(request):
    user = request.user
    home = user.profile.home_currency
    year = timezone.localdate().year
    context = {"home": home, "year": year, "has_money": billing.has_feature(user, "money")}
    actions = dashboard.actions(user)
    if context["has_money"]:
        context.update(
            bookings=dashboard.upcoming_bookings(user),
            trip_budgets=dashboard.trip_budgets(user),
            totals=money.total(money.rows_for(user, date(year, 1, 1), date(year, 12, 31)), home),
        )
    else:
        # Lodging, claims, budgets and settling up all need bookings and money.
        actions = [a for a in actions if a.kind not in MONEY_ACTIONS]
    context["actions"] = actions
    return render(request, "travel/dashboard.html", context)


MONEY_ACTIONS = {"lodging", "claim", "chase", "settle", "over_budget"}

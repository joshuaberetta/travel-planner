"""The private dashboard (D4)."""

from datetime import date

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone

from . import dashboard, money


@login_required
def dashboard_view(request):
    user = request.user
    home = user.profile.home_currency
    year = timezone.localdate().year
    year_totals = money.total(money.rows_for(user, date(year, 1, 1), date(year, 12, 31)), home)
    return render(
        request,
        "travel/dashboard.html",
        {
            "actions": dashboard.actions(user),
            "bookings": dashboard.upcoming_bookings(user),
            "trip_budgets": dashboard.trip_budgets(user),
            "totals": year_totals,
            "home": home,
            "year": year,
        },
    )

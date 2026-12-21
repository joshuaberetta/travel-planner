"""Trips (D1): private groupings of the user's own stays."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from . import access, money, services, trips
from .forms import TripForm


def _get(request, pk):
    try:
        return trips.get_trip(request.user, pk)
    except services.NotFound as exc:
        raise Http404 from exc


@login_required
def trip_list(request):
    upcoming, past = trips.list_trips(request.user)
    return render(request, "travel/trips.html", {"upcoming": upcoming, "past": past})


@login_required
@require_http_methods(["GET", "POST"])
def trip_create(request):
    form = TripForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        trip = trips.save_trip(request.user, form)
        messages.success(request, f"Made “{trip}”. Now pick its stays.")
        return redirect("travel:trip_detail", trip.pk)
    return render(request, "travel/trip_edit.html", {"form": form, "title": "New trip"})


@login_required
@require_http_methods(["GET", "POST"])
def trip_edit(request, pk):
    trip = _get(request, pk)
    form = TripForm(request.POST or None, instance=trip)
    if request.method == "POST" and form.is_valid():
        trips.save_trip(request.user, form)
        messages.success(request, f"Saved “{trip}”.")
        return redirect("travel:trip_detail", trip.pk)
    return render(
        request, "travel/trip_edit.html", {"form": form, "title": f"Edit {trip}", "trip": trip}
    )


@login_required
@require_http_methods(["GET", "POST"])
def trip_detail(request, pk):
    trip = _get(request, pk)
    if request.method == "POST":
        try:
            added, removed = trips.set_stays(
                request.user, trip, request.POST.getlist("stays"), channel="web"
            )
        except services.ServiceError as e:
            problems = "; ".join(m for msgs in e.errors.values() for m in msgs) or str(e)
            messages.error(request, f"Couldn't update the stays: {problems}")
        else:
            if added or removed:
                messages.success(request, f"Added {added}, removed {removed}.")
        return redirect("travel:trip_detail", trip.pk)
    return render(
        request,
        "travel/trip_detail.html",
        {
            "summary": trips.trip_summary(request.user, trip),
            "candidates": trips.candidates(request.user, trip),
            "bookings": trips.bookings(request.user, trip),
            "totals": money.total(
                money.rows_for(request.user, trip=trip), request.user.profile.home_currency
            ),
            "home": request.user.profile.home_currency,
            "L": access.Level,
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def trip_delete(request, pk):
    trip = _get(request, pk)
    if request.method == "POST":
        title = trips.delete_trip(request.user, trip)
        messages.success(request, f"Deleted “{title}”. Its stays are still in your plan.")
        return redirect("travel:trips")
    return render(
        request,
        "travel/confirm_delete.html",
        {"object": trip, "kind": "trip", "warning": "Its stays stay in your plan."},
    )

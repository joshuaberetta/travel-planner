"""Bookings (D2): flights, trains, lodging and the like. Owner-only."""

from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from . import billing, services, trips
from .forms import TIME_ZONES
from .models import Booking, Stay


def _get(request, pk):
    try:
        return services.get_editable(request.user, Booking, pk)
    except services.NotFound as exc:
        raise Http404 from exc


def _back(booking):
    if booking.stay_id:
        return reverse("travel:stay_detail", args=[booking.stay.code])
    if booking.trip_id:
        return reverse("travel:trip_detail", args=[booking.trip.code])
    return reverse("travel:bookings")


@login_required
@billing.requires("money")
def booking_list(request):
    mine = Booking.objects.filter(owner=request.user).select_related("stay", "trip")
    since = timezone.now() - timedelta(days=1)
    upcoming = [b for b in mine if (b.ends_at or b.starts_at) >= since]
    past = sorted(
        (b for b in mine if (b.ends_at or b.starts_at) < since),
        key=lambda b: b.starts_at,
        reverse=True,
    )
    return render(request, "travel/bookings.html", {"upcoming": upcoming, "past": past})


def _form_page(request, form, title, booking=None):
    if request.method == "POST":
        try:
            saved = services.save_form(request.user, form, channel="web")
        except services.ServiceError:
            pass  # the form shows its errors
        else:
            messages.success(request, f"Saved “{saved}”.")
            return redirect(_back(saved))
    return render(
        request,
        "travel/booking_edit.html",
        {"form": form, "title": title, "booking": booking, "time_zones": TIME_ZONES},
    )


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def booking_create(request):
    initial = {}
    stay_id, trip_id = request.GET.get("stay"), request.GET.get("trip")
    if stay_id:
        try:
            stay = services.get_editable(request.user, Stay, stay_id)
        except (services.NotFound, ValueError):
            stay = None
        if stay is not None:
            initial.update(
                stay=stay.pk, trip=stay.trip_id, destination=stay.place.city or stay.place.name
            )
    if trip_id:
        try:
            initial["trip"] = trips.get_trip(request.user, int(trip_id)).pk
        except (services.NotFound, ValueError):
            pass
    form = services.booking_form(request.user, request.POST or None, initial=initial)
    return _form_page(request, form, "New booking")


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def booking_edit(request, pk):
    booking = _get(request, pk)
    form = services.booking_form(request.user, request.POST or None, instance=booking)
    return _form_page(request, form, f"Edit {booking}", booking)


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def booking_delete(request, pk):
    booking = _get(request, pk)
    if request.method == "POST":
        back = _back(booking)
        label = services.delete(request.user, booking, channel="web")
        messages.success(request, f"Deleted “{label}”.")
        return redirect(back)
    return render(request, "travel/confirm_delete.html", {"object": booking, "kind": "booking"})

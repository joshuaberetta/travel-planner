"""Trips (D1): private groupings of the user's own stays."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods

from . import (
    billing,
    budgets,
    findings,
    forms_json,
    group,
    journeys,
    money,
    packing,
    pagedata,
    pagedata_group,
    paging,
    partners,
    services,
    sharing,
    signals,
    switches,
    trips,
    views_partners,
)
from .forms import TripForm
from .models import ShareLevel
from .pages import render_page, url
from .views import confirm_delete

MAX_LOOSE = 12  # stays without a trip, on the Trips page and the form for a new one


def _get(request, pk):
    try:
        return trips.get_trip(request.user, pk)
    except services.NotFound as exc:
        raise Http404 from exc


@login_required
def trip_list(request):
    upcoming, past = trips.list_trips(request.user)
    past, pager = paging.cut(request, past, size=24, anchor="past")
    return render_page(
        request,
        "trips/Trips",
        {
            "upcoming": [pagedata.trip_card(s) for s in upcoming],
            "past": [pagedata.trip_card(s) for s in past],
            "loose": [
                {
                    "id": s.pk,
                    "label": s.label,
                    "dates": pagedata.dates(s),
                    "url": url("stay_detail", s.code),
                    "make": url("trip_create") + f"?stay={s.pk}",
                }
                for s in trips.loose_stays(request.user)[:MAX_LOOSE]
            ],
            "pager": pager,
            "group_trips": [
                pagedata_group.card(t, request.user) for t in group.my_trips(request.user)
            ],
            "invitations": [pagedata_group.invitation(m) for m in group.invitations(request.user)],
        },
        title=_("Trips"),
    )


def _pick(stay, user, picked: bool) -> dict:
    return {
        "id": stay.pk,
        "label": stay.label,
        "dates": pagedata.dates(stay),
        "person": "" if stay.person.user_id == user.pk else stay.person.name,
        "picked": picked,
    }


def _changed(added: int, removed: int) -> str:
    """What picking stays did: "Added 1 stay." """
    said = []
    if added:
        more = ngettext("Added %(count)s stay.", "Added %(count)s stays.", added)
        said.append(more % {"count": added})
    if removed:
        fewer = ngettext("Took out %(count)s stay.", "Took out %(count)s stays.", removed)
        said.append(fewer % {"count": removed})
    return " ".join(said)


def _form_page(request, form, heading, trip=None, stays=(), seen=""):
    groups = (
        [
            {"name": row["name"], "label": row["group"].name, "value": row["value"] or ""}
            for row in sharing.group_rows(request.user, trip)
        ]
        if trip
        else []
    )
    return render_page(
        request,
        "trips/TripForm",
        {
            "heading": heading,
            "form": forms_json.describe(form),
            "stays": list(stays),
            "seen": seen,
            "groups": groups,
            "group_levels": [list(c) for c in ShareLevel.choices],
            "cancel": url("trip_detail", trip.code) if trip else url("trips"),
        },
        title=heading,
        status=422 if form.is_bound else 200,
    )


@login_required
@require_http_methods(["GET", "POST"])
def trip_create(request):
    user = request.user
    loose = list(trips.loose_stays(user)[:MAX_LOOSE])
    chosen = request.POST.getlist("stays") or [request.GET.get("stay", "")]
    first = next((s for s in loose if [str(s.pk)] == chosen), None)
    initial = {"title": first.label[:200]} if first else {}
    form = TripForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            trip = trips.save_trip(user, form)
            added, _removed = trips.set_stays(user, trip, request.POST.getlist("stays"), "web")
        said = _("Made “%(trip)s”.") if added else _("Made “%(trip)s”. Now pick its stays.")
        messages.success(request, said % {"trip": trip})
        return redirect("travel:trip_detail", trip.code)
    picks = [_pick(s, user, str(s.pk) in chosen) for s in loose]
    return _form_page(request, form, _("New trip"), stays=picks)


@login_required
@require_http_methods(["GET", "POST"])
def trip_edit(request, pk):
    trip = _get(request, pk)
    heading, seen = _("Edit %(trip)s") % {"trip": trip}, partners.mark(trip)
    form = TripForm(request.POST or None, instance=trip)
    if partners.with_whom(request.user, trip):
        form.fields["notes"].help_text = ""  # not private while it is edited together
    if request.method == "POST":
        if form.is_valid():
            try:
                with transaction.atomic():
                    partners.check(request.user, trip, request.POST.get("seen"))
                    trips.save_trip(request.user, form)
                    if sharing.save_levels(request.user, trip, request.POST):
                        signals.resync_for(request.user.person)
            except partners.Behind as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("Saved “%(trip)s”.") % {"trip": trip})
                return redirect("travel:trip_detail", trip.code)
        else:
            seen = request.POST.get("seen", "")
    return _form_page(request, form, heading, trip, seen=seen)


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
            messages.error(
                request, _("Couldn't update the stays: %(problems)s") % {"problems": problems}
            )
        else:
            if added or removed:
                messages.success(request, _changed(added, removed))
        return redirect("travel:trip_detail", trip.code)
    user = request.user
    summary = trips.trip_summary(user, trip)
    home = user.profile.home_currency
    has_money = billing.has_feature(user, "money")

    booked = list(trips.bookings(user, trip).prefetch_related("files")) if has_money else []
    days = journeys.travel_days(booked)

    def travel_before(stay) -> list:
        """Travel days up to the day this stay starts, not shown yet."""
        taken = [d for d in days if d["date"] <= stay.start_date.isoformat()]
        del days[: len(taken)]
        return taken

    def leg(item) -> dict:
        stay = item.stay
        return {
            "travel_before": travel_before(stay),
            "id": stay.pk,
            "label": stay.label,
            "url": url("stay_detail", stay.code),
            "dates": pagedata.dates(stay),
            "nights": None if stay.date_precision == "month" else stay.nights,
            "person": "" if stay.person.user_id == user.pk else stay.person.name,
            "plans": [
                {**p, "url": url("booking_detail", p["code"])} for p in journeys.plans(booked, stay)
            ],
            "gap_before": item.gap_before,
            "overlap_before": item.overlap_before,
            "events": [
                {
                    "id": e.pk,
                    "title": e.title,
                    "url": url("event_detail", e.code),
                    "dates": pagedata.dates(e),
                    "category": e.category,
                    "category_label": e.get_category_display(),
                }
                for e in item.events
            ],
        }

    props = {
        "trip": {
            "id": trip.pk,
            "title": trip.title,
            "notes": trip.notes,
            "dates": pagedata.trip_span(summary),
            "stays": len(summary.legs),
            "nights": summary.nights,
            "approximate": summary.approximate,
            "places": summary.places,
            "countries": summary.countries,
        },
        "urls": {
            "edit": url("trip_edit", trip.code),
            "delete": url("trip_delete", trip.code),
            "add_event": url("event_create") + f"?trip={trip.pk}",
            "add_booking": url("booking_create") + f"?trip={trip.pk}",
            "add_expense": url("expense_create") + f"?trip={trip.pk}",
            "add_step": url("todo_new") + f"?trip={trip.pk}",
            "money": url("money") + f"?trip={trip.pk}",
        },
        "legs": (legs := [leg(item) for item in summary.legs]),
        "steps": [pagedata.finding_row(f, show_stay=True) for f in findings.for_trip(user, trip)],
        "travel_after": days if legs else [],
        "travel_alone": [] if legs else days,
        "loose_events": [
            {
                "id": e.pk,
                "title": e.title,
                "url": url("event_detail", e.code),
                "dates": pagedata.dates(e),
                "place": e.place.name if e.place else "",
                "category": e.category,
                "category_label": e.get_category_display(),
            }
            for e in summary.loose_events
        ],
        "candidates": [_pick(s, user, s.trip_id == trip.pk) for s in trips.candidates(user, trip)],
        "bookings": None,
        "totals": None,
        "budget": None,
        "group": {
            "shared": trip.shared,
            "url": url("group_trip", trip.code) if trip.shared else url("group_start", trip.code),
            "members": group.joined(trip).count() if trip.shared else 0,
            "plus": billing.has_feature(user, "group_trips"),
        },
    }
    if has_money:
        props["bookings"] = [pagedata.booking_row(b, context=True) for b in booked]
        sums = money.total(money.rows_for(user, trip=trip), home)
        props["totals"] = budgets.in_totals(pagedata.totals_card(sums, home), user, trip)
        props["budget"] = budgets.card(user, trip)
    if switches.on(user, "packing"):
        props["packing"] = packing.card(user, trip=trip)
    props |= views_partners.on_trip(user, trip)
    return render_page(request, "trips/Trip", props, title=trip.title)


@login_required
@require_http_methods(["GET", "POST"])
def trip_delete(request, pk):
    trip = _get(request, pk)
    if request.method == "POST":
        title = trips.delete_trip(request.user, trip)
        messages.success(
            request, _("Deleted “%(title)s”. Its stays are still in your plan.") % {"title": title}
        )
        return redirect("travel:trips")
    return confirm_delete(
        request,
        trip,
        "trip",
        url("trip_detail", trip.code),
        (
            _(
                "This is a group trip: its route, tasks, ideas and feed go for everyone on it. "
                "Your stays stay in your plan."
            )
            if trip.shared
            else _("Its stays stay in your plan.")
        ),
        packing.stays_behind(request.user, trip=trip),
    )


@login_required
def tailor(request):
    """Tailor-made trips with local guides and small businesses: not built
    yet. This page says what is coming (BUILD_PLAN "Tailor-made trips")."""
    return render_page(request, "trips/Tailor", {}, title=_("Tailor-made trips"))

"""Bookings (D2): flights, trains, lodging and the like. Owner-only."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods

from . import (
    billing,
    booking_files,
    booking_types,
    chat_files,
    forms_json,
    group,
    handovers,
    notify,
    pagedata,
    paging,
    partners,
    paste,
    services,
    stored,
    trips,
)
from .forms import LEG_KINDS, TIME_ZONES
from .models import Booking, Stay
from .pages import render_page, url
from .views import confirm_delete


def _get(request, pk):
    try:
        return services.get_editable(request.user, Booking, pk)
    except services.NotFound as exc:
        raise Http404 from exc


def _back(booking):
    if booking.stay_id:
        return reverse("travel:stay_detail", args=[booking.stay.code])
    if booking.trip_id and booking.trip.owner_id != booking.owner_id:  # someone's group trip
        return reverse("travel:group_trip", args=[booking.trip.code]) + "?tab=bookings"
    if booking.trip_id:
        return reverse("travel:trip_detail", args=[booking.trip.code])
    return reverse("travel:bookings")


@login_required
@billing.requires("money")
def booking_list(request):
    mine = list(
        Booking.objects.filter(owner=request.user)
        .select_related("stay", "trip")
        .prefetch_related("files")
    )
    types = booking_types.in_use(mine)
    # A type with nothing in it can still be asked for, by an old bookmark: it says so.
    chosen = request.GET.get("type", "")
    if chosen not in booking_types.TYPES:
        chosen = ""
    kinds = booking_types.kinds(chosen) if chosen else ()
    if chosen:
        mine = [b for b in mine if b.kind in kinds]
    now = timezone.now()

    def over(b):
        return booking_types.is_over(b, now)

    first = booking_types.starts_as(chosen) if chosen else ""

    upcoming = handovers.sort_bookings(b for b in mine if not over(b))
    past = sorted(
        (b for b in mine if over(b)),
        key=lambda b: b.starts_at,
        reverse=True,
    )
    shown, pager = paging.cut(request, past, size=30, anchor="past")
    return render_page(
        request,
        "bookings/Bookings",
        {
            "upcoming": [pagedata.booking_row(b, context=True) for b in upcoming],
            "past": [pagedata.booking_row(b, context=True) for b in shown],
            "past_total": len(past),
            "pager": pager,
            "type": chosen,
            "types": [
                {"key": key, "label": booking_types.TYPES[key][0]}
                for key in booking_types.TYPES
                if key in types or key == chosen
            ]
            if len(types) > 1 or chosen
            else [],
            # A new booking starts as the type being looked at.
            "add_url": url("booking_create") + (f"?kind={first}" if first else ""),
        },
        title=_("Bookings"),
    )


def _form_page(request, form, title, booking=None, sent=None, offer=None):
    if request.method == "POST":
        try:
            saved = services.save_form(request.user, form, channel="web")
        except services.ServiceError:
            pass  # the form shows its errors
        else:
            group.clean_booking_sharing(saved)
            chat_files.follow(request, sent, offer, saved)
            messages.success(request, _("Saved “%(saved)s”.") % {"saved": saved})
            return redirect(url("booking_detail", saved.code))
    return render_page(
        request,
        "bookings/BookingForm",
        {
            "heading": title,
            "form": forms_json.describe(form),
            "time_zones": list(TIME_ZONES),
            # A new booking: the clock where it is, and where a journey to it leaves from.
            "zones": form.zones,
            # Where a pasted confirmation goes to be read, for a new booking.
            "paste_url": url("booking_paste") if booking is None and paste.on() else None,
            "cancel": url("booking_detail", booking.code) if booking else url("bookings"),
            "delete_url": url("booking_delete", booking.code) if booking else None,
            "leg_kinds": [[k, str(dict(Booking.Kind.choices)[k])] for k in LEG_KINDS],
            # Files are attached once the booking exists.
            "ticket": {
                "files": booking_files.shown(booking),
                "upload": url("booking_ticket", booking.code),
                "max": booking_files.MAX_FILES,
                **_with_partners(request.user, booking),
            }
            if booking
            else None,
            # One sent to Vee that goes on it when it is saved.
            "with_file": chat_files.waiting_row(sent),
        },
        title=title,
        status=422 if form.is_bound else 200,
    )


def _with_partners(user, booking) -> dict:
    """Who edits the booking's stay with its owner, and the documents those see."""
    rows = partners.with_whom(user, booking.stay) if booking.stay_id else []
    if not rows:
        return {}
    return {
        "partners": [notify.display_name(r.partnership.other(user)) for r in rows],
        "shared": [f.pk for f in booking.files.all() if f.with_partner],
    }


@login_required
@require_http_methods(["GET", "POST"])
def booking_create(request):
    stay = None
    if request.GET.get("stay"):
        try:
            stay = partners.get_shared(request.user, Stay, request.GET["stay"])
        except services.NotFound:
            pass
    return _partner_booking(request, stay) if stay else _own_booking(request)


def _partner_booking(request, stay):
    """A booking added to a stay edited together: it is its owner's."""
    try:
        form = partners.booking_form(request.user, stay, request.POST or None)
    except services.ServiceError as exc:
        raise Http404 from exc
    if request.method == "POST":
        try:
            saved = partners.save(request.user, form)
        except services.NotFound as exc:
            raise Http404 from exc
        except services.ServiceError:
            pass  # the form shows its errors
        else:
            messages.success(request, _("Saved “%(saved)s”.") % {"saved": saved})
            return redirect(url("stay_detail", stay.code))
    title = _("New booking")
    return render_page(
        request,
        "bookings/BookingForm",
        {
            "heading": title,
            "form": forms_json.describe(form),
            "time_zones": list(TIME_ZONES),
            "cancel": url("stay_detail", stay.code),
            "delete_url": None,
            "leg_kinds": [],
            "ticket": None,
            "for_partner": notify.display_name(stay.person.user),
        },
        title=title,
        status=422 if form.is_bound else 200,
    )


@billing.requires("money")
def _own_booking(request):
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
    if request.GET.get("kind") in Booking.Kind.values:
        initial["kind"] = request.GET["kind"]
    sent, offer, said = chat_files.initial(request.user, request.GET)
    initial.update(said)
    form = services.booking_form(request.user, request.POST or None, initial=initial)
    return _form_page(request, form, _("New booking"), sent=sent, offer=offer)


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def booking_paste(request):
    """A pasted confirmation: POST has it read, and the page waits until its
    drafts are there to check. The text is kept nowhere (travel/paste.py)."""
    if not paste.on():
        raise Http404
    here, text, error, waiting = reverse("travel:booking_paste"), "", "", False
    if request.method == "POST":
        text = request.POST.get("text", "")
        try:
            run = paste.start(request.user, text)
        except paste.PasteError as exc:
            error = str(exc)
        else:
            return redirect(f"{here}?read={run.pk}")
    elif request.GET.get("read", "").isdecimal():
        run = paste.get(request.user, int(request.GET["read"][:18]))
        if run is None:
            raise Http404
        waiting = paste.working(run)
        if not waiting:
            if run.status == run.Status.OK and run.findings:
                n = run.findings
                messages.success(
                    request,
                    ngettext(
                        "%(count)s booking read. Check it, then save it.",
                        "%(count)s bookings read. Check them, then save them.",
                        n,
                    )
                    % {"count": n},
                )
                return redirect("travel:drafts")
            if run.status == run.Status.OK and run.error == paste.SAVED:
                messages.success(request, _("That booking is already saved, just as it says."))
                return redirect("travel:bookings")
            error = (
                _("No confirmed booking was found in that text.")
                if run.status == run.Status.OK
                else _("The text couldn't be read this time. Paste it again, or fill in the form.")
            )
    return render_page(
        request,
        "bookings/Paste",
        {
            "text": text,
            "error": error,
            "waiting": waiting,
            "paste_url": url("booking_paste"),
            "form_url": url("booking_create"),
        },
        title=_("Paste a confirmation"),
        status=422 if request.method == "POST" else 200,
    )


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def booking_edit(request, pk):
    booking = _get(request, pk)
    form = services.booking_form(request.user, request.POST or None, instance=booking)
    return _form_page(request, form, _("Edit %(booking)s") % {"booking": booking}, booking)


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def booking_delete(request, pk):
    booking = _get(request, pk)
    if request.method == "POST":
        back = _back(booking)
        label = services.delete(request.user, booking, channel="web")
        messages.success(request, _("Deleted “%(label)s”.") % {"label": label})
        return redirect(back)
    return confirm_delete(request, booking, "booking", url("booking_detail", booking.code))


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def booking_ticket(request, pk):
    """Put documents on a booking, or take one away (POST). GET: where the one
    ticket of a booking was before it could hold several."""
    booking = _get(request, pk)
    if request.method == "GET":
        first = booking.files.first()
        if first is None:
            raise Http404
        return redirect("travel:booking_file", first.pk)
    back = redirect("travel:booking_edit", booking.code)
    try:
        if request.POST.get("share"):
            on = request.POST.get("on") == "1"
            row = booking_files.share(request.user, request.POST["share"], on)
            said = _("They can open “%(name)s” now.") if on else _("“%(name)s” is yours alone.")
            messages.success(request, said % {"name": row.name})
            return back
        if request.POST.get("remove"):
            booking_files.remove(request.user, request.POST["remove"])
            messages.success(request, _("Removed the file."))
            return back
        uploads = request.FILES.getlist("ticket")
        if not uploads:
            messages.error(request, _("Choose a file to attach."))
            return back
        for upload in uploads:
            if upload.size > stored.MAX_BYTES:
                raise stored.FileError(_("That file is over 10 MB. Try a smaller one."))
            made = booking_files.add(request.user, booking, upload.name, upload.read())
            messages.success(request, _("Attached “%(name)s”.") % {"name": made.name})
    except services.ServiceError as exc:
        messages.error(request, str(exc))
    return back


@login_required
@require_http_methods(["GET"])
def booking_file(request, pk: int):
    """A document on a booking: the owner's, or one they share with the travel
    partner who edits its stay."""
    try:
        row = booking_files.open_to(request.user, pk)
    except services.NotFound as exc:
        raise Http404 from exc
    return stored.response(row.file, row.name, download=request.GET.get("download") == "1")

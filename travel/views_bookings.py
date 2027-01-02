"""Bookings (D2): flights, trains, lodging and the like. Owner-only."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods

from . import (
    billing,
    booking_types,
    forms_json,
    group,
    handovers,
    pagedata,
    paging,
    paste,
    services,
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
    mine = list(Booking.objects.filter(owner=request.user).select_related("stay", "trip"))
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


def _form_page(request, form, title, booking=None):
    if request.method == "POST":
        try:
            saved = services.save_form(request.user, form, channel="web")
        except services.ServiceError:
            pass  # the form shows its errors
        else:
            group.clean_booking_sharing(saved)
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
            # A file is attached once the booking exists.
            "ticket": {
                "url": url("booking_ticket", booking.code) if booking.ticket else None,
                "name": booking.ticket_name,
                "upload": url("booking_ticket", booking.code),
            }
            if booking
            else None,
        },
        title=title,
        status=422 if form.is_bound else 200,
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
    if request.GET.get("kind") in Booking.Kind.values:
        initial["kind"] = request.GET["kind"]
    form = services.booking_form(request.user, request.POST or None, initial=initial)
    return _form_page(request, form, _("New booking"))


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


TICKET_TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
MAX_TICKET = 10 * 1024 * 1024
# How each kind of file starts, so a file is what its name says.
SIGNATURES = {
    ".pdf": (b"%PDF-",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".webp": (b"RIFF",),
}


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def booking_ticket(request, pk):
    """The ticket or confirmation attached to a booking: the owner opens it
    (GET), attaches or replaces it, or takes it away (POST)."""
    booking = _get(request, pk)
    if request.method == "GET":
        if not booking.ticket:
            raise Http404
        ext = "." + booking.ticket.name.rsplit(".", 1)[-1].lower()
        response = FileResponse(
            booking.ticket.open("rb"),
            content_type=TICKET_TYPES.get(ext, "application/octet-stream"),
            filename=booking.ticket_name or f"ticket{ext}",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response
    back = redirect("travel:booking_edit", booking.code)
    upload = request.FILES.get("ticket")
    if request.POST.get("remove"):
        if booking.ticket:
            booking.ticket.delete(save=False)
        booking.ticket, booking.ticket_name = "", ""
        booking.save(update_fields=["ticket", "ticket_name", "updated"])
        messages.success(request, _("Removed the file."))
        return back
    if upload is None:
        messages.error(request, _("Choose a file to attach."))
        return back
    ext = "." + upload.name.rsplit(".", 1)[-1].lower() if "." in upload.name else ""
    if ext not in TICKET_TYPES or not upload.read(12).startswith(SIGNATURES[ext]):
        messages.error(request, _("A ticket can be a PDF, or a JPEG, PNG or WebP picture."))
        return back
    if upload.size > MAX_TICKET:
        messages.error(request, _("That file is over 10 MB. Try a smaller one."))
        return back
    upload.seek(0)
    if booking.ticket:
        booking.ticket.delete(save=False)
    booking.ticket_name = upload.name[-200:]
    booking.ticket.save(f"ticket{ext}", upload, save=False)
    booking.save(update_fields=["ticket", "ticket_name", "updated"])
    messages.success(request, _("Attached “%(name)s”.") % {"name": booking.ticket_name})
    return back

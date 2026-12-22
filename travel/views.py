import json
import logging

import sentry_sdk
from allauth.mfa.models import Authenticator
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import (
    access,
    agent,
    billing,
    calendar,
    findings,
    known,
    mcp_auth,
    present,
    services,
    sharing,
    signals,
)
from .forms import FilterForm, HomeBaseForm, ProfileForm
from .geocoding import get_or_create_place, search
from .models import Category, Event, ShareLevel, Stay

client_log = logging.getLogger("travel.browser")

CATEGORY_COLOURS = {
    Category.WORK: "#0f766e",
    Category.PERSONAL: "#d97706",
    Category.JOINT: "#7c3aed",
}


def is_htmx(request) -> bool:
    return request.headers.get("HX-Request") == "true"


def htmx_redirect(request, url):
    """Full-page redirect that works for both HTMX and plain form posts."""
    if is_htmx(request):
        response = HttpResponse(status=204)
        response["HX-Redirect"] = url
        return response
    return redirect(url)


def _filtered(request):
    form = FilterForm(request.GET or None, user=request.user)
    stays, events = form.apply(
        access.visible_stays(request.user), access.visible_events(request.user)
    )
    return form, stays, events


def page_context(request, **extra):
    return {
        "category_colours": {str(k): v for k, v in CATEGORY_COLOURS.items()},
        "map_style_url": settings.MAP_STYLE_URL,
        **extra,
    }


# --- Pages -----------------------------------------------------------------


@require_GET
def healthz(request):
    return HttpResponse("ok", content_type="text/plain")


@require_POST
def client_error(request):
    """A script error in someone's browser (static/js/errors.js), logged as an
    error so it reaches Sentry. Signed-in pages only; CSRF-checked."""
    if not request.user.is_authenticated:
        return HttpResponse(status=204)
    try:
        data = json.loads(request.body[:5000])
    except (ValueError, UnicodeDecodeError):
        return HttpResponse(status=400)
    if not isinstance(data, dict):
        return HttpResponse(status=400)

    def text(key, limit):
        return str(data.get(key) or "")[:limit]

    # One Sentry issue per distinct error, not one for every browser error.
    with sentry_sdk.new_scope() as scope:
        scope.fingerprint = ["browser", text("message", 200), text("source", 300)]
        client_log.error(
            "browser error: %s at %s:%s path=%s user=%s ua=%s\n%s",
            text("message", 500),
            text("source", 300),
            text("line", 10),
            text("path", 300),
            request.user.pk,
            request.headers.get("User-Agent", "")[:200],
            text("stack", 2000),
        )
    return HttpResponse(status=204)


@login_required
def timeline(request):
    form, _, _ = _filtered(request)
    return render(request, "travel/timeline.html", page_context(request, filter_form=form))


@login_required
def map_view(request):
    form, _, _ = _filtered(request)
    return render(request, "travel/map.html", page_context(request, filter_form=form))


@login_required
def stay_list(request):
    form, stays, events = _filtered(request)
    stays = access.with_levels(request.user, stays.prefetch_related("companions", "events"))
    context = page_context(
        request,
        filter_form=form,
        stays=stays,
        loose_events=events.filter(stay__isnull=True),
        L=access.Level,
    )
    template = "travel/_stay_table.html" if is_htmx(request) else "travel/stay_list.html"
    return render(request, template, context)


@login_required
def stay_detail(request, pk):
    try:
        # Busy-level followers only see that the person is away: no page.
        stay = services.get_stay(request.user, pk)
    except services.NotFound as exc:
        raise Http404 from exc
    events = access.visible_events(request.user).filter(stay=stay)
    map_place = present.place_dict(stay.place, coarse=stay.level < access.Level.DETAILS)
    known_matches, bookings = [], []
    stay_findings, briefs = [], []
    if stay.level >= access.Level.FULL:
        stay_findings = findings.for_stay(request.user, stay)
        briefs = agent.briefs_for(stay.place)
    if stay.level == access.Level.OWNER:
        known_matches = known.matches_for_stays(request.user, [stay]).get(stay.pk, [])
        bookings = stay.bookings.filter(owner=request.user)
    elif stay.level == access.Level.FULL:
        bookings = services.shared_bookings(stay)
    return render(
        request,
        "travel/stay_detail.html",
        page_context(
            request,
            stay=stay,
            events=events,
            editable=stay.level == access.Level.OWNER,
            L=access.Level,
            place_label=present.place_label(stay.place),
            map_lat=map_place["lat"],
            map_lng=map_place["lng"],
            known_matches=known_matches,
            bookings=bookings,
            actions=known.ACTIONS,
            stay_findings=stay_findings,
            briefs=briefs,
        ),
    )


def _form_view(request, form, template, title, success):
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            obj = services.save_form(request.user, form, channel="web")
            if sharing.save_levels(request.user, obj, request.POST):
                signals.resync_for(obj.person)
        messages.success(request, f"Saved “{obj}”.")
        return htmx_redirect(request, success(obj))
    context = page_context(
        request,
        form=form,
        title=title,
        object=form.instance,
        group_rows=sharing.group_rows(request.user, form.instance),
        group_levels=ShareLevel.choices,
    )
    if is_htmx(request) and request.method == "POST":
        return render(request, template.replace(".html", "_form.html"), context)
    return render(request, template, context)


def _get_editable(request, model, pk):
    try:
        return services.get_editable(request.user, model, pk)
    except services.NotFound as exc:
        raise Http404 from exc


@login_required
@require_http_methods(["GET", "POST"])
def stay_create(request):
    initial = {}
    if request.GET.get("start"):
        initial["start_date"] = request.GET["start"]
        initial["end_date"] = request.GET["start"]
    person = request.GET.get("person", "")
    if person.isdigit() and access.editable_people(request.user).filter(pk=person).exists():
        initial["person"] = int(person)
    form = services.stay_form(request.user, request.POST or None, initial=initial)
    return _form_view(
        request,
        form,
        "travel/stay_edit.html",
        "Add a stay",
        lambda s: reverse("travel:stay_detail", args=[s.code]),
    )


@login_required
@require_http_methods(["GET", "POST"])
def stay_edit(request, pk):
    stay = _get_editable(request, Stay, pk)
    form = services.stay_form(request.user, request.POST or None, instance=stay)
    return _form_view(
        request,
        form,
        "travel/stay_edit.html",
        f"Edit {stay.label}",
        lambda s: reverse("travel:stay_detail", args=[s.code]),
    )


@login_required
@require_http_methods(["GET", "POST"])
def stay_delete(request, pk):
    stay = _get_editable(request, Stay, pk)
    if request.method == "POST":
        label = services.delete(request.user, stay, channel="web")
        if is_htmx(request) and request.headers.get("HX-Target", "").startswith("stay-row-"):
            return HttpResponse("")  # the row removes itself
        messages.success(request, f"Deleted “{label}”.")
        return htmx_redirect(request, reverse("travel:stay_list"))
    return render(request, "travel/confirm_delete.html", {"object": stay, "kind": "stay"})


@login_required
@require_http_methods(["GET", "POST"])
def event_create(request):
    initial = {}
    stay_id = request.GET.get("stay")
    if stay_id:
        stay = _get_editable(request, Stay, stay_id)
        initial.update(
            stay=stay,
            person=stay.person,
            start_date=stay.start_date,
            end_date=stay.start_date,
            category=stay.category,
        )
    trip_id = request.GET.get("trip")
    if trip_id and trip_id.isdigit():
        trip = request.user.trips.filter(pk=trip_id).first()
        if trip:
            initial["trip"] = trip
    form = services.event_form(request.user, request.POST or None, initial=initial)
    return _form_view(request, form, "travel/event_edit.html", "Add an event", _event_success)


def _event_success(event):
    if event.stay_id:
        return reverse("travel:stay_detail", args=[event.stay.code])
    return reverse("travel:stay_list")


@login_required
@require_http_methods(["GET", "POST"])
def event_edit(request, pk):
    event = _get_editable(request, Event, pk)
    form = services.event_form(request.user, request.POST or None, instance=event)
    return _form_view(
        request, form, "travel/event_edit.html", f"Edit {event.title}", _event_success
    )


@login_required
@require_http_methods(["GET", "POST"])
def event_delete(request, pk):
    event = _get_editable(request, Event, pk)
    if request.method == "POST":
        url = _event_success(event)
        label = services.delete(request.user, event, channel="web")
        if is_htmx(request) and request.headers.get("HX-Target", "").startswith("event-row-"):
            return HttpResponse("")
        messages.success(request, f"Deleted “{label}”.")
        return htmx_redirect(request, url)
    return render(request, "travel/confirm_delete.html", {"object": event, "kind": "event"})


@login_required
@require_http_methods(["GET", "POST"])
def profile(request):
    person = request.user.person
    prof = request.user.profile
    form = ProfileForm(
        request.POST or None,
        initial={
            "name": person.name,
            "colour": person.colour,
            "overlap_radius_km": prof.overlap_radius_km,
            "reach_out": prof.reach_out,
            "share_email": prof.share_email,
            "overlap_emails": prof.overlap_emails,
            "reach_out_weeks": prof.reach_out_weeks,
            "home_currency": prof.home_currency,
        },
    )
    home = HomeBaseForm(request.POST or None, prefix="home")
    home.initial_from_place(prof.home_base)
    if request.method == "POST" and form.is_valid() and home.is_valid():
        person.name = form.cleaned_data["name"]
        person.colour = form.cleaned_data["colour"]
        person.save()
        prof.overlap_radius_km = form.cleaned_data["overlap_radius_km"]
        prof.reach_out = form.cleaned_data["reach_out"]
        prof.share_email = form.cleaned_data["share_email"]
        prof.overlap_emails = form.cleaned_data["overlap_emails"]
        prof.reach_out_weeks = form.cleaned_data["reach_out_weeks"]
        prof.home_currency = form.cleaned_data["home_currency"]
        place_data = home.clean_place(home.cleaned_data)
        prof.home_base = get_or_create_place(place_data) if place_data else None
        prof.save()
        messages.success(request, "Profile saved.")
        return redirect("travel:profile")
    has_mfa = Authenticator.objects.filter(user=request.user).exists()
    return render(
        request,
        "travel/profile.html",
        {
            "form": form,
            "home_form": home,
            "has_mfa": has_mfa,
            "connected_apps": mcp_auth.connected_apps(request.user),
            "recent_changes": services.recent_changes(request.user, 10),
            "calendar_url": (
                request.build_absolute_uri(
                    reverse("travel:calendar_feed", args=[calendar.token_for(prof)])
                )
                if prof.calendar_key
                else ""
            ),
            "mcp_enabled": settings.MCP_ENABLED,
            "mcp_url": mcp_auth.resource_url(request),
        },
    )


@login_required
@require_POST
def app_disconnect(request, pk):
    app = get_object_or_404(mcp_auth.connected_apps(request.user), pk=pk)
    mcp_auth.disconnect(request.user, app)
    messages.success(request, f"Disconnected {app.name or 'the app'}.")
    return redirect("travel:profile")


# --- HTMX and JSON endpoints ------------------------------------------------


@login_required
@require_GET
def place_search(request):
    query = request.GET.get("q", "").strip()
    results = search(query) if query else []
    return render(
        request,
        "travel/_place_results.html",
        {
            "results": [{**r.as_dict(), "json": json.dumps(r.as_dict())} for r in results],
            "query": query,
        },
    )


@login_required
@require_GET
def data_json(request):
    """Everything the map and timeline draw, already filtered for the viewer."""
    _, stays, events = _filtered(request)
    return JsonResponse(
        {
            **services.feed(request.user, stays, events),
            "category_colours": {str(k): v for k, v in CATEGORY_COLOURS.items()},
        }
    )


# --- Calendar feed ----------------------------------------------------------


@require_GET
def calendar_feed(request, token):
    """The private iCal feed. The token in the URL is the only credential."""
    prof = calendar.profile_for_token(token)
    if prof is None:
        raise Http404
    body = calendar.feed(
        prof.user,
        prof.calendar_include_following,
        host=request.get_host().split(":")[0],
        site=settings.SITE_URL,
        include_bookings=prof.calendar_include_bookings and billing.has_feature(prof.user, "money"),
    )
    response = HttpResponse(body, content_type="text/calendar; charset=utf-8")
    response["Cache-Control"] = "private, max-age=900"
    response["X-Robots-Tag"] = "noindex"
    response["Referrer-Policy"] = "no-referrer"
    return response


@login_required
@require_POST
def calendar_settings(request):
    prof = request.user.profile
    action = request.POST.get("action")
    if action in ("on", "reset"):
        prof.calendar_key = calendar.new_key()
        messages.success(
            request,
            "New calendar link made; the old one no longer works."
            if action == "reset"
            else "Calendar feed on. Copy the link into your calendar app.",
        )
    elif action == "off":
        prof.calendar_key = ""
        messages.success(request, "Calendar feed off. The link no longer works.")
    elif action == "following":
        prof.calendar_include_following = request.POST.get("include") == "1"
    elif action == "bookings":
        prof.calendar_include_bookings = request.POST.get("include") == "1"
    prof.save(
        update_fields=["calendar_key", "calendar_include_following", "calendar_include_bookings"]
    )
    return redirect(reverse("travel:profile") + "#calendar")

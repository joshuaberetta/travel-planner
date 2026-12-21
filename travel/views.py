import json

from allauth.mfa.models import Authenticator
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

from . import access, known, overlaps, present
from .forms import EventForm, FilterForm, HomeBaseForm, ProfileForm, StayForm
from .geocoding import get_or_create_place, search
from .models import Category, Event, Stay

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
    stay = get_object_or_404(access.visible_stays(request.user), pk=pk)
    stay.level = access.level_for(request.user, stay)
    if stay.level < access.Level.LOCATION:
        raise Http404  # Busy-level followers only see that the person is away.
    events = access.visible_events(request.user).filter(stay=stay)
    map_place = present.place_dict(stay.place, coarse=stay.level < access.Level.DETAILS)
    known_matches = []
    if stay.level == access.Level.OWNER:
        known_matches = known.matches_for_stays(request.user, [stay]).get(stay.pk, [])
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
            actions=known.ACTIONS,
        ),
    )


def _form_view(request, form, template, title, success):
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        messages.success(request, f"Saved “{obj}”.")
        return htmx_redirect(request, success(obj))
    context = page_context(request, form=form, title=title, object=form.instance)
    if is_htmx(request) and request.method == "POST":
        return render(request, template.replace(".html", "_form.html"), context)
    return render(request, template, context)


def _get_editable(request, queryset, pk):
    obj = get_object_or_404(queryset, pk=pk)
    if not access.can_edit(request.user, obj):
        raise Http404
    return obj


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
    form = StayForm(request.POST or None, user=request.user, initial=initial)
    return _form_view(
        request,
        form,
        "travel/stay_edit.html",
        "Add a stay",
        lambda s: reverse("travel:stay_detail", args=[s.pk]),
    )


@login_required
@require_http_methods(["GET", "POST"])
def stay_edit(request, pk):
    stay = _get_editable(request, Stay.objects.all(), pk)
    form = StayForm(request.POST or None, instance=stay, user=request.user)
    return _form_view(
        request,
        form,
        "travel/stay_edit.html",
        f"Edit {stay.label}",
        lambda s: reverse("travel:stay_detail", args=[s.pk]),
    )


@login_required
@require_http_methods(["GET", "POST"])
def stay_delete(request, pk):
    stay = _get_editable(request, Stay.objects.all(), pk)
    if request.method == "POST":
        label = str(stay)
        stay.delete()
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
        stay = _get_editable(request, Stay.objects.all(), stay_id)
        initial.update(
            stay=stay,
            person=stay.person,
            start_date=stay.start_date,
            end_date=stay.start_date,
            category=stay.category,
        )
    form = EventForm(request.POST or None, user=request.user, initial=initial)
    return _form_view(request, form, "travel/event_edit.html", "Add an event", _event_success)


def _event_success(event):
    if event.stay_id:
        return reverse("travel:stay_detail", args=[event.stay_id])
    return reverse("travel:stay_list")


@login_required
@require_http_methods(["GET", "POST"])
def event_edit(request, pk):
    event = _get_editable(request, Event.objects.all(), pk)
    form = EventForm(request.POST or None, instance=event, user=request.user)
    return _form_view(
        request, form, "travel/event_edit.html", f"Edit {event.title}", _event_success
    )


@login_required
@require_http_methods(["GET", "POST"])
def event_delete(request, pk):
    event = _get_editable(request, Event.objects.all(), pk)
    if request.method == "POST":
        url = _event_success(event)
        label = str(event)
        event.delete()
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
        place_data = home.clean_place(home.cleaned_data)
        prof.home_base = get_or_create_place(place_data) if place_data else None
        prof.save()
        messages.success(request, "Profile saved.")
        return redirect("travel:profile")
    has_mfa = Authenticator.objects.filter(user=request.user).exists()
    return render(
        request,
        "travel/profile.html",
        {"form": form, "home_form": home, "has_mfa": has_mfa},
    )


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
    user = request.user
    stays = access.with_levels(user, stays.order_by("person_id", "start_date"))
    events = access.with_levels(user, events)
    hl = overlaps.highlighted_stay_ids(user)
    stay_rows = [d for d in (present.stay_dict(s, s.level, hl) for s in stays) if d]
    event_rows = [d for d in (present.event_dict(e, e.level) for e in events) if d]
    people = {s.person for s in stays} | {e.person for e in events if e.level}

    return JsonResponse(
        {
            "me": getattr(user, "person", None) and user.person.pk,
            "people": [
                {"id": p.pk, "name": p.name, "colour": p.colour}
                for p in sorted(people, key=lambda p: (p.user_id != user.id, p.name))
            ],
            "stays": stay_rows,
            "events": event_rows,
            "category_colours": {str(k): v for k, v in CATEGORY_COLOURS.items()},
        }
    )

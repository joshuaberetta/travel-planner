import json
from datetime import timedelta

from allauth.mfa.models import Authenticator
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods

from . import access
from .dates import format_dates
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
    stays = stays.prefetch_related("companions", "events")
    context = page_context(
        request,
        filter_form=form,
        stays=stays,
        loose_events=events.filter(stay__isnull=True),
    )
    template = "travel/_stay_table.html" if is_htmx(request) else "travel/stay_list.html"
    return render(request, template, context)


@login_required
def stay_detail(request, pk):
    stay = get_object_or_404(access.visible_stays(request.user), pk=pk)
    events = access.visible_events(request.user).filter(stay=stay)
    return render(
        request,
        "travel/stay_detail.html",
        page_context(
            request, stay=stay, events=events, editable=access.can_edit(request.user, stay)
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
    form = ProfileForm(request.POST or None, initial={"name": person.name, "colour": person.colour})
    home = HomeBaseForm(request.POST or None, prefix="home")
    home.initial_from_place(prof.home_base)
    if request.method == "POST" and form.is_valid() and home.is_valid():
        person.name = form.cleaned_data["name"]
        person.colour = form.cleaned_data["colour"]
        person.save()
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


def _place_json(place):
    if place is None:
        return None
    return {
        "name": place.name,
        "city": place.city,
        "country": place.country,
        "lat": place.lat,
        "lng": place.lng,
    }


@login_required
@require_GET
def data_json(request):
    """Everything the map and timeline draw, already filtered for the viewer."""
    _, stays, events = _filtered(request)
    stays = list(stays.order_by("person_id", "start_date"))
    events = list(events)
    people = {s.person for s in stays} | {e.person for e in events}
    user = request.user

    def stay_dict(s):
        return {
            "id": s.pk,
            "person": s.person_id,
            "title": s.label,
            "place": _place_json(s.place),
            "start": s.start_date.isoformat(),
            "end": s.end_date.isoformat(),
            # vis-timeline treats `end` as exclusive; a stay ending on the 22nd
            # should fill the 22nd.
            "end_exclusive": (s.end_date + timedelta(days=1)).isoformat(),
            "date_precision": s.date_precision,
            "dates_label": format_dates(s.start_date, s.end_date, s.date_precision),
            "category": s.category,
            "status": s.status,
            "url": reverse("travel:stay_detail", args=[s.pk]),
            "editable": access.can_edit(user, s),
        }

    def event_dict(e):
        return {
            "id": e.pk,
            "person": e.person_id,
            "stay": e.stay_id,
            "title": e.title,
            "place": _place_json(e.effective_place),
            "start": e.start_date.isoformat(),
            "end": e.end_date.isoformat(),
            "end_exclusive": (e.end_date + timedelta(days=1)).isoformat(),
            "date_precision": e.date_precision,
            "dates_label": format_dates(e.start_date, e.end_date, e.date_precision),
            "category": e.category,
            "status": e.stay.status if e.stay_id else "confirmed",
            "url": reverse("travel:stay_detail", args=[e.stay_id]) if e.stay_id else None,
        }

    return JsonResponse(
        {
            "me": getattr(user, "person", None) and user.person.pk,
            "people": [
                {"id": p.pk, "name": p.name, "colour": p.colour}
                for p in sorted(people, key=lambda p: (p.user_id != user.id, p.name))
            ],
            "stays": [stay_dict(s) for s in stays],
            "events": [event_dict(e) for e in events],
            "category_colours": {str(k): v for k, v in CATEGORY_COLOURS.items()},
        }
    )

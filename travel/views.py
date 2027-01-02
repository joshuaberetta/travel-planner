import json
import logging
from dataclasses import asdict
from datetime import date, timedelta

import sentry_sdk
from allauth.mfa.models import Authenticator
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.timesince import timesince
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import (
    access,
    affiliate,
    agent,
    agent_rules,
    billing,
    calendar,
    findings,
    forms_json,
    geocoding,
    handovers,
    held_visas,
    journeys,
    known,
    limits,
    mcp_auth,
    notify,
    overlaps,
    packing,
    pagedata,
    paging,
    partners,
    plans_view,
    present,
    push,
    services,
    sharing,
    signals,
    switches,
    views_partners,
    visa,
)
from . import pagedata_people as people_data
from .dates import short_date
from .forms import FilterForm, HomeBaseForm, ProfileForm
from .geocoding import get_or_create_place, search_checked
from .models import (
    Booking,
    Event,
    Follow,
    KnownPlace,
    Overlap,
    ShareLevel,
    Status,
    Stay,
    StayPermit,
    Visibility,
)
from .pages import render_page, url

client_log = logging.getLogger("travel.browser")
CLIENT_ERRORS_AN_HOUR = 30


def _filtered(request):
    form = FilterForm(request.GET or None, user=request.user)
    stays, events = form.apply(
        access.visible_stays(request.user), access.visible_events(request.user)
    )
    return form, stays, events


# --- Pages -----------------------------------------------------------------


@require_GET
def healthz(request):
    return HttpResponse("ok", content_type="text/plain")


@require_POST
def client_error(request):
    """A script error in someone's browser (frontend/src/app/lib/errors.ts), logged as an
    error so it reaches Sentry. Signed-in pages only; CSRF-checked."""
    if not request.user.is_authenticated:
        return HttpResponse(status=204)
    try:
        data = json.loads(request.body[:5000])
    except (ValueError, UnicodeDecodeError):
        return HttpResponse(status=400)
    if not isinstance(data, dict):
        return HttpResponse(status=400)

    # A ceiling per person an hour: a page stuck in a loop, or someone filling the log.
    key = f"client-error-{request.user.pk}"
    cache.add(key, 0, 3600)
    try:
        if cache.incr(key) > CLIENT_ERRORS_AN_HOUR:
            return HttpResponse(status=204)
    except ValueError:  # expired in between
        pass

    def text(key, limit, lines=False):
        said = str(data.get(key) or "")[:limit]
        # What a browser sends can't start a line of its own in the log.
        return said if lines else " ".join(said.split())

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
            text("stack", 2000, lines=True).replace("\r", "").replace("\n", "\n    "),
        )
    return HttpResponse(status=204)


def plans_feed(request) -> dict:
    """Everything the timeline, lines, map and list draw: all the viewer may
    see. The filters work in the browser, on this."""
    g = access.grants(request.user)  # worked out once for both
    data = services.feed(
        request.user,
        access.visible_stays(request.user, g),
        access.visible_events(request.user, g),
        joint=True,
    )
    data["today"] = pagedata.today()
    me = getattr(request.user, "person", None)
    if me and all(p["id"] != me.pk for p in data["people"]):  # nothing of their own yet
        data["people"].insert(0, pagedata.person(me))
    data["events"] += _travel_marks(request.user, data)
    # Undecided stretches are the viewer's own and nobody else's (travel/decide.py).
    from .pagedata_decide import feed_decisions

    data["decisions"] = feed_decisions(request.user)
    data["saved"] = plans_view.saved(request.user)
    return data


@login_required
@require_POST
def plans_default(request):
    """Keep what the plans views show now as the user's own default, or go
    back to the standard view (travel/plans_view.py)."""
    if request.POST.get("do") == "forget":
        plans_view.forget(request.user)
        said = _("Back to the standard view.")
    else:
        try:
            plans_view.change(request.user, json.loads(request.POST.get("view") or "{}"))
        except (ValueError, AttributeError, TypeError):
            messages.error(request, _("That didn't work. Reload the page and try again."))
            return redirect(_next(request, "travel:timeline"))
        said = _("Saved. Your plans open like this from now on.")
    request.user.profile.save(update_fields=["plans_view"])
    messages.success(request, said)
    return redirect(_next(request, "travel:timeline"))


def _travel_marks(user, data: dict) -> list:
    """The user's own transport bookings, and what they have booked to do at
    a set time (a table, a class, a show), as marks on their line (and on the
    line of anyone else they are for), on the day they happen."""
    if not billing.has_feature(user, "money") or not getattr(user, "person", None):
        return []
    shown = {p["id"] for p in data["people"]}
    rows = []
    kinds = Booking.TRANSPORT + Booking.PLANS + tuple(handovers.ENDS)
    mine = Booking.objects.filter(owner=user, kind__in=kinds)
    for b in mine.prefetch_related("people"):
        who = {p.pk for p in b.people.all()} & shown or {user.person.pk}
        # A hire and a place to stay are marked where they start and where
        # they end: picking up and returning, checking in and out.
        ends = handovers.moments(b) if b.kind in handovers.ENDS else [("", b.local_start)]
        for m, (action, at) in enumerate(ends):
            day = at.date()
            what = f"{handovers.LABELS[action]}: {b.name}" if action else b.route or b.name
            for n, person in enumerate(sorted(who)):
                rows.append(
                    {
                        "id": -(b.pk * 64 + m * 32 + n),
                        "person": person,
                        "stay": None,
                        "title": f"{journeys.ICONS.get(b.kind, '•')} {what} {at:%H:%M}",
                        "place": None,
                        "start": day.isoformat(),
                        "end": day.isoformat(),
                        "end_exclusive": (day + timedelta(days=1)).isoformat(),
                        "date_precision": "exact",
                        "dates_label": pagedata.booking_row(b, readonly=True)["when"],
                        "category": "personal",
                        "status": "confirmed",
                        "url": reverse("travel:booking_detail", args=[b.code]),
                        "booking": True,
                        "handover": bool(action),
                        "plan": b.kind in Booking.PLANS,
                    }
                )
    return rows


@login_required
def timeline(request):
    return render_page(
        request, "plans/Timeline", {"feed": plans_feed(request)}, title=_("Timeline")
    )


@login_required
def map_view(request):
    return render_page(
        request,
        "plans/Map",
        {"feed": plans_feed(request), "bases": _bases(request.user)},
        title=_("Map"),
    )


def _bases(user) -> list:
    """Where the people the user knows are based now, from their private
    notes: only ever sent to the user themself."""
    today = timezone.localdate()
    places = (
        KnownPlace.objects.filter(known__in=known.known_people(user), scope=KnownPlace.Scope.CITY)
        .exclude(until_date__lt=today)
        .exclude(from_date__gt=today)
        .select_related("known__person", "place")
    )
    return [
        {
            "id": kp.pk,
            "name": kp.known.person.name,
            "where": people_data.known_place_label(kp),
            "lat": kp.place.lat,
            "lng": kp.place.lng,
            "colour": kp.known.person.colour,
            "url": url("person_detail", kp.known.person.code),
        }
        for kp in places
    ]


@login_required
def stay_list(request):
    user = request.user
    stays = access.with_levels(
        user,
        access.visible_stays(user).prefetch_related("companions", "events").select_related("trip"),
    )
    highlighted = overlaps.highlighted_stay_ids(user)
    rows = []
    for s in stays:
        row = pagedata.stay_row(s, user)
        row["overlap"] = s.level >= access.Level.LOCATION and s.pk in highlighted
        rows.append(row)
    loose = access.visible_events(user).filter(stay__isnull=True).select_related("place", "person")
    return render_page(
        request,
        "plans/List",
        {
            "stays": rows,
            "events": [
                {
                    **pagedata.event_row(e, access.can_edit(user, e)),
                    "start": e.start_date.isoformat(),
                    "end": e.end_date.isoformat(),
                }
                for e in loose
            ],
            "people": plans_people(user),
            "me": getattr(user, "person", None) and user.person.pk,
            "saved": plans_view.saved(user),
            "today": pagedata.today(),
        },
        title=_("All stays"),
    )


def plans_people(user) -> list:
    people = access.visible_people(user)
    return [
        pagedata.person(p) for p in sorted(people, key=lambda p: (p.user_id != user.id, p.name))
    ]


def _visiting(user, stay) -> list[dict]:
    """Friends whose own travel crosses this stay of the user's: the same
    rows as the Overlaps page, for this one stay."""
    overlaps.sync(user)
    levels = access.grants(user)
    rows = (
        Overlap.objects.filter(viewer=user, my_stay=stay, together=False)
        .select_related("their_stay__place", "their_stay__person")
        .order_by("start_date")
    )
    out = []
    for o in rows:
        theirs = o.their_stay
        level = access.level_for(user, theirs, levels)
        if level < access.Level.LOCATION:
            continue
        o.level, o.is_new = level, False
        o.their_label = (
            theirs.label if level >= access.Level.DETAILS else present.place_label(theirs.place)
        )
        row = people_data.overlap_row(o) | {"km": o.distance_km or None}
        out.append({"person": pagedata.person(theirs.person), **row})
    return out


@login_required
def stay_detail(request, pk):
    user = request.user
    try:
        # Busy-level followers only see that the person is away: no page.
        stay = services.get_stay(user, pk)
    except services.NotFound as exc:
        raise Http404 from exc
    level, owner = stay.level, stay.level == access.Level.OWNER
    shared = not owner and access.can_work(user, stay)
    props = {
        "stay": pagedata.stay_page(stay, user),
        "editable": owner,
        "urls": {
            "edit": url("stay_edit", stay.code),
            "delete": url("stay_delete", stay.code),
            "add_event": url("event_create") + f"?stay={stay.pk}",
            "add_booking": url("booking_create") + f"?stay={stay.pk}",
            "add_step": url("todo_new") + f"?stay={stay.pk}",
            # Offered only where the server can write one.
            "guide": url("stay_guide", stay.code) if agent.configured() else "",
        }
        if owner
        else None,
        "events": None,
        "findings": [],
        "briefs": [],
        "bookings": None,
        "known": None,
        "visiting": None,
    }
    if level >= access.Level.DETAILS:
        # Each event at its own level, which can be lower than the stay's.
        events = access.with_levels(
            user, access.visible_events(user).filter(stay=stay).select_related("place", "person")
        )
        props["events"] = [
            pagedata.event_row(e, owner or shared, full=e.level >= access.Level.FULL, stay=stay)
            for e in events
            if e.level >= access.Level.DETAILS
        ]
    # Stay limits are the user's own, for themself and their contacts: never
    # part of what a follower's level shows.
    limits = []
    for pos in visa.for_stay(user, stay):
        row = visa.as_dict(user, pos)
        # What the Visas page says of this visit, the visas held included.
        found = None if pos["permit"] else held_visas.limit_for(user, pos["visit"])
        if found:
            row["by_visa"] = {
                "last": short_date(found.last) if found.last and found.known else "",
                "says": found.says,
                "known": found.known,
                "over": found.over,
                "left": found.spare,
            }
        limits.append(row)
    if limits:
        props["limits"] = {
            "rows": limits,
            "save": url("stay_limit", stay.code),
            "details": url("todo_details"),
            "visas": url("visas") if held_visas.is_on() else "",
            "bases": [{"value": v, "label": str(label)} for v, label in StayPermit.Basis.choices],
        }
    if level >= access.Level.FULL:
        props["findings"] = pagedata.finding_rows(user, findings.for_stay(user, stay))
        props["offers"] = [asdict(o) for o in affiliate.offers(user, stay)]
    if owner:
        if stay.person.user_id == user.pk and not _followed(user):
            # Marked for followers or not, there is nobody to see it yet.
            token = user.profile.follow_token
            props["unseen"] = {
                "link": notify.site_url(reverse("travel:follow_join", args=[token]))
                if token
                else "",
                "make": url("follow_link_set"),
                "chosen": stay.visibility == Visibility.FRIENDS,
            }
        briefs = agent.briefs_for(stay.place, request.user)
        props["briefs"] = [pagedata.brief_row(b) for b in briefs]
        matches = known.matches_for_stays(user, [stay]).get(stay.pk, [])
        props["known"] = [pagedata.known_match_row(m, known.ACTIONS) for m in matches]
        props["visiting"] = _visiting(user, stay)
        if billing.has_feature(user, "money"):
            props["bookings"] = [
                pagedata.booking_row(b)
                for b in stay.bookings.filter(owner=user).prefetch_related("files")
            ]
    elif level == access.Level.FULL:
        shared = services.shared_bookings(stay)
        props["bookings"] = [pagedata.booking_row(b, readonly=True) for b in shared] or None
    if owner and switches.on(user, "packing"):
        props["packing"] = packing.card(user, stay=stay)
    props |= views_partners.on_stay(user, stay, owner)
    return render_page(request, "plans/Stay", props, title=props["stay"]["heading"])


@login_required
@require_POST
def stay_limit(request, pk):
    """Set, change or clear a traveller's last legal day for this visit."""
    user = request.user
    try:
        stay = services.get_stay(user, pk)
    except services.NotFound as exc:
        raise Http404 from exc
    raw = request.POST.get("last_day", "").strip()
    try:
        day = date.fromisoformat(raw) if raw and "clear" not in request.POST else None
        who = visa.traveller(user, request.POST.get("person") or None)
        visa.save_permit(
            user, stay, who, day, request.POST.get("basis", ""), request.POST.get("note", "")
        )
        agent_rules.sync(user)
        messages.success(
            request,
            _("Saved. Reminders run from this day.") if day else _("Cleared: not checked again."),
        )
    except ValueError as exc:  # a date that isn't one, or the service's own refusal
        text = str(exc) if isinstance(exc, visa.VisaError) else _("Enter the date as a date.")
        messages.error(request, text)
    return redirect("travel:stay_detail", pk=stay.code)


def _followed(user) -> bool:
    return Follow.objects.filter(followed=user, status=Follow.Status.APPROVED).exists()


def _form_view(request, form, kind, title, success, cancel, theirs=False):
    """`theirs`: someone else's plan, edited together. Who sees it isn't asked."""
    user, seen = request.user, partners.mark(form.instance)
    if request.method == "POST":
        if form.is_valid():
            try:
                with transaction.atomic():
                    partners.check(user, form.instance, request.POST.get("seen"))
                    if theirs:
                        obj = partners.save(user, form)
                    else:
                        obj = services.save_form(user, form, channel="web")
                        if sharing.save_levels(user, obj, request.POST):
                            signals.resync_for(obj.person)
            except partners.Behind as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("Saved “%(obj)s”.") % {"obj": obj})
                return redirect(success(obj))
        else:
            seen = request.POST.get("seen", "")  # what they started from is the same still
    groups = [
        {"name": row["name"], "label": row["group"].name, "value": row["value"] or ""}
        for row in ([] if theirs else sharing.group_rows(user, form.instance))
    ]
    return render_page(
        request,
        "plans/ItemForm",
        {
            "kind": kind,
            "heading": title,
            "form": forms_json.describe(form),
            "groups": groups,
            "group_levels": [list(c) for c in ShareLevel.choices],
            "cancel": cancel,
            "no_followers": not _followed(request.user),
            "seen": seen,
            "theirs": notify.display_name(partners.owner_of(form.instance)) if theirs else "",
        },
        title=title,
        status=422 if form.is_bound else 200,
    )


def _get_editable(request, model, pk):
    try:
        return services.get_editable(request.user, model, pk)
    except services.NotFound as exc:
        raise Http404 from exc


def _to_edit(request, model, pk) -> tuple:
    """(item, whether it is someone else's that is edited together)"""
    try:
        return services.get_editable(request.user, model, pk), False
    except services.NotFound:
        pass
    if request.method == "POST":
        # Read again once nobody else is saving it: what a partner isn't
        # shown, such as who sees it, is saved as it stands then.
        model.objects.select_for_update().filter(**services.by_ref(pk)).first()
    try:
        return partners.get_shared(request.user, model, pk), True
    except services.NotFound as exc:
        raise Http404 from exc


@login_required
@require_http_methods(["GET", "POST"])
def stay_create(request):
    # A new stay is a plan until its owner says it is settled.
    initial = {"status": Status.TENTATIVE}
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
        "stay",
        _("Add a stay"),
        lambda s: url("stay_detail", s.code),
        url("stay_list"),
    )


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def stay_edit(request, pk):
    stay, theirs = _to_edit(request, Stay, pk)
    if theirs:
        form = partners.stay_form(request.user, stay, request.POST or None)
    else:
        form = services.stay_form(request.user, request.POST or None, instance=stay)
    return _form_view(
        request,
        form,
        "stay",
        _("Edit %(label)s") % {"label": stay.label},
        lambda s: url("stay_detail", s.code),
        url("stay_detail", stay.code),
        theirs,
    )


@login_required
@require_http_methods(["GET", "POST"])
def stay_delete(request, pk):
    stay = _get_editable(request, Stay, pk)
    if request.method == "POST":
        label = services.delete(request.user, stay, channel="web")
        messages.success(request, _("Deleted “%(label)s”.") % {"label": label})
        return redirect(_next(request, url("stay_list")))
    return confirm_delete(
        request,
        stay,
        "stay",
        url("stay_detail", stay.code),
        note=packing.stays_behind(request.user, stay=stay),
    )


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def event_create(request):
    initial = {}
    stay_id = request.GET.get("stay")
    if stay_id:
        stay, theirs = _to_edit(request, Stay, stay_id)
        if theirs:
            form = partners.event_form(request.user, stay, request.POST or None)
            back = _event_cancel(stay)
            return _form_view(request, form, "event", _("Add an event"), _event_page, back, theirs)
        initial.update(
            stay=stay,
            person=stay.person,
            start_date=stay.start_date,
            end_date=stay.start_date,
            category=stay.category,
        )
    trip_id = request.GET.get("trip")
    if trip_id and trip_id.isdigit():
        trip = request.user.trips.filter(pk=trip_id, pot=False).first()
        if trip:
            initial["trip"] = trip
    form = services.event_form(request.user, request.POST or None, initial=initial)
    return _form_view(
        request,
        form,
        "event",
        _("Add an event"),
        _event_page,
        _event_cancel(initial.get("stay")),
    )


def _event_cancel(stay):
    return url("stay_detail", stay.code) if stay else url("stay_list")


def _next(request, default: str) -> str:
    """Where to go after a small action: back to the page it was done on, if
    that page says so and it is one of ours."""
    target = request.POST.get("next") or ""
    if url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return target
    return default


DELETE = {
    "stay": _l("Delete this stay?"),
    "event": _l("Delete this event?"),
    "booking": _l("Delete this booking?"),
    "decision": _l("Delete this decision?"),
    "expense": _l("Delete this expense?"),
    "contact": _l("Delete this contact?"),
    "trip": _l("Delete this trip?"),
    "adventure": _l("Delete this adventure?"),
}


KINDS = {
    "stay": _l("stay"),
    "event": _l("event"),
    "booking": _l("booking"),
    "expense": _l("expense"),
    "trip": _l("trip"),
    "contact": _l("contact"),
    "preference": _l("preferred option"),
    packing.LIST: _l("packing list"),
    packing.ITEM: _l("thing to pack"),
}
UNDOABLE = {*services.LOGGED, "trip", "preference", *packing.LOGGED}


@login_required
@require_POST
def change_undo(request, pk):
    """Put back one of the changes in the profile's list: your own, or what a
    travel partner changed in your plan."""
    change = get_object_or_404(partners.changes(request.user), pk=pk)
    try:
        services.undo(request.user, change, channel="web")
    except services.ServiceError as exc:
        messages.error(request, "; ".join(sum(exc.errors.values(), [])) or str(exc))
    else:
        messages.success(request, _("Undone: %(what)s") % {"what": change_text(change)})
    return redirect(url("profile") + "#changes")


CHANGES_SHOWN = 20  # on the profile at a time; the older ones are behind "More"


def _listed(user, ids) -> list:
    """The changes of one page, newest first. Only these are read whole."""
    rows = partners.changes(user).filter(pk__in=ids)
    return list(rows.select_related("user__person", "plan_of__person"))


def made_with(channel: str) -> str:
    """Where a change was made: "web", "mcp:<app>" or "assistant:<answer>"."""
    source, _sep, app = channel.partition(":")
    if source == "web":
        return _("on the web")
    return _("via %(app)s") % {"app": "Vee" if source == "assistant" else app or channel}


def change_text(change) -> str:
    """One line of the log of recent changes: Added stay “Lisbon”."""
    return _("%(action)s %(kind)s “%(label)s”") % {
        "action": change.get_action_display(),
        "kind": _("base") if change.kind == "base" else KINDS.get(change.kind, change.kind),
        "label": change.label,
    }


def confirm_delete(request, obj, kind: str, cancel: str, warning: str = "", note: str = ""):
    """`note`: what stays, when that isn't plain."""
    heading = DELETE[kind]
    return render_page(
        request,
        "Confirm",
        {
            "heading": heading,
            "kind": kind,
            "label": str(obj),
            "warning": warning,
            "note": note,
            "cancel": cancel,
        },
        title=heading,
    )


def _event_page(event):
    return url("event_detail", event.code)


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def event_edit(request, pk):
    event, theirs = _to_edit(request, Event, pk)
    if theirs:
        form = partners.event_form(request.user, event.stay, request.POST or None, event)
    else:
        form = services.event_form(request.user, request.POST or None, instance=event)
    return _form_view(
        request,
        form,
        "event",
        _("Edit %(title)s") % {"title": event.title},
        _event_page,
        _event_page(event),
        theirs,
    )


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def event_delete(request, pk):
    event, theirs = _to_edit(request, Event, pk)
    if request.method == "POST":
        after = _event_cancel(event.stay)
        delete = partners.delete if theirs else services.delete
        label = delete(request.user, event, channel="web")
        messages.success(request, _("Deleted “%(label)s”.") % {"label": label})
        return redirect(_next(request, after))
    return confirm_delete(request, event, "event", _event_page(event))


def _kept_too(user) -> str:
    """What the download also holds, named only where this person can open it:
    a part that is by invitation is never mentioned to anyone else."""
    from . import plug, switches

    names = [p.label for p in plug.open_to(user)]
    if "claims" in switches.invited(user):
        names.append(_(switches.BY_KEY["claims"].label))
    return ", ".join(str(n).lower() for n in names)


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
            "getting_started_emails": prof.getting_started_emails,
            "home_currency": prof.home_currency,
            "receipt_images": prof.receipt_images,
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
        prof.getting_started_emails = form.cleaned_data["getting_started_emails"]
        prof.home_currency = form.cleaned_data["home_currency"]
        prof.receipt_images = form.cleaned_data["receipt_images"] or prof.receipt_images
        place_data = home.clean_place(home.cleaned_data)
        prof.home_base = get_or_create_place(place_data) if place_data else None
        prof.save()
        messages.success(request, _("Profile saved."))
        return redirect("travel:profile")
    from . import assistant  # it imports the connector, which imports this

    has_mfa = Authenticator.objects.filter(user=request.user).exists()
    shown, pager = paging.cut(
        request,
        partners.changes(request.user).values_list("pk", flat=True),
        size=CHANGES_SHOWN,
        param="changes",
        anchor="changes",
    )
    return render_page(
        request,
        "account/Profile",
        {
            "kept_too": _kept_too(request.user),
            "form": forms_json.describe(form),
            "home": forms_json.describe(home),
            "has_mfa": has_mfa,
            "apps": [
                {
                    "name": app.name or _("Unnamed app"),
                    "disconnect_url": url("app_disconnect", app.pk),
                }
                for app in mcp_auth.connected_apps(request.user)
            ],
            "changes": [
                {
                    "id": c.pk,
                    "text": change_text(c),
                    "undone": bool(c.undone_at),
                    # A base change is listed but can't be put back from here.
                    "undo": ""
                    if c.undone_at or c.reverts_id or c.kind not in UNDOABLE
                    else url("change_undo", c.pk),
                    "how": made_with(c.channel),
                    "ago": timesince(c.created),
                    **partners.made_by(request.user, c),
                }
                for c in _listed(request.user, shown)
            ],
            "changes_pager": pager,
            "calendar": {
                "url": (
                    request.build_absolute_uri(
                        reverse("travel:calendar_feed", args=[calendar.token_for(prof)])
                    )
                    if prof.calendar_key
                    else ""
                ),
                "following": prof.calendar_include_following,
                "bookings": prof.calendar_include_bookings,
                "settings_url": url("calendar_settings"),
            },
            "mcp_url": mcp_auth.resource_url(request) if settings.MCP_ENABLED else "",
            "plan": billing.LABELS[billing.plan(request.user)],
            "push": push.state(request.user),
            "vee": {"on": prof.vee_writes, "url": url("vee_setting")}
            if assistant.usable(request.user)
            else None,
            "menu": switches.rows(request.user),
            "boards_url": url("boards") if switches.on(request.user, "boards") else "",
        },
        title=_("Profile"),
        status=422 if form.is_bound else 200,
    )


@login_required
@require_POST
def menu_switch(request):
    """Put a feature in the menu, or leave it out (travel/switches.py)."""
    key = request.POST.get("key")
    if key not in switches.CHOICES:
        raise Http404
    switches.choose(request.user, {key: request.POST.get("on") == "1"})
    return redirect("travel:profile")


@login_required
@require_POST
def vee_setting(request):
    """Whether the app's notices also arrive as messages from Vee (travel/vee.py)."""
    request.user.profile.vee_writes = request.POST.get("on") == "1"
    request.user.profile.save(update_fields=["vee_writes"])
    return redirect(reverse("travel:profile") + "#vee")


@login_required
@require_POST
def app_disconnect(request, pk):
    app = get_object_or_404(mcp_auth.connected_apps(request.user), pk=pk)
    mcp_auth.disconnect(request.user, app)
    messages.success(request, _("Disconnected %(name)s.") % {"name": app.name or "the app"})
    return redirect("travel:profile")


# --- JSON endpoints ------------------------------------------------


@login_required
@require_GET
def place_search(request):
    """Places matching what was typed, for the place picker."""
    query = request.GET.get("q", "").strip()
    if query and not limits.search_allowed(request.user):
        # One account can't use up the lookups everyone shares.
        return JsonResponse(
            {"results": [], "failed": True, "long": False, "credit": ""}, status=429
        )
    results, failed = search_checked(query, request.user) if query else ([], False)
    # "Saved" is said only of places in this person's own plans: the shared
    # list of places must not tell anyone what somebody else has used.
    ids = [r.place_id for r in results if r.place_id]
    mine = geocoding.used_place_ids(request.user, ids)
    return JsonResponse(
        {
            "results": [{**r.as_dict(), "mine": r.place_id in mine} for r in results],
            "failed": failed,
            "long": failed and geocoding.outage_is_long(),
            "credit": geocoding.credit(),
        }
    )


@login_required
@require_GET
def data_json(request):
    """Everything the map and timeline draw, already filtered for the viewer."""
    _form, stays, events = _filtered(request)
    return JsonResponse(services.feed(request.user, stays, events))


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
            _("New calendar link made; the old one no longer works.")
            if action == "reset"
            else _("Calendar feed on. Copy the link into your calendar app."),
        )
    elif action == "off":
        prof.calendar_key = ""
        messages.success(request, _("Calendar feed off. The link no longer works."))
    elif action == "following":
        prof.calendar_include_following = request.POST.get("include") == "1"
    elif action == "bookings":
        prof.calendar_include_bookings = request.POST.get("include") == "1"
    prof.save(
        update_fields=["calendar_key", "calendar_include_following", "calendar_include_bookings"]
    )
    return redirect(reverse("travel:profile") + "#calendar")

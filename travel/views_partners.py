"""Travel partners on the website: the page with who they are and what is
edited together, the two steps of choosing that, and a partner's own page of a
trip. The rules are in travel/partners.py."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import access, forms_json, notify, pagedata, partners, services
from .models import Stay, Trip, Visibility
from .pages import render_page, url


def _name(user) -> str:
    return notify.display_name(user)


def _item(item) -> dict:
    """A stay or trip in a list of either."""
    if isinstance(item, Trip):
        return {"kind": "trip", "id": item.pk, "label": item.title, "dates": "", "notes": ""}
    return {
        "kind": "stay",
        "id": item.pk,
        "label": item.label,
        "dates": pagedata.dates(item),
        "private": item.visibility == Visibility.PRIVATE,
    }


def _own_url(item) -> str:
    return url("trip_detail" if isinstance(item, Trip) else "stay_detail", item.code)


def _their_url(item) -> str:
    return url("partner_trip" if isinstance(item, Trip) else "stay_detail", item.code)


def _partner(user, row) -> dict:
    return {
        "id": row.pk,
        "name": _name(row.other(user)),
        "mine": [
            {
                **_item(t.stay or t.trip),
                "url": _own_url(t.stay or t.trip),
                "suggested": bool(t.delete_suggested),
            }
            for t in partners.opened_by(user, row)
        ],
        "theirs": [
            {**_item(t.stay or t.trip), "url": _their_url(t.stay or t.trip)}
            for t in partners.opened_to(user, row)
        ],
        "new_on": partners.new_on(user, row),
        "choose": url("partner_choose", row.pk),
    }


def _one(stay) -> dict:
    return {"id": stay.pk, "label": stay.label, "dates": pagedata.dates(stay)}


@login_required
@require_safe
def partners_page(request):
    user = request.user
    of_me, by_me = partners.waiting(user)
    pending = partners.merges(user)
    taken = {frozenset((m.keep_id, m.drop_id)) for m in pending}
    return render_page(
        request,
        "people/Partners",
        {
            "partners": [_partner(user, row) for row in partners.partnerships(user)],
            "asked_me": [{"id": p.pk, "name": _name(p.asker)} for p in of_me],
            "asked": [{"id": p.pk, "name": _name(p.asked)} for p in by_me],
            "can_ask": [{"id": u.pk, "name": _name(u)} for u in partners.can_be_asked(user)],
            "doubles": [
                {
                    "partner": row.pk,
                    "name": _name(row.other(user)),
                    "mine": _one(mine),
                    "theirs": _one(theirs),
                }
                for row, mine, theirs in partners.doubles(user)
                if frozenset((mine.pk, theirs.pk)) not in taken
            ],
            "merges": [
                {
                    "id": m.pk,
                    "name": _name(m.partnership.other(user)),
                    "by_me": m.by_id == user.pk,
                    "keep_mine": m.keep.person.user_id == user.pk,
                    "keep": _one(m.keep),
                    "drop": _one(m.drop),
                }
                for m in pending
            ],
            "act": url("partners_do"),
        },
        title=_("Travel partners"),
    )


def _mine(user, data):
    """The one own stay or trip a button names."""
    kind = "trips" if data.get("kind") == "trip" else "stays"
    return partners.pick(user, **{kind: [data.get("item", "")]})[0]


def _id(data, name: str) -> int:
    value = data.get(name, "")
    if not value.isdecimal():
        raise services.NotFound(_("No such stay."))
    return int(value[:18])


def _do(user, do: str, data) -> str:  # noqa: PLR0911 - one line for each button
    if do == "ask":
        other = next((u for u in partners.can_be_asked(user) if str(u.pk) == data.get("who")), None)
        if other is None:
            raise services.NotFound(_("Choose who to ask."))
        partners.ask(user, other)
        return _("Asked %(name)s. Nothing changes until they accept.") % {"name": _name(other)}
    if do in ("accept", "decline"):
        row = partners.answer(user, data.get("id"), do == "accept")
        if do == "decline":
            return _("Declined. They aren't told.")
        said = _("You and %(name)s are travel partners. Now each of you chooses what to edit "
                 "together.")  # fmt: skip
        return said % {"name": _name(row.asker)}
    if do == "end":
        row = partners.end(user, data.get("id"))
        if row.accepted is None:
            return _("Taken back.")
        return _("Ended. %(name)s can't edit anything of yours any more, nor you anything of "
                 "theirs.") % {"name": _name(row.other(user))}  # fmt: skip
    if do == "new":
        on = data.get("on") == "1"
        partners.set_new(user, partners.get(user, data.get("id")), on)
        return _("Saved.")
    if do == "stop":
        row = partners.get(user, data["id"]) if data.get("id") else None
        item = _mine(user, data)
        partners.close(user, item, row)
        return _("“%(what)s” is yours alone to edit again.") % {"what": item}
    if do == "keep":
        partners.keep(user, _mine(user, data))
        return _("Kept.")
    if do == "one":
        row = partners.get(user, data.get("id"))
        partners.suggest_one(user, row, _id(data, "keep"), _id(data, "drop"))
        return _("Suggested. Nothing changes until %(name)s agrees.") % {
            "name": _name(row.other(user))
        }
    if do == "agree":
        kept = partners.agree_one(user, data.get("id"))
        return _("You now share one stay: “%(what)s”.") % {"what": kept.label}
    if do == "two":
        partners.decline_one(user, data.get("id"))
        return _("Both stays are kept as they are.")
    raise services.NotFound(_("No such request."))


@login_required
@require_POST
def partners_do(request):
    try:
        messages.success(request, _do(request.user, request.POST.get("do", ""), request.POST))
    except services.ServiceError as exc:
        messages.error(request, str(exc))
    back = request.POST.get("next") or ""
    if url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}):
        return redirect(back)
    return redirect("travel:partners")


@login_required
@require_http_methods(["GET", "POST"])
def partner_choose(request, pk):
    """Tick what to edit together, then read what the partner will see of it,
    notes included, and confirm. Nothing is ticked at first."""
    user = request.user
    try:
        row = partners.get(user, pk)
        data = request.POST if request.method == "POST" else request.GET
        picked = partners.pick(user, data.getlist("stay"), data.getlist("trip"))
    except services.NotFound as exc:
        raise Http404 from exc
    name = _name(row.other(user))
    if request.method == "POST" and picked:
        partners.open_up(user, row, picked)
        n = len(picked)
        said = ngettext(
            "%(name)s can edit %(n)s of your plans with you now.",
            "%(name)s can edit %(n)s of your plans with you now.",
            n,
        )
        messages.success(request, said % {"name": name, "n": n})
        return redirect("travel:partners")
    already = {
        (type(t.stay or t.trip), (t.stay or t.trip).pk) for t in partners.opened_by(user, row)
    }
    return render_page(
        request,
        "people/PartnerChoose",
        {
            "name": name,
            "here": url("partner_choose", row.pk),
            "cancel": url("partners"),
            "stays": [
                _item(s) for s in partners.stays_to_choose(user) if (Stay, s.pk) not in already
            ],
            "trips": [
                _item(t) for t in partners.trips_to_choose(user) if (Trip, t.pk) not in already
            ],
            "preview": [_preview(user, item) for item in picked],
        },
        title=_("Edit together with %(name)s") % {"name": name},
    )


def _preview(user, item) -> dict:
    """What the partner gets to read of it from now on."""
    out = {**_item(item), "notes": item.notes, "events": [], "bookings": 0, "companions": []}
    if isinstance(item, Stay):
        out["events"] = [
            {"title": e.title, "notes": e.notes} for e in item.events.filter(only_me=False)
        ]
        out["kept"] = item.events.filter(only_me=True).count()
        out["bookings"] = [b.label for b in services.shared_bookings(item)]
        out["companions"] = [p.name for p in item.companions.all()]
    return out


# --- On a stay's page -------------------------------------------------------------


def on_stay(user, stay, owner: bool) -> dict:
    """What a stay's page says and offers about editing it together."""
    out = {}
    if owner and stay.person.user_id == user.pk:
        rows = partners.with_whom(user, stay)
        having = {r.partnership_id for r in rows}
        free = [p for p in partners.partnerships(user) if p.pk not in having]
        if rows or free:
            out["together"] = {
                "act": url("partners_do"),
                "with": [
                    {
                        "id": r.partnership_id,
                        "name": _name(r.partnership.other(user)),
                        "suggested": bool(r.delete_suggested),
                    }
                    for r in rows
                ],
                "offer": [
                    {
                        "name": _name(p.other(user)),
                        "url": url("partner_choose", p.pk) + f"?stay={stay.pk}",
                    }
                    for p in free
                ],
            }
    elif not owner and access.can_work(user, stay):
        row = access.together_rows(user).filter(stay=stay).first()
        trip = stay.trip if stay.trip_id and access.can_work(user, stay.trip) else None
        out["partner"] = {
            "name": _name(partners.owner_of(stay)),
            "edit": url("stay_edit", stay.code),
            "add_event": url("event_create") + f"?stay={stay.pk}",
            "add_booking": url("booking_create") + f"?stay={stay.pk}"
            if partners.takes_bookings(stay)
            else "",
            "suggest": url("partner_suggest", stay.code),
            "suggested": bool(row and row.delete_suggested),
            "trip": {"label": trip.title, "url": url("partner_trip", trip.code)} if trip else None,
        }
    text = partners.note(user, stay)
    if out or text:
        out["own_note"] = {"text": text, "save": url("stay_note", stay.code)}
    return out


@login_required
@require_POST
def stay_note(request, pk):
    """Save the "Just for me" note."""
    try:
        stay = services.get_stay(request.user, pk)
    except services.NotFound as exc:
        raise Http404 from exc
    return _save_note(request, stay, "travel:stay_detail")


def _save_note(request, item, page: str):
    try:
        partners.set_note(request.user, item, request.POST.get("text", ""))
    except services.NotFound as exc:
        raise Http404 from exc
    except services.ServiceError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, _("Saved. Only you see this note."))
    return redirect(page, item.code)


@login_required
@require_POST
def partner_suggest(request, pk):
    """Suggest to its owner that a stay could be deleted, or take that back."""
    try:
        stay = partners.get_shared(request.user, Stay, pk)
    except services.NotFound as exc:
        raise Http404 from exc
    return _suggest(request, stay, "travel:stay_detail")


def _suggest(request, item, page: str):
    on = request.POST.get("on") == "1"
    partners.suggest_delete(request.user, item, on)
    name = _name(partners.owner_of(item))
    said = _("Suggested. Only %(name)s can delete it.") % {"name": name} if on else _("Taken back.")
    messages.success(request, said)
    return redirect(page, item.code)


# --- A trip edited together ------------------------------------------------------------


def on_trip(user, trip) -> dict:
    """For the owner's own page of a trip."""
    rows = partners.with_whom(user, trip)
    having = {r.partnership_id for r in rows}
    free = [p for p in partners.partnerships(user) if p.pk not in having]
    out = {}
    if rows or (free and not trip.shared):
        out["together"] = {
            "act": url("partners_do"),
            "with": [
                {
                    "id": r.partnership_id,
                    "name": _name(r.partnership.other(user)),
                    "suggested": bool(r.delete_suggested),
                }
                for r in rows
            ],
            "offer": [
                {
                    "name": _name(p.other(user)),
                    "url": url("partner_choose", p.pk) + f"?trip={trip.pk}",
                }
                for p in (() if trip.shared else free)
            ],
        }
    text = partners.note(user, trip)
    if out or text:
        out["own_note"] = {"text": text, "save": url("trip_note", trip.code)}
    return out


def _trip(request, pk):
    try:
        return partners.trip_of(request.user, pk)
    except services.NotFound as exc:
        raise Http404 from exc


@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def partner_trip(request, pk):
    """A trip as the partner who edits it has it: its name, its notes, and the
    stays that are edited together. Not that there may be more."""
    user = request.user
    if request.method == "POST":
        Trip.objects.select_for_update().filter(**services.by_ref(pk)).first()
    trip = _trip(request, pk)
    do, seen, form = request.POST.get("do", ""), partners.mark(trip), None
    if do in ("add", "out"):
        try:
            stay = partners.move(user, trip, request.POST.get("stay"), do == "add")
        except services.NotFound as exc:
            raise Http404 from exc
        said = _("Added “%(stay)s”.") if do == "add" else _("Took out “%(stay)s”.")
        messages.success(request, said % {"stay": stay.label})
        return redirect("travel:partner_trip", trip.code)
    if do == "delete":
        return _suggest(request, trip, "travel:partner_trip")
    if do == "note":
        return _save_note(request, trip, "travel:partner_trip")
    title = trip.title
    form = partners.trip_form(user, trip, request.POST or None)
    if request.method == "POST":
        if form.is_valid():
            try:
                with transaction.atomic():
                    partners.check(user, trip, request.POST.get("seen"))
                    partners.save(user, form)
            except partners.Behind as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, _("Saved “%(trip)s”.") % {"trip": trip})
                return redirect("travel:partner_trip", trip.code)
        else:
            seen = request.POST.get("seen", "")
    row = access.together_rows(user).filter(trip=trip).first()
    return render_page(
        request,
        "people/PartnerTrip",
        {
            "title": title,
            "name": _name(trip.owner),
            "form": forms_json.describe(form),
            "seen": seen,
            "here": url("partner_trip", trip.code),
            "suggested": bool(row and row.delete_suggested),
            "stays": [
                {**_one(s), "url": url("stay_detail", s.code)}
                for s in partners.trip_stays(user, trip)
            ],
            "picks": [_one(s) for s in partners.trip_picks(user, trip)],
            "own_note": partners.note(user, trip),
        },
        title=title,
        status=422 if form.is_bound else 200,
    )


@login_required
@require_POST
def trip_note(request, pk):
    """The owner's own "Just for me" note on a trip."""
    trip = Trip.objects.filter(owner=request.user, pot=False, **services.by_ref(pk)).first()
    if trip is None:
        raise Http404
    return _save_note(request, trip, "travel:trip_detail")

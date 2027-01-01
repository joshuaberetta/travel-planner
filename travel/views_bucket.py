"""The bucket list: adventures for someday, your own and friends'. The
rules are in travel/bucket.py."""

from datetime import date
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods

from . import (
    billing,
    bucket,
    bucket_research,
    countries,
    dates,
    forms_json,
    group,
    notify,
    services,
    starred,
    switches,
    tips,
)
from .forms_bucket import AdventureForm
from .models_bucket import Adventure
from .models_social import Tip
from .pages import render_page, url
from .views import confirm_delete

# --- What a page shows ---------------------------------------------------------


def _who(user) -> dict:
    return {"name": user.person.name, "username": user.username, "colour": user.person.colour}


def _fit(f: dict) -> dict:
    return {
        "start": f["start"].isoformat(),
        "end": f["end"].isoformat(),
        "label": dates.format_dates(f["start"], f["end"]),
        "days": f["days"],
        "after": f["after"],
        "before": f["before"],
    }


def card(a: Adventure, viewer, with_fits: bool = True) -> dict:
    """An adventure as its viewer may know it."""
    own = a.owner_id == viewer.pk
    place = a.place
    return {
        "code": a.code,
        "url": url("adventure_detail", a.code),
        "title": a.title,
        "notes": a.notes,
        "link": a.link,
        "place": (
            {
                "name": place.name,
                "country": place.country,
                "country_name": countries.name(place.country) if place.country else "",
                "lat": place.lat,
                "lng": place.lng,
            }
            if place
            else None
        ),
        "places": [
            {"name": p.name, "country": p.country, "lat": p.lat, "lng": p.lng} for p in a.places
        ],
        "region": a.region,
        "where": bucket.where(a),
        "months": a.month_list,
        "season": a.get_season_display() if a.season and not a.month_list else "",
        "days": a.days,
        "days_max": a.days_max,
        "tags": bucket.shown_tags(viewer, a) if own else [],
        "size": a.size if own else "",
        "needs_length": bucket.needs_length(a) if with_fits and own else "",
        "year": a.year,
        "status": a.status,
        "open": a.openness == Adventure.Openness.FRIENDS,
        "share_url": (
            notify.site_url(reverse("travel:adventure_join", args=[a.share_token]))
            if own and a.share_token
            else ""
        ),
        "own": own,
        "owner": _who(a.owner),
        "people": [
            {
                **_who(i.user),
                "id": i.user_id,
                "me": i.user_id == viewer.pk,
                "status": i.status,
                "note": i.note,
            }
            for i in bucket.people(a, viewer)
        ],
        "answer": "" if own else bucket.my_answer(a, viewer),
        "fits": [_fit(f) for f in bucket.fits(viewer, a)]
        if with_fits and a.status != "done"
        else [],
        "trip": (
            {
                "title": a.trip.title,
                "url": url("group_trip" if a.trip.shared else "trip_detail", a.trip.code),
            }
            if own and a.trip_id
            else None
        ),
    }


# --- The list ------------------------------------------------------------------


def _answer(request, adventure) -> None:
    joining = request.POST.get("do") == "join"
    row, tell = bucket.answer(request.user, adventure, joining, request.POST.get("note", ""))
    owner = adventure.owner.person.name
    if joining:
        if tell:
            notify.adventure_joined(row)
        messages.success(request, _("%(name)s knows you'd join.") % {"name": owner})
    else:
        messages.success(request, _("Taken off “%(title)s”.") % {"title": adventure.title})


def _get(request, code, mine=False) -> Adventure:
    try:
        return (bucket.get_mine if mine else bucket.get)(request.user, code)
    except services.NotFound as exc:
        raise Http404 from exc


@login_required
@require_http_methods(["GET", "POST"])
def bucket_list(request):
    user = request.user
    if request.method == "POST":
        adventure = _get(request, request.POST.get("code", ""))
        if request.POST.get("do") not in ("join", "leave"):
            raise Http404
        try:
            _answer(request, adventure)
        except bucket.BucketError as exc:
            messages.error(request, str(exc))
        return redirect("travel:bucket")
    chosen, size = _chosen(request)
    own = [card(a, user) for a in bucket.mine(user) if bucket.has_tags(a, chosen, size)]
    # Tags are the user's own: friends' adventures carry none, so they are
    # left out while any is picked, here as on the map.
    picking = bool(chosen or size)
    theirs = [
        card(a, user, with_fits=False) for a in ([] if picking else bucket.from_friends(user))
    ]
    theirs.sort(key=lambda c: (c["answer"] != "invited", c["owner"]["name"].lower()))
    return render_page(
        request,
        "bucket/List",
        {
            "mine": [c for c in own if c["status"] != "done"],
            "done": [c for c in own if c["status"] == "done"],
            "friends": [c for c in theirs if c["answer"] != "declined"],
            "picking": picking,
            "audience": bucket.audience(user),
            "filter": _filter(user, "bucket", chosen, size),
            "urls": {
                "new": url("adventure_create"),
                "list": url("bucket"),
                "map": _address("bucket_map", chosen, size),
                "starred": url("starred") if switches.on(user, "starred") else "",
                "tags": url("bucket_tags"),
                "timeline": url("timeline"),
                "ideas": url("ideas"),
                "people": url("people"),
            },
        },
        title=_("Adventures"),
    )


def _chosen(request) -> tuple[list[str], str]:
    """The tags picked in the address (all of them have to be on an adventure)
    and the ready-made one. `group` is what a tag was called in older links."""
    names = [*request.GET.getlist("tag"), request.GET.get("group", "")]
    size = request.GET.get("size", "")
    return bucket.tidy_tags_loose(names)[:20], size if size in bucket.SIZES else ""


def _address(name: str, tags: list[str], size: str) -> str:
    query = [("size", size)] if size else []
    query += [("tag", t) for t in tags]
    return url(name) + (f"?{urlencode(query)}" if query else "")


def _filter(user, name: str, chosen: list[str], size: str, still_to_do=False) -> dict:
    """The tags to pick from, each with the address that picks it or lets it
    go, and how many adventures would be left with it picked as well as the
    ones picked already: the two ready-made ones first, then the user's own
    that are in use. One that would leave nothing is marked empty."""
    picked = {t.casefold() for t in chosen}
    sizes = bucket.size_counts(user)
    own = [a for a in bucket.mine(user) if not (still_to_do and a.status == "done")]

    def left(tags, kind) -> int:
        return sum(1 for a in own if bucket.has_tags(a, tags, kind))

    chips = [
        {
            "name": str(label),
            "count": left(chosen, key),
            "on": size == key,
            "ready": True,
            "empty": size != key and not left(chosen, key),
            "url": _address(name, chosen, "" if size == key else key),
        }
        for key, label in Adventure.Size.choices
        if sizes[key] or size == key
    ]
    counts = bucket.tag_counts(user)
    known = {t["name"].casefold() for t in counts}
    # One from an old link that nothing carries any more can still be let go.
    counts += [{"name": t, "count": 0} for t in chosen if t.casefold() not in known]
    for tag in counts:
        on = tag["name"].casefold() in picked
        rest = [t for t in chosen if t.casefold() != tag["name"].casefold()]
        count = left(chosen if on else [*chosen, tag["name"]], size)
        chips.append(
            {
                "name": tag["name"],
                "count": count,
                "empty": not on and not count,
                "on": on,
                "ready": False,
                "url": _address(name, rest if on else [*chosen, tag["name"]], size),
            }
        )
    return {"chips": chips, "active": bool(chosen or size), "clear": url(name)}


@login_required
def bucket_map(request):
    """The same adventures on a map: those with a place. The rest are
    listed under it, so nothing goes missing. It follows the tags picked,
    which are the user's own: friends' adventures carry none, so they are
    left out while any is picked."""
    user = request.user
    chosen, size = _chosen(request)
    cards = [
        card(a, user)
        for a in bucket.mine(user)
        if a.status != "done" and bucket.has_tags(a, chosen, size)
    ]
    cards += [
        c
        for c in (card(a, user, with_fits=False) for a in bucket.from_friends(user))
        if c["answer"] != "declined" and not (chosen or size)
    ]
    return render_page(
        request,
        "bucket/Map",
        {
            "placed": [c for c in cards if c["place"]],
            "unplaced": [c for c in cards if not c["place"]],
            "filter": _filter(user, "bucket_map", chosen, size, still_to_do=True),
            "urls": {"new": url("adventure_create"), "list": _address("bucket", chosen, size)},
        },
        title=_("Adventures map"),
    )


@login_required
@require_http_methods(["GET", "POST"])
def bucket_tags(request):
    """The user's own tags: give one another name or take it off every
    adventure at once. The adventures themselves stay."""
    user = request.user
    if request.method == "POST":
        tag, do = request.POST.get("tag", ""), request.POST.get("do")
        new = request.POST.get("name", "") if do == "rename" else ""
        if do not in ("rename", "delete") or not tag.strip():
            raise Http404
        if do == "rename" and not new.strip():
            messages.error(request, _("Give the tag a name."))
        else:
            try:
                n = bucket.rename_tag(user, tag, new)
            except bucket.BucketError as exc:
                messages.error(request, str(exc))
            else:
                messages.success(
                    request,
                    ngettext(
                        "Changed on %(count)s adventure.", "Changed on %(count)s adventures.", n
                    )
                    % {"count": n},
                )
        return redirect("travel:bucket_tags")
    return render_page(
        request,
        "bucket/Tags",
        {
            "tags": [
                {**t, "url": _address("bucket", [t["name"]], "")} for t in bucket.tag_counts(user)
            ],
            "urls": {"list": url("bucket")},
        },
        title=_("Tags"),
    )


# --- The assistant: ideas from a sentence --------------------------------------


def _idea(idea) -> dict:
    return {
        "id": idea.pk,
        "text": idea.text,
        "status": idea.status,
        "reply": idea.reply,
        "options": [
            {**o, "index": i, "added": i in idea.added} for i, o in enumerate(idea.options)
        ],
        "state_url": url("bucket_ask_state", idea.pk),
    }


@login_required
@require_http_methods(["GET", "POST"])
def bucket_ask(request):
    """Write what you're dreaming about; get options to add. A paid feature:
    everyone sees the page, with what it does."""
    user = request.user
    if request.method == "POST":
        try:
            if request.POST.get("do") == "add":
                idea = get_object_or_404(bucket_research.thread(user), pk=request.POST.get("id"))
                adventure = bucket_research.add_option(
                    user, idea, int(request.POST.get("index") or -1)
                )
                messages.success(request, _("Added “%(title)s”.") % {"title": adventure.title})
            elif request.POST.get("do") == "delete":
                idea = get_object_or_404(bucket_research.thread(user), pk=request.POST.get("id"))
                bucket_research.forget(user, idea)
                messages.success(request, _("Question deleted."))
            else:
                bucket_research.ask(user, request.POST.get("text", ""))
        except (bucket_research.ResearchError, bucket.BucketError, ValueError) as exc:
            messages.error(request, str(exc) or _("That didn't work."))
        return redirect("travel:bucket_ask")
    return render_page(
        request,
        "bucket/Ask",
        {
            "thread": [_idea(i) for i in bucket_research.thread(user)],
            "assistant": bucket_research.state(user),
            "urls": {"list": url("bucket"), "pricing": url("pricing")},
        },
        title=_("Ask for ideas"),
    )


@login_required
def bucket_ask_state(request, pk):
    """Polled while an answer is on its way."""
    idea = get_object_or_404(bucket_research.thread(request.user), pk=pk)
    return JsonResponse({"status": idea.status})


# --- Adding and changing -------------------------------------------------------


def _form_page(request, form, heading, cancel):
    return render_page(
        request,
        "bucket/Form",
        {
            "heading": heading,
            "form": forms_json.describe(form),
            "audience": bucket.audience(request.user),
            "my_tags": bucket.tags_of(request.user),
            "cancel": cancel,
        },
        title=heading,
        status=422 if form.is_bound else 200,
    )


def _save(request, form):
    if not form.is_valid():
        return None
    try:
        return bucket.save(request.user, form)
    except bucket.BucketError as exc:
        form.add_error(None, str(exc))
        return None


@login_required
@require_http_methods(["GET", "POST"])
def adventure_create(request):
    form = AdventureForm(request.POST or None)
    if request.method == "POST":
        adventure = _save(request, form)
        if adventure:
            messages.success(request, _("Added “%(title)s”.") % {"title": adventure.title})
            bucket_research.request_if_wanted(request.user, adventure)
            return redirect("travel:adventure_detail", adventure.code)
    return _form_page(request, form, _("New adventure"), url("bucket"))


@login_required
@require_http_methods(["GET", "POST"])
def adventure_edit(request, code):
    adventure = _get(request, code, mine=True)
    form = AdventureForm(request.POST or None, instance=adventure)
    if request.method == "POST" and _save(request, form):
        messages.success(request, _("Saved “%(obj)s”.") % {"obj": adventure.title})
        return redirect("travel:adventure_detail", adventure.code)
    return _form_page(
        request,
        form,
        _("Edit %(title)s") % {"title": adventure.title},
        url("adventure_detail", adventure.code),
    )


@login_required
@require_http_methods(["GET", "POST"])
def adventure_delete(request, code):
    adventure = _get(request, code, mine=True)
    if request.method == "POST":
        adventure.delete()
        messages.success(request, _("Deleted “%(title)s”.") % {"title": adventure.title})
        return redirect("travel:bucket")
    warning = _("The trip made from it stays as it is.") if adventure.trip_id else ""
    return confirm_delete(
        request, adventure, "adventure", url("adventure_detail", adventure.code), warning
    )


# --- One adventure -------------------------------------------------------------


def _date(value: str) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError as exc:
        raise bucket.BucketError(_("That isn't a date.")) from exc


def _invite(request, adventure):
    target = get_user_model().objects.filter(username=request.POST.get("username", "")).first()
    if target is None:
        raise bucket.BucketError(_("You can't invite that person."))
    row = bucket.invite(request.user, adventure, target)
    notify.adventure_invited(row)
    messages.success(request, _("Asked %(name)s.") % {"name": target.person.name})


def _remove(request, adventure):
    pk = request.POST.get("person", "")
    if pk.isdigit():
        bucket.remove_person(request.user, adventure, int(pk))


def _plan(request, adventure):
    together = request.POST.get("together") == "1"
    trip, invited = bucket.plan(
        request.user,
        adventure,
        _date(request.POST.get("start", "")),
        _date(request.POST.get("end", "")),
        together,
    )
    said = _("Made the trip “%(trip)s”.") % {"trip": trip.title}
    if invited:
        said += " " + ngettext(
            "%(count)s person was invited to it.",
            "%(count)s people were invited to it.",
            len(invited),
        ) % {"count": len(invited)}
    messages.success(request, said)
    return redirect("travel:group_trip" if together else "travel:trip_detail", trip.code)


def _research(request, adventure):
    bucket_research.request(request.user, adventure)
    messages.success(request, _("Research has started. It shows up here in a few minutes."))


def _use_research(request, adventure):
    if bucket_research.use(request.user, adventure):
        messages.success(request, _("Months and length taken from the research."))


def _where(place) -> str:
    """A place with its country, unless the place is the country."""
    country = countries.name(place.country) if place.country else ""
    return f"{place.name}, {country}" if country and country != place.name else place.name


def _link(request, adventure):
    bucket.share_link(request.user, adventure)


def _unlink(request, adventure):
    bucket.stop_link(request.user, adventure)
    messages.info(request, _("The link is off. Nobody new can join with it."))


def _tag(request, adventure):
    bucket.retag(request.user, adventure, add=request.POST.get("tag", "").split(","))


def _star(request, adventure):
    bucket.link_starred(request.user, adventure, add=request.POST.getlist("place"))


def _unstar(request, adventure):
    bucket.link_starred(request.user, adventure, remove=request.POST.getlist("place"))


def _starred(user, adventure) -> dict:
    """The owner's starred places that go with the adventure, and the rest of
    theirs to pick from."""
    linked = bucket.starred_of(user, adventure)
    there = {t.pk for t in linked}

    def row(tip):
        return {
            "id": tip.pk,
            "title": tip.title,
            "city": tip.city,
            "country": countries.name(tip.country),
        }

    return {
        "linked": [
            {**row(t), "kind": str(tips.KINDS[t.kind]), "map_link": starred.map_link(t)}
            for t in linked
        ],
        "choices": [
            row(t)
            for t in Tip.objects.filter(author=user).order_by("country", "city", "title")
            if t.pk not in there
        ],
        "most": bucket.MAX_STARRED,
        # Someone who switched starred places off still sees what they linked.
        "on": switches.on(user, "starred") or bool(linked),
        "url": url("starred"),
    }


def _untag(request, adventure):
    bucket.retag(request.user, adventure, remove=[request.POST.get("tag", "")])


def _size(request, adventure):
    bucket.retag(request.user, adventure, size=request.POST.get("size", ""))


OWNER_ACTIONS = {
    "tag": _tag,
    "untag": _untag,
    "star": _star,
    "unstar": _unstar,
    "size": _size,
    "link": _link,
    "unlink": _unlink,
    "research": _research,
    "use_research": _use_research,
    "invite": _invite,
    "remove": _remove,
    "plan": _plan,
    "done": lambda request, a: bucket.set_done(request.user, a, True) and None,
    "reopen": lambda request, a: bucket.set_done(request.user, a, False) and None,
}


@login_required
@require_http_methods(["GET", "POST"])
def adventure_detail(request, code):
    user = request.user
    adventure = _get(request, code)
    own = adventure.owner_id == user.pk
    if request.method == "POST":
        do = request.POST.get("do", "")
        try:
            if do in ("join", "leave") and not own:
                _answer(request, adventure)
                if do == "leave" and not bucket.can_see(user, adventure):
                    return redirect("travel:bucket")
            elif do in OWNER_ACTIONS and own:
                response = OWNER_ACTIONS[do](request, adventure)
                if response is not None:
                    return response
            else:
                raise Http404
        except (
            bucket.BucketError,
            bucket_research.ResearchError,
            services.ServiceError,
            group.GroupError,
        ) as exc:
            messages.error(request, str(exc))
        return redirect("travel:adventure_detail", adventure.code)
    adventure = bucket.mine(user).get(pk=adventure.pk) if own else adventure
    first = (bucket.fits(user, adventure) or [None])[0]
    return render_page(
        request,
        "bucket/Adventure",
        {
            "adventure": card(adventure, user),
            "audience": bucket.audience(user) if own else 0,
            "invitable": ([_who(u) for u in bucket.invitable(user, adventure)] if own else []),
            "group_trips": billing.has_feature(user, "group_trips"),
            "my_tags": bucket.tags_of(user) if own else [],
            "starred": _starred(user, adventure) if own else None,
            "sizes": [{"key": k, "name": str(v)} for k, v in Adventure.Size.choices] if own else [],
            "research": bucket_research.for_page(adventure, user),
            "assistant": bucket_research.state(user) if own else None,
            "urls": {
                "back": url("bucket"),
                "edit": url("adventure_edit", adventure.code) if own else "",
                "delete": url("adventure_delete", adventure.code) if own else "",
                "timeline": url("timeline"),
                "ideas": (
                    f"{url('ideas')}?asked=1&start={first['start']}&end={first['end']}"
                    if first
                    else url("ideas")
                ),
                "people": url("people"),
                "pricing": url("pricing"),
            },
        },
        title=adventure.title,
    )


@require_http_methods(["GET", "POST"])
def adventure_join(request, token):
    """An adventure's invite link, as sent in a chat. Shows what the adventure
    is and who is asking; saying "I'd join" needs an account, and someone
    without one comes back here once they have made it."""
    here = reverse("travel:adventure_join", args=[token])
    user = request.user
    guest = not user.is_authenticated
    adventure = bucket.link_for(None if guest else user, token)
    if adventure is None or (not guest and adventure.owner_id in bucket.blocked_ids(user)):
        return render_page(
            request, "bucket/Join", {"invitation": None}, title=_("Invitation"), status=404
        )
    if guest:
        request.session[bucket.SESSION_KEY] = token
        if request.method == "POST":
            return redirect_to_login(here)
    elif adventure.owner_id == user.pk or bucket.my_answer(adventure, user) == "in":
        request.session.pop(bucket.SESSION_KEY, None)
        return redirect("travel:adventure_detail", adventure.code)
    elif request.method == "POST":
        request.session.pop(bucket.SESSION_KEY, None)
        if request.POST.get("answer") == "decline":
            return redirect("travel:bucket")
        try:
            row, tell = bucket.join_by_link(user, adventure, request.POST.get("note", ""))
        except bucket.BucketError as exc:
            messages.error(request, str(exc))
            return redirect("travel:bucket")
        if tell:
            notify.adventure_joined(row)
        messages.success(
            request, _("%(name)s knows you'd join.") % {"name": adventure.owner.person.name}
        )
        return redirect("travel:adventure_detail", adventure.code)
    place = adventure.place
    return render_page(
        request,
        "bucket/Join",
        {
            "invitation": {
                "title": adventure.title,
                "by": adventure.owner.person.name,
                "place": bucket.where(adventure)
                if adventure.region or len(adventure.places) > 1
                else (_where(place) if place else ""),
                "months": adventure.good_months,
                "days": adventure.days,
                "people": adventure.interests.filter(status="in").count(),
            },
            "guest": {
                "signup": f"{reverse('account_signup')}?{urlencode({'next': here})}",
                "login": f"{reverse('account_login')}?{urlencode({'next': here})}",
                "can_sign_up": settings.SIGNUP_MODE != "closed",
            }
            if guest
            else None,
        },
        title=_("Join: %(title)s") % {"title": adventure.title},
    )

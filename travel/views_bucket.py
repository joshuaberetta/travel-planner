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
    paging,
    services,
)
from .forms_bucket import AdventureForm
from .models_bucket import Adventure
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
        "tags": a.tag_list if own else [],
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
    tag = " ".join(request.GET.get("group", "").split())
    own = [card(a, user) for a in bucket.mine(user)]
    tags = bucket.tags_of(user)
    if tag:
        own = [c for c in own if tag.casefold() in [t.casefold() for t in c["tags"]]]
    theirs = [card(a, user, with_fits=False) for a in bucket.from_friends(user)]
    theirs.sort(key=lambda c: (c["answer"] != "invited", c["owner"]["name"].lower()))
    return render_page(
        request,
        "bucket/List",
        {
            "mine": [c for c in own if c["status"] != "done"],
            "done": [c for c in own if c["status"] == "done"],
            "friends": [c for c in theirs if c["answer"] != "declined"],
            "audience": bucket.audience(user),
            "tags": tags,
            "tag": tag,
            "urls": {
                "new": url("adventure_create"),
                "list": url("bucket"),
                "timeline": url("timeline"),
                "ideas": url("ideas"),
                "people": url("people"),
            },
        },
        title=_("Bucket list"),
    )


@login_required
def bucket_map(request):
    """The same adventures on a map: those with a place. The rest are
    listed under it, so nothing goes missing."""
    user = request.user
    cards = [card(a, user) for a in bucket.mine(user) if a.status != "done"]
    cards += [
        c
        for c in (card(a, user, with_fits=False) for a in bucket.from_friends(user))
        if c["answer"] != "declined"
    ]
    return render_page(
        request,
        "bucket/Map",
        {
            "placed": [c for c in cards if c["place"]],
            "unplaced": [c for c in cards if not c["place"]],
            "urls": {"new": url("adventure_create"), "list": url("bucket")},
        },
        title=_("Bucket list map"),
    )


# --- The community page --------------------------------------------------------


@login_required
@require_http_methods(["GET", "POST"])
def bucket_community(request):
    """Adventures people chose to share with everyone: to search, browse and
    copy onto your own list."""
    user = request.user
    if request.method == "POST":
        code, do = request.POST.get("code", ""), request.POST.get("do", "")
        try:
            if do == "add":
                mine = bucket.copy(user, code)
                messages.success(request, _("Added “%(title)s”.") % {"title": mine.title})
            elif do == "report":
                bucket.report_shared(user, code, request.POST.get("reason", ""))
                messages.info(request, _("Thanks. We'll take a look."))
            else:
                raise Http404
        except services.NotFound as exc:
            raise Http404 from exc
        except bucket.BucketError as exc:
            messages.error(request, str(exc))
        return redirect(request.get_full_path())
    q = " ".join(request.GET.get("q", "").split())[:80]
    month = request.GET.get("month", "")
    month = int(month) if month.isdigit() and 1 <= int(month) <= 12 else 0
    have = bucket.copied(user)
    found, pager = paging.cut(request, bucket.community(user, q, month), size=30)
    return render_page(
        request,
        "bucket/Community",
        {
            "q": q,
            "month": month,
            "months": [dates.month(n) for n in range(1, 13)],
            "found": [
                {
                    "code": a.code,
                    "title": a.title,
                    "notes": a.notes,
                    "place": bucket.where(a) or (_where(a.place) if a.place else ""),
                    "months": a.month_list,
                    "season": a.get_season_display() if a.season and not a.month_list else "",
                    "days": a.days,
                    "days_max": a.days_max,
                    "done": a.status == "done",
                    "by": a.owner.person.name,
                    "taken": a.taken,
                    "mine": a.pk in have,
                }
                for a in found
            ],
            "pager": pager,
            "sharing": bucket.mine(user).filter(community=True).count(),
            "urls": {"list": url("bucket"), "new": url("adventure_create")},
        },
        title=_("Community"),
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
    messages.success(
        request, _("Asked for research. It runs within the hour and shows up on this page.")
    )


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


OWNER_ACTIONS = {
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

"""Starred places: the owner's page, and the page a shared link opens."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from . import countries, starred, switches, tips
from .models_social import Spot
from .pages import render_page, url

PLACE_FIELDS = ("title", "city", "kind", "link", "lat", "lng", "recommended_by", "private_note")


def _place(request):
    post = request.POST
    data = {k: post.get(k, "") for k in PLACE_FIELDS}
    data |= {
        "body": post.get("note", ""),
        "country": post.get("country", ""),
        "been": post.get("been") == "yes",
        "lists": [x for x in post.getlist("lists") if x.isdigit()],
    }
    pk = post.get("id", "")
    starred.save(request.user, data, int(pk) if pk.isdigit() else None)
    messages.success(request, _("Saved."))


def _place_delete(request):
    pk = request.POST.get("id", "")
    if pk.isdigit():
        tips.delete_tip(request.user, int(pk))


def _list(request):
    pk = request.POST.get("id", "")
    starred.save_list(
        request.user,
        request.POST.get("name"),
        request.POST.get("intro", ""),
        int(pk) if pk.isdigit() else None,
    )


def _with_list(action, said=None):
    def run(request):
        pk = request.POST.get("id", "")
        if not pk.isdigit():
            raise Http404
        action(request.user, int(pk))
        if said:
            messages.success(request, said())

    return run


ACTIONS = {
    "place": _place,
    "place_delete": _place_delete,
    "list": _list,
    "list_delete": _with_list(starred.delete_list),
    "share": _with_list(
        starred.share, lambda: _("The link is ready. Anyone you send it to can read the list.")
    ),
    "unshare": _with_list(starred.unshare, lambda: _("The link no longer works.")),
}


@login_required
@require_http_methods(["GET", "POST"])
def starred_view(request):
    user = request.user
    own = list(starred.places(user))
    also = starred.also(user, own) if request.method == "GET" else {}
    if request.method == "POST":
        action = ACTIONS.get(request.POST.get("do", ""))
        if action is None:
            raise Http404
        try:
            action(request)
        except (tips.TipError, ValueError) as exc:
            messages.error(request, str(exc) or _("That didn't work."))
        return redirect("travel:starred")
    return render_page(
        request,
        "places/Starred",
        {
            "places": [starred.place_dict(t, also.get(t.pk, ())) for t in own],
            "lists": [
                {
                    **starred.list_dict(x),
                    "link": request.build_absolute_uri(x_link) if x_link else "",
                }
                for x in starred.lists(user)
                for x_link in [starred.link_of(x)]
            ],
            "kinds": [[k, str(label)] for k, label in tips.KINDS.items()],
            "countries": [
                {"code": c.code, "name": countries.name(c.code)}
                for c in sorted(countries.ALL.values(), key=lambda c: countries.sort_key(c.code))
                if countries.listed(c.code)
            ],
            "urls": {
                "tips": url("history_friends"),
                "adventures": url("bucket") if switches.on(user, "bucket") else "",
            },
        },
        title=_("Starred places"),
    )


@never_cache
@require_http_methods(["GET", "POST"])
def shared_view(request, token: str):
    """A list, for whoever has its link. No account, and not for search
    engines. Someone signed in can save a place from it to their own."""
    data = starred.public(token)
    if data is None:
        raise Http404
    user = request.user
    if request.method == "POST":
        if not user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        try:
            source = starred.from_link(token, request.POST.get("spot", ""))
            made = starred.save_from(user, source)[1]
            messages.success(
                request, _("Saved to your starred places.") if made else _("You have it already.")
            )
        except tips.TipError as exc:
            messages.error(request, str(exc))
        return redirect(request.path)
    viewer = {"signed_in": user.is_authenticated, "saved": [], "login": ""}
    if user.is_authenticated:
        have = starred.mine(user)
        codes = dict(Spot.objects.filter(pk__in=have).values_list("pk", "code"))
        on_page = {p["spot"] for p in data["places"]}
        viewer["saved"] = sorted(c for c in codes.values() if c in on_page)
    else:
        viewer["login"] = f"{reverse('account_login')}?next={request.path}"
    response = render_page(
        request,
        "places/Shared",
        {"list": data, "viewer": viewer, "urls": {"starred": url("starred")}},
        title=_("%(name)s: places from %(by)s") % {"name": data["name"], "by": data["by"]},
    )
    response["X-Robots-Tag"] = "noindex, nofollow"
    # Not "no-referrer": with it a browser posts the page's own forms as from
    # nowhere (Origin: null), and choosing a language is refused.
    response["Referrer-Policy"] = "same-origin"
    return response

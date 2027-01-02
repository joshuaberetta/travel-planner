"""Packing lists: all of them, and one. The rules are in travel/packing.py."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from . import packing, pagedata
from .pages import render_page, url
from .services import NotFound, ServiceError


def _number(value) -> int:
    if not str(value).isdigit():
        raise Http404
    return int(value)


def _target(value: str) -> dict:
    """ "trip:12" or "stay:7", as the page's choice sends it."""
    kind, _sep, pk = value.partition(":")
    return {kind: _number(pk)} if kind in ("trip", "stay") else {}


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def packing_lists(request):
    user = request.user
    if request.method == "POST":
        post = request.POST
        try:
            made = packing.create(
                user,
                post.get("name", ""),
                **_target(post.get("for", "")),
                start=post.get("start", ""),
            )
        except NotFound as exc:
            raise Http404 from exc
        except ServiceError as exc:
            messages.error(request, str(exc))
            return redirect("travel:packing")
        return redirect("travel:packing_list", made.code)
    rows = packing.heads(user)
    return render_page(
        request,
        "packing/Lists",
        {
            "lists": [r for r in rows if not r["template"]],
            "templates": [r for r in rows if r["template"]],
            "targets": {
                "trips": [
                    {"value": f"trip:{t.pk}", "label": t.title}
                    for t in packing.trips_for(user)[:60]
                ],
                "stays": [
                    {"value": f"stay:{s.pk}", "label": f"{s.label}, {pagedata.dates(s)}"}
                    for s in packing.stays_for(user).order_by("-start_date", "-pk")[:60]
                ],
            },
        },
        title=_("Packing lists"),
    )


def _add(user, code, post):
    packing.add(user, code, [{**packing.in_one_line(post.get("name")), "group": post.get("group")}])


def _edit(user, code, post):
    given = {k: post[k] for k in ("name", "quantity", "group") if k in post}
    packing.change_item(user, code, _number(post.get("item", "")), given)


# Answered with the list as it then is, without a new page: one tap, one tick.
IN_PLACE = {
    "add": _add,
    "tick": lambda user, code, post: packing.tick(
        user, code, [_number(post.get("item", ""))], post.get("packed") == "1"
    ),
    "edit": _edit,
    "remove": lambda user, code, post: packing.remove(user, code, [_number(post.get("item", ""))]),
    "untick_all": lambda user, code, post: packing.untick_all(user, code),
}


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def packing_list(request, code):
    user, post = request.user, request.POST
    do = post.get("do", "")
    try:
        if request.method == "GET":
            found = packing.full(user, code)
            groups = [[value, str(label)] for value, label in packing.Group.choices]
            return render_page(
                request, "packing/List", {"list": found, "groups": groups}, title=found["name"]
            )
        if do in IN_PLACE:
            packing.get(user, code)
            try:
                IN_PLACE[do](user, code, post)
            except ServiceError as exc:
                return JsonResponse(
                    {"error": str(exc), "rows": packing.full(user, code)["rows"]}, status=400
                )
            return JsonResponse({"rows": packing.full(user, code)["rows"]})
        if do == "rename":
            packing.change(user, code, name=post.get("name", ""))
        elif do == "template":
            made = packing.create(user, start=code, template=True)
            messages.success(request, _("Saved as a template. Your list is as it was."))
            return redirect("travel:packing_list", made.code)
        elif do == "delete":
            packing.delete(user, code)
            return redirect("travel:packing")
        else:
            raise Http404
    except NotFound as exc:
        raise Http404 from exc
    except ServiceError as exc:
        messages.error(request, str(exc))
    return redirect(url("packing_list", code))

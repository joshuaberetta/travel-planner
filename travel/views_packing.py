"""Packing lists: all of them, and one. The rules are in travel/packing.py."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from . import packing, pagedata, services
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
    user, wrong = request.user, ""
    if request.method == "POST":
        post = request.POST
        target = _target(post.get("for", ""))
        try:
            made = packing.create(user, post.get("name", ""), **target, start=post.get("start", ""))
        except NotFound as exc:
            raise Http404 from exc
        except ServiceError as exc:
            wrong = str(exc)  # said at the name, which keeps what was typed
        else:
            return redirect("travel:packing_list", made.code)
    rows = packing.heads(user)
    return render_page(
        request,
        "packing/Lists",
        {
            "wrong": wrong,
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
        status=422 if wrong else 200,
    )


def _add(user, code, post):
    packing.add(user, code, [{**packing.in_one_line(post.get("name")), "group": post.get("group")}])


def _tick(user, code, post):
    packing.tick(user, code, [_number(post.get("item", ""))], post.get("packed") == "1")


def _edit(user, code, post):
    given = {k: post[k] for k in ("name", "quantity", "group") if k in post}
    packing.change_item(user, code, _number(post.get("item", "")), given)


def _remove(user, code, post) -> dict:
    [change] = packing.remove(user, code, [_number(post.get("item", ""))])
    return {"undo": change.pk}


def _undo(user, code, post):
    """Put back an item just taken off this list."""
    pk = _number(post.get("change", ""))
    change = user.changes.filter(pk=pk, kind=packing.ITEM, before__list=code).first()
    if change is None:
        raise ServiceError(_("No such change."))
    services.undo(user, change)


def _untick_all(user, code, post):
    packing.untick_all(user, code)


# Answered with the list as it then is, without a new page: one tap, one tick.
IN_PLACE = {
    "add": _add,
    "tick": _tick,
    "edit": _edit,
    "remove": _remove,
    "undo": _undo,
    "untick_all": _untick_all,
}


def _in_place(user, code, post) -> JsonResponse:
    packing.get(user, code)
    try:
        more, status = IN_PLACE[post["do"]](user, code, post) or {}, 200
    except ServiceError as exc:
        more, status = {"error": str(exc)}, 400
    return JsonResponse({"rows": packing.full(user, code)["rows"], **more}, status=status)


def _page(request, code, wrong: str = ""):
    """`wrong`: why the new name wasn't taken."""
    found = packing.full(request.user, code)
    groups = [[value, str(label)] for value, label in packing.Group.choices]
    return render_page(
        request,
        "packing/List",
        {"list": found, "groups": groups, "wrong": wrong},
        title=found["name"],
        status=422 if wrong else 200,
    )


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def packing_list(request, code):
    user, post = request.user, request.POST
    do = post.get("do", "")
    try:
        if request.method == "GET":
            return _page(request, code)
        if do in IN_PLACE:
            return _in_place(user, code, post)
        packing.get(user, code)
        if do == "rename":
            try:
                packing.change(user, code, name=post.get("name", ""))
            except ServiceError as exc:
                return _page(request, code, str(exc))
        elif do == "template":
            made = packing.create(user, start=code, template=True)
            messages.success(request, _("Saved as a template. Your list is as it was."))
            return redirect("travel:packing_list", made.code)
        elif do == "delete":
            name = packing.delete(user, code)
            messages.success(
                request,
                _("Deleted “%(name)s”. You can put it back from Recent changes on your profile.")
                % {"name": name},
            )
            return redirect("travel:packing")
        else:
            raise Http404
    except NotFound as exc:
        raise Http404 from exc
    except ServiceError as exc:
        messages.error(request, str(exc))
    return redirect(url("packing_list", code))

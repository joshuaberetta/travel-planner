"""The pages. For anyone who isn't invited, signed out included, every address
here is one that doesn't exist: not found, and no sign-in page first.

What the pages say after saving never has a name or an amount in it: those
messages wait in the session, which is stored as it is."""

from functools import wraps

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST

from travel import assets, plug
from travel.currencies import CURRENCIES
from travel.dates import write
from travel.pages import render_page
from travel.services import ServiceError

from . import seal, worth
from .models import Holding

SCRIPT = "src/freedom/index.tsx"


def page(request, component: str, props: dict, title: str, status: int = 200):
    return render_page(
        request, component, props, title=title, status=status, module=assets.module(SCRIPT)
    )


def private(view):
    """Invited, with a key that fits, and kept by no browser or proxy."""

    @wraps(view)
    def inner(request, *args, **kwargs):
        if "freedom" not in {p.key for p in plug.open_to(request.user)}:
            raise Http404
        if seal.key_fits():
            response = view(request, *args, **kwargs)
        else:
            response = page(request, "Locked", {}, _("Net worth"), 503)
        response["Cache-Control"] = "private, no-store"
        return response

    return inner


def _row(h: Holding) -> dict:
    return {
        "code": h.code,
        "name": h.name,
        "currency": h.currency,
        "kind": h.kind,
        "kind_label": h.get_kind_display(),
        "counts": h.counts,
        "locked_until": h.locked_until.isoformat() if h.locked_until else "",
        "locked_label": write(h.locked_until, "j M Y") if h.locked_until else "",
        "closed": h.closed,
    }


@private
@require_GET
def worth_page(request):
    return page(
        request,
        "Worth",
        {
            "holdings": [_row(h) for h in worth.holdings(request.user)],
            "kinds": [[value, str(label)] for value, label in Holding.Kind.choices],
            "currencies": sorted(CURRENCIES),
            "home": request.user.profile.home_currency,
            "account_url": reverse("freedom:account"),
        },
        _("Net worth"),
    )


@private
@require_POST
def account(request):
    """Add an account, change it, move it, close it or remove it."""
    post, do = request.POST, request.POST.get("do", "save")
    code = post.get("code", "")
    try:
        if do == "remove":
            worth.remove(request.user, code)
            messages.success(request, _("Account removed."))
        elif do in ("up", "down"):
            worth.move(request.user, code, do == "up")
        elif do in ("close", "open"):
            worth.save(request.user, closed=do == "close", code=code)
            messages.success(
                request, _("Account closed.") if do == "close" else _("Account open again.")
            )
        else:
            worth.save(
                request.user,
                name=post.get("name", ""),
                currency=post.get("currency", ""),
                kind=post.get("kind", "") or None,
                counts="counts" in post,
                locked_until=post.get("locked_until", ""),
                code=code,
            )
            messages.success(request, _("Saved."))
    except ServiceError as exc:
        messages.error(request, str(exc))
    return redirect("freedom:worth")

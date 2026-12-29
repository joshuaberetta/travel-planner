"""Make the wallet card for a booking or an event (travel/wallet.py). Asked for
by a tap on the item's page, by someone who may open that page in full."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from . import access, billing, wallet
from .models import Booking, Event

KINDS = {"booking": (Booking, wallet.booking_card), "event": (Event, wallet.event_card)}


def _card(user, kind: str, code: str) -> dict:
    if kind not in KINDS:
        raise Http404
    model, make = KINDS[kind]
    item = model.objects.filter(code=code).first()
    sight = wallet.may(user, kind, item) if item else ""
    if not sight:
        raise Http404
    if kind == "booking" and sight == access.OWNER and not billing.has_feature(user, "money"):
        raise Http404
    return make(item)


@login_required
@require_safe
@never_cache
def apple(request, kind, pk):
    if not wallet.apple_ready():
        raise Http404
    card = _card(request.user, kind, pk)
    response = HttpResponse(wallet.apple_pass(card), content_type="application/vnd.apple.pkpass")
    response["Content-Disposition"] = f'attachment; filename="{card["id"]}.pkpass"'
    return response


@login_required
@require_safe
@never_cache
def google(request, kind, pk):
    if not wallet.google_ready():
        raise Http404
    card = _card(request.user, kind, pk)
    try:
        return HttpResponseRedirect(wallet.google_link(card, request.user.person.code))
    except wallet.WalletError as exc:
        wallet.log.warning("Google Wallet: %s", exc)
        messages.error(request, _("Google Wallet didn't answer. Try again in a moment."))
        return redirect(f"travel:{kind}_detail", pk)

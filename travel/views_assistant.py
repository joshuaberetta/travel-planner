"""The assistant: its page, and the small JSON endpoints the page and the
dock poll and post to."""

import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST

from . import assistant, billing, services, vee
from .pages import render_page


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@login_required
def page(request):
    """The assistant's own page: the person's one conversation with it."""
    user = request.user
    by_hand = [
        {"label": _("Stay"), "url": reverse("travel:stay_create")},
        {"label": _("Event"), "url": reverse("travel:event_create")},
    ]
    if billing.has_feature(user, "money"):
        by_hand += [
            {"label": _("Booking"), "url": reverse("travel:booking_create")},
            {"label": _("Expense"), "url": reverse("travel:expense_create")},
        ]
    props = {
        **assistant.state(user),
        "things": assistant.things(user),
        # From the + on a phone: ready to add something. Nothing is written
        # and no model is asked until the first message is sent.
        "adding": request.GET.get("add") == "1",
        "by_hand": by_hand,
        # Where a push or the line on Home opens the conversation.
        "at": _int(request.GET.get("at")),
    }
    return render_page(request, "Assistant", props, title=_("Assistant"))


def old_page(request, pk: int):
    """Conversations had an address each before they became one."""
    return redirect("travel:assistant")


@login_required
@require_GET
def state(request):
    return JsonResponse(assistant.state(request.user, _int(request.GET.get("before"))))


@login_required
@require_POST
def seen(request):
    """What Vee wrote first is on the screen now."""
    vee.read(request.user)
    return JsonResponse({"unread": None})


@login_required
@require_GET
def things(request):
    return JsonResponse({"things": assistant.things(request.user)})


def _refused(message, status: int = 400) -> JsonResponse:
    return JsonResponse({"error": str(message)}, status=status)


def _body(request) -> dict:
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


@login_required
@require_POST
def send(request):
    data = _body(request)
    text = data.get("text")
    try:
        if again := _int(data.get("again")):
            assistant.again(request.user, again, data.get("tz"))
        else:
            assistant.send(
                request.user,
                text if isinstance(text, str) else "",
                data.get("context"),
                data.get("tz"),
            )
    except assistant.AssistantError as e:
        return _refused(e)
    return JsonResponse(assistant.state(request.user))


@login_required
@require_POST
def delete(request, pk: int):
    try:
        assistant.delete_turn(request.user, pk)
    except assistant.AssistantError as e:
        return _refused(e)
    return JsonResponse(assistant.state(request.user))


@login_required
@require_POST
def clear(request):
    assistant.clear(request.user)
    return JsonResponse(assistant.state(request.user))


@login_required
@require_POST
def undo(request, pk: int):
    try:
        assistant.undo(request.user, pk)
    except services.NotFound as e:
        return _refused(e, 404)
    except services.ServiceError as e:
        errors = [m for ms in e.errors.values() for m in ms]
        return _refused(errors[0] if errors else e)
    return JsonResponse(assistant.state(request.user))

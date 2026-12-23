"""The assistant page: the page itself, and the small JSON endpoints it
polls and posts to."""

import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST

from . import assistant, services
from .pages import render_page, url


@login_required
def page(request):
    props = {
        **assistant.state(request.user),
        "urls": {
            "send": url("assistant_send"),
            "state": url("assistant_state"),
            "new": url("assistant_new"),
            "undo": url("assistant_undo", 0),
            "pricing": url("pricing"),
        },
    }
    return render_page(request, "Assistant", props, title=_("Assistant"))


@login_required
@require_GET
def state(request):
    return JsonResponse(assistant.state(request.user))


def _refused(message: str, status: int = 400) -> JsonResponse:
    return JsonResponse({"error": str(message)}, status=status)


@login_required
@require_POST
def send(request):
    try:
        text = json.loads(request.body or b"{}").get("text", "")
    except (ValueError, AttributeError):
        return _refused(_("That didn't arrive properly. Try again."))
    try:
        assistant.send(request.user, text if isinstance(text, str) else "")
    except assistant.AssistantError as e:
        return _refused(e)
    return JsonResponse(assistant.state(request.user))


@login_required
@require_POST
def new(request):
    assistant.start_over(request.user)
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

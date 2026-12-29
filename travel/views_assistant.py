"""The assistant: its page, and the small JSON endpoints the page and the
dock poll and post to."""

import json

from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST

from . import assistant, services
from .pages import render_page


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@login_required
def page(request, pk: int | None = None):
    """The assistant's own page: a new conversation, or one from the list."""
    if pk is not None and assistant.get_chat(request.user, pk) is None:
        raise Http404
    props = {**assistant.state(request.user, pk), "things": assistant.things(request.user)}
    return render_page(request, "Assistant", props, title=_("Assistant"))


@login_required
@require_GET
def state(request):
    return JsonResponse(assistant.state(request.user, _int(request.GET.get("chat"))))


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
            turn = assistant.again(request.user, again)
        else:
            turn = assistant.send(
                request.user,
                text if isinstance(text, str) else "",
                _int(data.get("chat")),
                data.get("context"),
            )
    except assistant.AssistantError as e:
        return _refused(e)
    return JsonResponse(assistant.state(request.user, turn.chat_id))


@login_required
@require_POST
def delete(request, pk: int):
    assistant.delete_chat(request.user, pk)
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
    return JsonResponse(assistant.state(request.user, _int(_body(request).get("chat"))))

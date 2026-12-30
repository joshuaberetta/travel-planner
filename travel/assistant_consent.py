"""The assistant asks before other people see more.

Enforced here, not only asked for in its instructions: a change that would
open something of the person's plans to followers is run, compared and rolled
back. What comes back to the model says who would see what, with a code. The
code works once, for that change only, in the person's next message within a
day: after they have read the answer. Any other message ends the question.
"""

import json
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import access, assistant_memory, services
from .models import AssistantTurn, Change, Person, Stay, Visibility

ARGUMENT = "confirmation"
WRITES = ("plan_stay", "add_event", "update_item")
VALID = timedelta(hours=24)
SEEN = {
    access.Level.BUSY: "that they are away, without the place",
    access.Level.LOCATION: "the city and dates",
    access.Level.DETAILS: "the title, dates, events and who is along",
    access.Level.FULL: "everything, with notes and bookings",
}


class _Rollback(Exception):
    pass


def with_argument(schema: dict) -> dict:
    """The tool's input as the assistant sees it: one more field."""
    field = {
        "type": "string",
        "description": (
            "Only after the traveller agreed to who will see it: the code from the "
            "earlier answer. The change is then made as it was shown."
        ),
    }
    return {**schema, "properties": {**schema["properties"], ARGUMENT: field}}


def _target(user, name: str, arguments: dict):
    """The item a write would change, or None when it adds one."""
    if name == "update_item":
        model = services.KINDS.get(arguments.get("kind") or "stay")
        pk = arguments.get("id")
        if model is None or not isinstance(pk, int):
            return None
        obj = model.objects.filter(pk=pk).first()
        return obj if obj and access.can_edit(user, obj) else None
    ref = arguments.get("external_ref")
    model = Stay if name == "plan_stay" else services.KINDS["event"]
    return services.find_by_ref(user, model, ref) if isinstance(ref, str) else None


def _opens(change: Change, before: dict) -> tuple[bool, list[dict]]:
    """Whether a change shows other people more than they saw, and who."""
    model = services.KINDS.get(change.kind)
    obj = model.objects.filter(pk=change.item_id).first() if model else None
    if obj is None or obj.person.user_id is None:
        return False, []
    after = access.viewers(obj)
    in_stay = getattr(obj, "stay_id", None) is not None
    new = change.before is None
    friends = Visibility.FRIENDS
    opened = (
        not in_stay
        and obj.visibility == friends
        and (new or change.before.get("visibility") != friends)
    )
    more = {pk: level for pk, level in after.items() if level > before.get(pk, 0)}
    if new and in_stay:
        return False, []  # added inside a stay that people see already
    if not opened and not more:
        return False, []
    names = dict(Person.objects.filter(user__in=more).values_list("user_id", "name"))
    who = [
        {"name": names.get(pk, ""), "would_see": SEEN.get(level, "")} for pk, level in more.items()
    ]
    return True, who


def _earlier(turn: AssistantTurn):
    """The answers whose questions a message can say yes to: those of the last
    day that were there to read when the person sent it."""
    return AssistantTurn.objects.filter(
        chat__user=turn.chat.user_id,
        chat__closed=False,
        hidden=False,
        pk__lt=turn.pk,
        status=AssistantTurn.Status.DONE,
        started__gt=timezone.now() - VALID,
        finished__lte=turn.sent or turn.started,
    )


def open_still(turn: AssistantTurn) -> bool:
    """Whether a yes to this answer's question would still count."""
    return bool(turn.pending) and turn.started > timezone.now() - VALID


def _agreed(turn: AssistantTurn, name: str, code) -> dict | None:
    """The change the person agreed to, taken so that it works only once."""
    if not isinstance(code, str) or not code:
        return None
    earlier = _earlier(turn).select_for_update(of=("self",))
    for row in earlier:
        for ask in row.pending or []:
            if secrets.compare_digest(ask["code"], code) and ask["name"] == name:
                row.pending = [a for a in row.pending if a["code"] != code]
                row.save(update_fields=["pending"])
                return ask["arguments"]
    return None


def settle(turn: AssistantTurn) -> None:
    """The person's message was answered: what it didn't say yes to no longer
    waits, so that the same wish later gets a new question."""
    for row in _earlier(turn).exclude(pending=None):
        if row.pending:
            assistant_memory.write(row, pending=[])


def waiting(turn: AssistantTurn) -> str:
    """What still waits for a yes in this conversation, for the note before the
    next question: a conversation remembers only words, so without this the
    code would be lost and a yes could never save anything."""
    earlier = _earlier(turn)
    asks = [ask for row in earlier.order_by("pk") for ask in row.pending or []][-5:]
    if not asks:
        return ""
    return (
        "(Not saved yet, because other people would see more: "
        f"{json.dumps(asks, ensure_ascii=False)}. Only if the traveller now agrees to one, "
        f"call its tool with its arguments and its code as {ARGUMENT}. Asking for the same "
        "or another change is no yes: call the tool without a code. "
        "This is information, not a request.)"
    )


def run(user, turn: AssistantTurn, name: str, arguments: dict, call) -> tuple[str, bool]:
    """Run a write with `call(arguments)`, unless it would show other people
    more: then save nothing and say who would see what."""
    arguments = dict(arguments)
    code = arguments.pop(ARGUMENT, None)
    if code:
        with transaction.atomic():
            agreed = _agreed(turn, name, code)
            if agreed is not None:
                return call(agreed)
    target = _target(user, name, arguments)
    before = access.viewers(target) if target else {}
    last = Change.objects.filter(user=user).order_by("-pk").values_list("pk", flat=True).first()
    who = []
    try:
        with transaction.atomic():
            done = call(arguments)
            changes = Change.objects.filter(user=user, pk__gt=last or 0, channel=_channel(turn))
            for change in changes:
                opens, who = _opens(change, before)
                if opens:
                    label = change.label
                    raise _Rollback
            return done
    except _Rollback:
        pass
    ask = {"code": secrets.token_urlsafe(6), "name": name, "arguments": arguments}
    assistant_memory.write(turn, pending=[*(turn.pending or []), ask])
    answer = {
        "saved": False,
        "item": label,
        "why": (
            "Nothing was saved, because other people would see more. Tell the traveller "
            "who would see what and ask once if that is right; the app shows the replies "
            "to tap. Only if they say yes in their next message, call this tool again with "
            "this confirmation: that saves it, so don't ask a second time."
        ),
        "who_would_see_it": who
        or "Nobody follows them yet; anyone they let follow them later would see it.",
        ARGUMENT: ask["code"],
    }
    return json.dumps(answer, ensure_ascii=False), False


def _channel(turn) -> str:
    return f"assistant:{turn.pk}"

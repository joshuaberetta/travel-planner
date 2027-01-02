"""The assistant asks before other people see more.

Enforced here, not only asked for in its instructions: a change that would
open something of the person's plans to followers is run, compared and rolled
back. What comes back to the model says who would see what, with a code. The
code works once, for that change only, in the person's next message within a
day: after they have read the answer. Any other message ends the question.
"""

import json
import re
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import access, assistant_memory, services
from .models import AssistantTurn, Change, Person, Stay, Visibility

ARGUMENT = "confirmation"
WRITES = ("plan_stay", "add_event", "update_item")
WIDTH = (Visibility.PRIVATE, Visibility.PEOPLE, Visibility.FRIENDS)  # from fewest to most
VALID = timedelta(hours=24)
SEEN = {
    access.Level.BUSY: "that they are away, without the place",
    access.Level.LOCATION: "the city and dates",
    access.Level.DETAILS: "the title, dates, events and who is along",
    access.Level.FULL: "everything, with notes and bookings",
}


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


# For what is there already. With update_item alone the model looked the stay up
# and then asked in its own words, before it knew who would see it.
SHOW = {
    "name": "show_to_followers",
    "description": (
        "Call this at once when the traveller asks to show, share or let others see a stay or "
        "event that is already in their plans; look its id up first if you don't have it. Never "
        "ask them anything before you have called it. It saves nothing the first time: it "
        "answers with who would see what, and you ask with that."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["stay", "event"]},
            "id": {"type": "integer"},
            "only_people_on_it": {
                "type": "boolean",
                "description": "Show it only to its companions who follow the traveller, "
                "when they name someone who is on it. Otherwise all their followers see it.",
            },
        },
        "required": ["kind", "id"],
    },
}
SHOW["input_schema"] = with_argument(SHOW["input_schema"])

# A wish to show something to the people who follow them, in the app's languages.
# Only a net: too wide costs one more look at an answer, too narrow a second question.
_TO_SHOW = re.compile(
    r"\b(show\w*|shar(e|ed|es|ing)|see|sees|visible|tell|know"
    r"|montr\w+|partag\w+|voi[ert]\w*|savoir|sache\w*"
    r"|muestr\w+|mostr\w+|ense[ñn]\w+|compart\w+|ve[ra]n?|vean|sepan?)\b"
    r"|أظهر|اظهر|إظهار|اعرض|شارك|مشاركة|يرى|يرو|ترى|مرئي",
    re.IGNORECASE,
)
_TO_WHOM = re.compile(
    r"\b(follow\w*|friends?|everyone|people|others"
    r"|abonn\w+|amie?s?|suiv\w+|gens|autres"
    r"|seguidor\w*|siguen|amig\w+|gente|dem[áa]s)\b"
    r"|متابع|أصدقا|اصدقا|الآخرين|الناس",
    re.IGNORECASE,
)
REMARK = (
    "(From the app, not from the traveller, who has not seen your answer: you asked before you "
    "looked up who would see it. If they want something in their plans shown to others, call "
    f"{SHOW['name']} for it now and ask once with what it answers. If that is not what they "
    "asked, or you must know first which one they mean, give your answer again as it was. Don't "
    "mention this remark.)"
)


# To a code that no longer counts: a yes that came after something else was said.
LATE = (
    "Nothing was saved yet. The question this yes was for had ended, which is usual once "
    "something else was talked about. Don't call this again in this answer. Ask the question "
    "anew, once, with who would see what; the app shows the replies to tap. Don't say that a "
    "yes was refused or not accepted, or that anything went wrong. A yes in their next message "
    "comes with this new confirmation."
)


class _Rollback(Exception):
    pass


def showing(arguments: dict) -> tuple[str, dict]:
    """The write behind `show_to_followers`, so that its code works for both."""
    given = {k: v for k, v in arguments.items() if k in ("kind", "id", ARGUMENT)}
    seen = Visibility.PEOPLE if arguments.get("only_people_on_it") else Visibility.FRIENDS
    return "update_item", {**given, "visibility": seen.value}


def unasked(turn: AssistantTurn, reply: str) -> str:
    """What to say to an answer that asks whether to show something without
    having looked up who would see it, or "" when it is fine."""
    asks = reply.rstrip(' \n*_)"”»').endswith(("?", "؟"))
    if not asks or turn.pending or not _TO_WHOM.search(turn.asked):
        return ""
    return REMARK if _TO_SHOW.search(turn.asked) else ""


def _target(user, name: str, arguments: dict):
    """The item a write would change, or None when it adds one."""
    if name == "update_item":
        model = services.KINDS.get(arguments.get("kind") or "stay")
        pk = arguments.get("id")
        if model is None or not isinstance(pk, int):
            return None
        obj = model.objects.filter(pk=pk).first()
        seen = obj and (access.can_edit(user, obj) or access.can_work(user, obj))
        return obj if seen else None
    ref = arguments.get("external_ref")
    model = Stay if name == "plan_stay" else services.KINDS["event"]
    return services.find_by_ref(user, model, ref) if isinstance(ref, str) else None


def _opens(change: Change, before: dict) -> tuple[bool, list[dict]]:
    """Whether a change shows other people more than they saw, and who."""
    model = services.KINDS.get(change.kind)
    obj = model.objects.filter(pk=change.item_id).first() if model else None
    if obj is None or obj.person.user_id is None or change.plan_of_id:
        return False, []  # a partner can't change who sees it, nor is told who does
    after = access.viewers(obj)
    in_stay = getattr(obj, "stay_id", None) is not None
    new = change.before is None
    was = Visibility.PRIVATE if new else change.before.get("visibility", Visibility.PRIVATE)
    opened = not in_stay and WIDTH.index(obj.visibility) > WIDTH.index(was)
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
        "If they ask or say anything else, answer only that: don't mention that this "
        "waits, don't ask it again and offer no reply about it. It ends with your answer. "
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
    # Called again in the same answer it is the same question, with the same code.
    asked = turn.pending or []
    same = (a for a in asked if a["name"] == name and a["arguments"] == arguments)
    ask = next(same, None)
    if ask is None:
        ask = {"code": secrets.token_urlsafe(6), "name": name, "arguments": arguments}
        assistant_memory.write(turn, pending=[*asked, ask])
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
    if code:
        answer["why"] = LATE
    return json.dumps(answer, ensure_ascii=False), False


def _channel(turn) -> str:
    return f"assistant:{turn.pk}"

"""What shows under an answer besides its words: a few of the person's own
items as cards, and up to three replies to tap. The model names them with one
tool, which looks nothing up and changes nothing."""

from django.urls import reverse
from django.utils.translation import gettext as _

from . import assistant_consent, assistant_memory, billing, pagedata, services
from .models import Booking, Event, Stay, Trip

MOST_ITEMS = 6
MOST_REPLIES = 3
LONGEST_REPLY = 60
KINDS = {"stay": Stay, "event": Event, "booking": Booking, "trip": Trip}

TOOL = {
    "name": "show_under_answer",
    "description": (
        "Show cards of the traveller's own stays, events, bookings or trips under your answer "
        "(not of what you just changed: that has its link already), "
        "or up to three short replies they can tap, sent as their own message. Write your "
        "answer in the same message as this call: nothing is said after it. Replies are for a "
        "question with a few likely answers, in the traveller's words and language, such as "
        "“Yes, add it” or “The week after”. Never offer a reply that agrees to deleting. Under "
        "a question about showing something to others the app puts the replies itself."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "maxItems": MOST_ITEMS,
                "items": {
                    "type": "object",
                    "properties": {
                        "kind": {"type": "string", "enum": list(KINDS)},
                        "id": {"type": "integer"},
                    },
                    "required": ["kind", "id"],
                },
            },
            "replies": {
                "type": "array",
                "maxItems": MOST_REPLIES,
                "items": {"type": "string", "maxLength": LONGEST_REPLY},
            },
        },
    },
}


def note(user, turn, arguments: dict) -> dict:
    """Keep what the model wants shown: only what is the person's own."""
    given = arguments.get("items")
    items = []
    for ref in (given if isinstance(given, list) else [])[:MOST_ITEMS]:
        kind, pk = (ref.get("kind"), ref.get("id")) if isinstance(ref, dict) else (None, None)
        one = {"kind": kind, "id": pk}
        if one not in items and isinstance(pk, int) and find(user, kind, [pk]):
            items.append(one)
    given = arguments.get("replies")
    replies = []
    for words in given if isinstance(given, list) else []:
        words = " ".join(words.split()) if isinstance(words, str) else ""
        if 0 < len(words) <= LONGEST_REPLY and words not in replies:
            replies.append(words)
    extras = {"items": items, "replies": replies[:MOST_REPLIES]}
    assistant_memory.write(turn, extras=extras)
    return {"shown": True, "items": len(items), "replies": len(extras["replies"])}


def find(user, kind, ids) -> dict:
    """The person's own items of a kind, by id."""
    if kind in ("stay", "event"):
        rows = KINDS[kind].objects.filter(person__user=user).select_related("place")
    elif kind == "booking" and billing.has_feature(user, "money"):
        rows = Booking.objects.filter(owner=user)
    elif kind == "trip":
        rows = Trip.objects.filter(owner=user, pot=False)
    else:
        return {}
    return rows.in_bulk([pk for pk in ids if isinstance(pk, int)])


def rows(user, turns) -> dict:
    """The cards of these turns as they are now, by turn. One deleted since is
    left out."""
    wanted: dict = {}
    for turn in turns:
        for ref in (turn.extras or {}).get("items", []):
            wanted.setdefault(ref["kind"], set()).add(ref["id"])
    found = {kind: find(user, kind, ids) for kind, ids in wanted.items()}
    return {
        turn.pk: [
            _card(ref["kind"], obj)
            for ref in (turn.extras or {}).get("items", [])
            if (obj := found[ref["kind"]].get(ref["id"]))
        ]
        for turn in turns
    }


def replies(turn) -> list[str]:
    """What to tap under an answer. Under a question about who may see
    something the two are always the app's own, never the model's."""
    if turn.status != turn.Status.DONE:
        return []
    if turn.pending:
        return [_("Yes, show it"), _("Not now")] if assistant_consent.open_still(turn) else []
    return (turn.extras or {}).get("replies", [])


def _card(kind: str, obj) -> dict:
    if kind == "booking":
        row = pagedata.booking_row(obj, readonly=True)
        title, when = row["label"], row["when"]
    elif kind == "trip":
        title, when = obj.title, ""
    else:
        title = obj.label if kind == "stay" else obj.title
        when = pagedata.dates(obj)
    return {"kind": kind, "id": obj.pk, "title": title, "when": when, "url": url(kind, obj)}


def url(kind: str, obj) -> str:
    page = "group_trip" if kind == "trip" and obj.shared else f"{kind}_detail"
    return reverse(f"travel:{page}", args=[obj.code])


def links(user, changes) -> dict:
    """Where each thing the assistant changed can be opened, by (kind, id)."""
    wanted: dict = {}
    for change in changes:
        if change.kind in services.LOGGED:
            wanted.setdefault(change.kind, set()).add(change.item_id)
    out = {}
    for kind, ids in wanted.items():
        rows = services.LOGGED[kind].objects.filter(pk__in=ids)
        mine = {"owner": user} if kind in ("booking", "expense") else {"person__user": user}
        for obj in rows.filter(**mine):
            out[kind, obj.pk] = url(kind, obj)
    return out

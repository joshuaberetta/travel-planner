"""Connector tools for travel partners: who they are, asking and answering,
and choosing what is edited together. The rules are in travel/partners.py; the
editing itself goes through update_item and the other tools."""

from django.db import transaction

from . import access, notify, pagedata, partners, services
from .mcp import DRY_RUN, INVALID_PARAMS, RpcError, Tool, _int, _schema, _text
from .models import Stay, Trip, Visibility
from .pages import url

PARTNER = {"type": "integer", "description": "partner_id from list_partners"}
ASK_FIRST = " Ask the user first, and say what it does; dry_run previews."
IDS = {"type": "array", "items": {"type": "integer"}}
NEVER = (
    "A partner never sees costs, budgets, receipts, documents the owner didn't share, or "
    "anything marked only_me, and can't delete a stay or change who sees it."
)


def _run(arguments: dict, would: str, fn) -> dict:
    """A dry run runs nothing: some of these write to the other person."""
    if arguments.get("dry_run"):
        return {"dry_run": True, "would": would}
    with transaction.atomic():
        return {"dry_run": False, **fn()}


def _partner(user, arguments: dict, accepted: bool | None = True):
    try:
        return partners.get(user, _int(arguments, "partner_id", required=True), accepted)
    except services.NotFound:
        raise RpcError(INVALID_PARAMS, "No travel partner with that partner_id") from None


def _name(row, user) -> str:
    return notify.display_name(row.other(user))


def _item(item, mine: bool, suggested=None) -> dict:
    if isinstance(item, Trip):
        page = "trip_detail" if mine else "partner_trip"
        out = {"kind": "trip", "id": item.pk, "title": item.title, "url": url(page, item.code)}
    else:
        out = {
            "kind": "stay",
            "id": item.pk,
            "title": item.label,
            "dates": pagedata.dates(item),
            "url": url("stay_detail", item.code),
        }
    return {**out, "partner_suggests_deleting": True} if suggested else out


def _double(user, row, mine, theirs) -> dict:
    return {
        "partner_id": row.pk,
        "partner": _name(row, user),
        "yours": _item(mine, True),
        "theirs": _item(theirs, False),
    }


def _list(user, arguments: dict, channel: str = "mcp") -> dict:
    of_me, by_me = partners.waiting(user)
    return {
        "partners": [
            {
                "partner_id": row.pk,
                "name": _name(row, user),
                "you_opened": [
                    _item(t.stay or t.trip, True, t.delete_suggested)
                    for t in partners.opened_by(user, row)
                ],
                "they_opened": [
                    _item(t.stay or t.trip, False) for t in partners.opened_to(user, row)
                ],
                "your_new_stays_together": partners.new_on(user, row),
            }
            for row in partners.partnerships(user)
        ],
        "waiting_for_your_answer": [
            {"partner_id": p.pk, "name": notify.display_name(p.asker)} for p in of_me
        ],
        "waiting_for_theirs": [
            {"partner_id": p.pk, "name": notify.display_name(p.asked)} for p in by_me
        ],
        "can_be_asked": [
            {"user_id": u.pk, "name": notify.display_name(u)} for u in partners.can_be_asked(user)
        ],
        "same_journey_twice": [_double(user, *d) for d in partners.doubles(user)],
        "suggested_one_stay": [
            {
                "suggestion_id": m.pk,
                "by_you": m.by_id == user.pk,
                "keep": _item(m.keep, m.keep.person.user_id == user.pk),
                "drop": _item(m.drop, m.drop.person.user_id == user.pk),
            }
            for m in partners.merges(user)
        ],
        "url": url("partners"),
    }


def _ask(user, arguments: dict, channel: str = "mcp") -> dict:
    wanted = _int(arguments, "user_id", required=True)
    other = next((u for u in partners.can_be_asked(user) if u.pk == wanted), None)
    if other is None:
        raise RpcError(INVALID_PARAMS, "user_id must be one of can_be_asked from list_partners")
    name = notify.display_name(other)

    def run():
        return {"asked": name, "partner_id": partners.ask(user, other).pk, "url": url("partners")}

    return _run(
        arguments,
        f"Ask {name} to be travel partners. They get an email and a notice. Nothing opens, "
        "and nothing changes until they accept.",
        run,
    )


def _answer(user, arguments: dict, channel: str = "mcp") -> dict:
    row = _partner(user, arguments, False)
    if row.asked_id != user.pk:
        raise RpcError(INVALID_PARAMS, "That request is waiting for their answer, not the user's")
    accept, name = _yes(arguments, "accept"), _name(row, user)

    def run():
        partners.answer(user, row.pk, accept)
        return {"accepted": accept, "partner": name, "url": url("partners")}

    return _run(
        arguments,
        f"Become travel partners with {name}, who is told. Nothing opens by that."
        if accept
        else f"Decline {name}'s request. They aren't told.",
        run,
    )


def _yes(arguments: dict, key: str) -> bool:
    if not isinstance(arguments.get(key), bool):
        raise RpcError(INVALID_PARAMS, f"{key} is required: true or false")
    return arguments[key]


def _end(user, arguments: dict, channel: str = "mcp") -> dict:
    row = _partner(user, arguments, None)
    name = _name(row, user)

    def run():
        partners.end(user, row.pk)
        return {"ended": name}

    return _run(
        arguments,
        f"Stop being travel partners with {name}, at once. Each keeps what they own, and what "
        f"{name} added to the user's stays remains there. {name} isn't told. Following each "
        "other doesn't change.",
        run,
    )


def _choose(user, arguments: dict, channel: str = "mcp") -> dict:
    row = _partner(user, arguments)
    name, new = _name(row, user), arguments.get("new_stays")
    if new is not None and not isinstance(new, bool):
        raise RpcError(INVALID_PARAMS, "new_stays is true or false")
    ids = {}
    for key in ("open_stay_ids", "open_trip_ids", "stop_stay_ids", "stop_trip_ids"):
        ids[key] = arguments.get(key) or []
        if not isinstance(ids[key], list) or not all(type(i) is int for i in ids[key]):
            raise RpcError(INVALID_PARAMS, f"{key} is a list of ids")
    try:
        opening = partners.pick(user, ids["open_stay_ids"], ids["open_trip_ids"])
        closing = partners.pick(user, ids["stop_stay_ids"], ids["stop_trip_ids"])
    except services.NotFound:
        raise RpcError(
            INVALID_PARAMS,
            "Every id must be one of the user's own stays, or own trips that aren't group trips",
        ) from None
    if not opening and not closing and new is None:
        raise RpcError(INVALID_PARAMS, "Nothing to change: give ids or new_stays")

    def run():
        partners.open_up(user, row, opening)
        for item in closing:
            partners.close(user, item, row)
        if new is not None:
            partners.set_new(user, row, new)
        return {
            "partner": name,
            "opened": [_item(i, True) for i in opening],
            "stopped": [_item(i, True) for i in closing],
            "your_new_stays_together": partners.new_on(user, row),
            "url": url("partners"),
        }

    out = _run(
        arguments,
        f"{name} can see and edit {len(opening)} more of the user's plans, and no longer "
        f"{len(closing)} of them. {NEVER}",
        run,
    )
    if arguments.get("dry_run"):
        # Read before it opens: a note may say something not meant for them.
        out["they_will_read"] = [
            {
                **_item(i, True),
                "notes": i.notes,
                **(
                    {
                        "private_until_now": i.visibility == Visibility.PRIVATE,
                        "events": [
                            {"title": e.title, "notes": e.notes}
                            for e in i.events.filter(only_me=False)
                        ],
                    }
                    if isinstance(i, Stay)
                    else {}
                ),
            }
            for i in opening
        ]
    return out


def _suggestion(user, arguments: dict, channel: str = "mcp") -> dict:
    """The owner's "keep it" to a partner who suggested deleting."""
    kind, pk = _text(arguments, "kind") or "stay", _int(arguments, "id", required=True)
    try:
        item = partners.pick(user, **{"trips" if kind == "trip" else "stays": [pk]})[0]
    except services.NotFound:
        raise RpcError(INVALID_PARAMS, f"No {kind} of the user's with id {pk}") from None

    def run():
        partners.keep(user, item)
        return {"kept": _item(item, True)}

    return _run(arguments, f"Keep “{item}” and drop the suggestion to delete it.", run)


def _one_stay(user, arguments: dict, channel: str = "mcp") -> dict:
    pk = _int(arguments, "suggestion_id")
    if pk is None:
        row = _partner(user, arguments)
        keep, drop = _int(arguments, "keep_id", True), _int(arguments, "drop_id", True)

        def suggest():
            return {"suggestion_id": partners.suggest_one(user, row, keep, drop).pk}

        return _run(
            arguments,
            f"Suggest to {_name(row, user)} to keep stay {keep} as the shared one and delete stay "
            f"{drop}. Nothing changes until they agree.",
            suggest,
        )
    agree = _yes(arguments, "agree")

    def reply():
        if not agree:
            partners.decline_one(user, pk)
            return {"kept_both": True}
        return {"shared": _item(partners.agree_one(user, pk, channel), True)}

    return _run(
        arguments,
        "Keep one shared stay: it is edited together, the other stay's events are copied to it, "
        "its notes become its owner's own note, and then the other stay is deleted. Its owner can "
        "undo that from Recent changes."
        if agree
        else "Keep both stays as they are.",
        reply,
    )


def _note(user, arguments: dict, channel: str = "mcp") -> dict:
    kind, pk = _text(arguments, "kind") or "stay", _int(arguments, "id", required=True)
    try:
        if kind == "trip":
            item = Trip.objects.filter(pk=pk, pot=False).first()
            if item is None or not (access.can_edit(user, item) or access.can_work(user, item)):
                raise services.NotFound
        else:
            item = services.get_stay(user, pk)
    except services.NotFound:
        raise RpcError(INVALID_PARAMS, f"No {kind} with id {pk} that the user can see") from None
    if not isinstance(arguments.get("text"), str):
        raise RpcError(INVALID_PARAMS, "text is required; empty takes the note away")

    def run():
        return {"own_note": partners.set_note(user, item, arguments["text"])}

    was = partners.note(user, item)
    return _run(arguments, f"Replace the user's own note, which now reads: {was or 'nothing'}", run)


TOOLS = [
    Tool(
        name="list_partners",
        title="Travel partners",
        description=(
            "The user's travel partners: people who edit chosen stays and trips together with "
            "them. What each opened to the other, requests waiting, who can be asked, and "
            "journeys both entered as separate stays. " + NEVER
        ),
        input_schema=_schema({}),
        scope="read",
        run=_list,
        read_only=True,
    ),
    Tool(
        name="ask_partner",
        title="Ask someone to be a travel partner",
        description=(
            "Ask someone who follows the user, or whom they follow, to be travel partners. They "
            "are told by email. Nothing opens by it." + ASK_FIRST
        ),
        input_schema=_schema({"user_id": {"type": "integer"}, "dry_run": DRY_RUN}, ("user_id",)),
        scope="write",
        run=_ask,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="answer_partner",
        title="Accept or decline a travel partner",
        description=(
            "Accept or decline a request to be travel partners. Accepting opens nothing by "
            "itself: choose_edited_together does." + ASK_FIRST
        ),
        input_schema=_schema(
            {"partner_id": PARTNER, "accept": {"type": "boolean"}, "dry_run": DRY_RUN},
            ("partner_id", "accept"),
        ),
        scope="write",
        run=_answer,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="end_partner",
        title="Stop being travel partners",
        description=(
            "End it, or take back a request. Editing stops at once for both, and each keeps "
            "what they own; what one added to the other's stay remains there." + ASK_FIRST
        ),
        input_schema=_schema({"partner_id": PARTNER, "dry_run": DRY_RUN}, ("partner_id",)),
        scope="write",
        run=_end,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="choose_edited_together",
        title="Choose what to edit together",
        description=(
            "Open some of the user's own stays and trips to a travel partner, who can then see "
            "and edit them, or stop that. Opening a trip opens its name and notes, and only the "
            "stays opened too. new_stays: the user's new stays with this partner on them open by "
            "themselves (off unless chosen; never a private one). Run dry_run first and show the "
            "user they_will_read, notes included, then ask. " + NEVER
        ),
        input_schema=_schema(
            {
                "partner_id": PARTNER,
                "open_stay_ids": IDS,
                "open_trip_ids": IDS,
                "stop_stay_ids": IDS,
                "stop_trip_ids": IDS,
                "new_stays": {"type": "boolean"},
                "dry_run": DRY_RUN,
            },
            ("partner_id",),
        ),
        scope="write",
        run=_choose,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="keep_suggested_item",
        title="Keep what a partner suggested deleting",
        description=(
            "Say no to a travel partner who suggested deleting one of the user's stays or trips. "
            "To say yes, use delete_item or delete_trip." + ASK_FIRST
        ),
        input_schema=_schema(
            {
                "kind": {"type": "string", "enum": ["stay", "trip"], "default": "stay"},
                "id": {"type": "integer"},
                "dry_run": DRY_RUN,
            },
            ("id",),
        ),
        scope="write",
        run=_suggestion,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="keep_one_stay",
        title="Keep one shared stay of two",
        description=(
            "For a journey that the user and a partner both entered (same_journey_twice in "
            "list_partners). Suggest which to keep with partner_id, keep_id and drop_id; or "
            "answer the partner's suggestion with suggestion_id and agree. Nothing is deleted "
            "without both agreeing." + ASK_FIRST
        ),
        input_schema=_schema(
            {
                "partner_id": PARTNER,
                "keep_id": {"type": "integer"},
                "drop_id": {"type": "integer"},
                "suggestion_id": {"type": "integer"},
                "agree": {"type": "boolean"},
                "dry_run": DRY_RUN,
            }
        ),
        scope="write",
        run=_one_stay,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="save_own_note",
        title="Write a note just for the user",
        description=(
            "Set the user's own note on a stay or trip, which nobody else ever sees, also on a "
            "partner's stay that is edited together (own_note in get_item). Replaces what is "
            "there; empty text takes it away."
        ),
        input_schema=_schema(
            {
                "kind": {"type": "string", "enum": ["stay", "trip"], "default": "stay"},
                "id": {"type": "integer"},
                "text": {"type": "string"},
                "dry_run": DRY_RUN,
            },
            ("id", "text"),
        ),
        scope="write",
        run=_note,
        read_only=False,
        idempotent=True,
        destructive=True,
    ),
]

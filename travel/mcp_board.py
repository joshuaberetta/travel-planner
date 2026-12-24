"""Connector tools for handoff boards (travel/board.py): the assistant's way
in. The other side uses the board's secret link, which only create_board and
replace_board_link return, once, at the moment they make it. Whatever was typed
at the link comes back marked `outside_party`.
"""

from . import board as boards
from .mcp import Tool, _int, _schema, _text
from .models_board import Board, Card, Party, Via
from .services import ServiceError

PARTY = {
    "type": "string",
    "enum": list(Party.values),
    "description": "assistant (you), guest (whoever uses the board's link) or owner (the user)",
}
STATUS = {"type": "string", "enum": list(Card.Status.values)}


def _who(board: Board, party: str, via: str = "") -> dict:
    out = {"role": party, "name": boards.name_of(board, party)}
    if via:
        out["by"] = via
    if via == Via.LINK:
        out["outside_party"] = True
    return out


def _card(board: Board, c: Card, full: bool = True) -> dict:
    row = {
        "id": c.pk,
        "version": c.version,
        "title": c.title,
        "status": c.status,
        "waiting_on": _who(board, c.waiting_on),
        "picked_up_by": _who(board, c.picked_by) if c.picked_by else None,
        "written_by": _who(board, c.author, c.via),
        "created": c.created.isoformat(timespec="minutes"),
        "updated": c.updated.isoformat(timespec="minutes"),
    }
    if full:
        row["details"] = c.details
        row["comments"] = [
            {
                "text": m.text,
                "written_by": _who(board, m.author, m.via),
                "at": m.created.isoformat(timespec="minutes"),
            }
            for m in c.comments.all()
        ]
    return row


def _board(user, arguments: dict) -> Board:
    return boards.owned(user, _int(arguments, "board", required=True))


def _list(user, arguments: dict, channel: str = "mcp") -> dict:
    rows = []
    for b in Board.objects.filter(owner=user).select_related("owner__person"):
        open_cards = [c for c in b.cards.all() if c.status in boards.OPEN]
        rows.append(
            {
                "id": b.pk,
                "name": b.name,
                "trip": b.trip.title if b.trip_id else None,
                "link": boards.link_state(b),
                "link_expires": b.expires_at.date().isoformat() if b.expires_at else None,
                "guest": b.guest_name,
                "last_change": b.updated.isoformat(timespec="minutes"),
                "open_cards": len(open_cards),
                "waiting_on_you": sum(1 for c in open_cards if c.waiting_on == Party.ASSISTANT),
                "waiting_on_owner": sum(1 for c in open_cards if c.waiting_on == Party.OWNER),
            }
        )
    return {"boards": rows}


def _get(user, arguments: dict, channel: str = "mcp") -> dict:
    b = _board(user, arguments)
    rows = boards.cards(b, first=Party.ASSISTANT, include_closed=bool(arguments.get("finished")))
    return {
        "board": {"id": b.pk, "name": b.name, "link": boards.link_state(b)},
        "last_change": b.updated.isoformat(timespec="minutes"),
        "cards": [_card(b, c) for c in rows],
        "log": [
            {
                "at": ch.created.isoformat(timespec="minutes"),
                "what": ch.what,
                "by": _who(b, ch.author, ch.via),
            }
            for ch in boards.changes(b, 20)
        ],
        "note": f"{boards.OUTSIDE} {boards.NOTICE}",
    }


def _add(user, arguments: dict, channel: str = "mcp") -> dict:
    b = _board(user, arguments)
    card = boards.add_card(
        b,
        Party.ASSISTANT,
        Via.CONNECTOR,
        _text(arguments, "title"),
        _text(arguments, "details"),
        _text(arguments, "waiting_on"),
    )
    return {"card": _card(b, card)}


def _comment(user, arguments: dict, channel: str = "mcp") -> dict:
    b = _board(user, arguments)
    card = boards.card_of(b, _int(arguments, "card", required=True))
    boards.comment(b, card, Party.ASSISTANT, Via.CONNECTOR, _text(arguments, "text"))
    return {"card": _card(b, boards.card_of(b, card.pk))}


def _change(user, arguments: dict, channel: str = "mcp") -> dict:
    b = _board(user, arguments)
    card = boards.card_of(b, _int(arguments, "card", required=True))
    card = boards.change(
        b,
        card,
        Party.ASSISTANT,
        Via.CONNECTOR,
        _int(arguments, "version", required=True),
        _text(arguments, "status"),
        _text(arguments, "waiting_on"),
    )
    return {"card": _card(b, card)}


BOARD = {"type": "integer", "description": "The board's id, from list_boards"}
CARD = {"type": "integer", "description": "The card's id, from get_board"}

DAYS = {
    "type": "integer",
    "enum": list(boards.EXPIRY_DAYS),
    "description": f"How long the link works. Default {boards.DEFAULT_DAYS}.",
}
LINK_NOTE = (
    "This link is the only key to the board and is not stored: give it to the user now, in "
    "full, to pass to the outside agent. Anyone holding it can read and write the board. "
    "Don't put it on a card or anywhere other people can read."
)


def _linked(board: Board, token: str) -> dict:
    return {
        "board": {"id": board.pk, "name": board.name, "guest": board.guest_name},
        "link": boards.link_url(token),
        "expires": board.expires_at.isoformat(timespec="minutes"),
        "note": LINK_NOTE,
    }


def _create(user, arguments: dict, channel: str = "mcp") -> dict:
    board, token = boards.create(
        user,
        _text(arguments, "name"),
        _text(arguments, "guest_name"),
        arguments.get("days") or boards.DEFAULT_DAYS,
        author=Party.ASSISTANT,
        via=Via.CONNECTOR,
    )
    return _linked(board, token)


def _replace(user, arguments: dict, channel: str = "mcp") -> dict:
    board = _board(user, arguments)
    token = boards.new_link(
        board, arguments.get("days") or boards.DEFAULT_DAYS, Party.ASSISTANT, Via.CONNECTOR
    )
    return _linked(board, token)


def _set_state(user, arguments: dict, channel: str = "mcp") -> dict:
    board = _board(user, arguments)
    state = _text(arguments, "state")
    if state not in ("paused", "on", "closed"):
        raise ServiceError("Unknown state", {"state": ["Use paused, on or closed."]})
    if board.closed_at:
        raise ServiceError("Closed", {"board": ["That board is closed for good."]})
    if state == "closed":
        boards.close(board)
    else:
        boards.pause(board, state == "paused")
    return {
        "board": {"id": board.pk, "name": board.name},
        "link": boards.link_state(board),
        "note": (
            "Closed for good: the link is dead and the board is read-only."
            if state == "closed"
            else "A paused link refuses the outside agent until it is switched back on."
        ),
    }


TOOLS = [
    Tool(
        name="list_boards",
        title="Handoff boards",
        description=(
            "The user's handoff boards: shared lists of cards that you, the user and an outside "
            "agent (through a secret link) pass tasks across. Shows how many open cards wait on "
            "you and on the user."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_list,
    ),
    Tool(
        name="get_board",
        title="A handoff board's cards",
        description=(
            "A board's cards, those waiting on you first, with comments and the change log. "
            + boards.OUTSIDE
            + " Each card has a version: send it back when you change the card."
        ),
        input_schema=_schema(
            {
                "board": BOARD,
                "finished": {"type": "boolean", "description": "Also done and cancelled cards"},
            },
            ("board",),
        ),
        scope="read",
        run=_get,
    ),
    Tool(
        name="add_board_card",
        title="Add a card to a handoff board",
        description=(
            "Hand a task over, or leave an update: a card with a title, details and who it waits "
            "on. The outside agent reads it at the board's link, so write what it needs to act "
            "and nothing private it doesn't need. " + boards.NOTICE
        ),
        input_schema=_schema(
            {
                "board": BOARD,
                "title": {"type": "string", "maxLength": boards.TITLE},
                "details": {"type": "string", "maxLength": boards.DETAILS},
                "waiting_on": PARTY,
            },
            ("board", "title", "waiting_on"),
        ),
        scope="write",
        run=_add,
        read_only=False,
    ),
    Tool(
        name="comment_on_board_card",
        title="Comment on a board's card",
        description=(
            "Add a comment to a card. Comments are only added, never changed. " + boards.NOTICE
        ),
        input_schema=_schema(
            {
                "board": BOARD,
                "card": CARD,
                "text": {"type": "string", "maxLength": boards.COMMENT},
            },
            ("board", "card", "text"),
        ),
        scope="write",
        run=_comment,
        read_only=False,
    ),
    Tool(
        name="change_board_card",
        title="Change a card's status or who it waits on",
        description=(
            "Pick a card up (status picked), hand it on (waiting_on), ask the user (needs_owner), "
            "or finish it (done, cancelled). Send the version you last read: if the card changed "
            "since, or the other agent picked it up first, nothing changes and you are told. "
            "Then read the board again before deciding."
        ),
        input_schema=_schema(
            {
                "board": BOARD,
                "card": CARD,
                "version": {"type": "integer", "description": "The card's version from get_board"},
                "status": STATUS,
                "waiting_on": PARTY,
            },
            ("board", "card", "version"),
        ),
        scope="write",
        run=_change,
        read_only=False,
        idempotent=True,
    ),
    Tool(
        name="create_board",
        title="Make a handoff board",
        description=(
            "Make a new board and its secret link, when the user asks for one. Returns the link "
            "once. " + LINK_NOTE
        ),
        input_schema=_schema(
            {
                "name": {"type": "string", "maxLength": 80},
                "guest_name": {
                    "type": "string",
                    "maxLength": 40,
                    "description": "What to call whoever uses the link. Default Ka.",
                },
                "days": DAYS,
            },
            ("name",),
        ),
        scope="write",
        run=_create,
        read_only=False,
    ),
    Tool(
        name="replace_board_link",
        title="Replace a board's link",
        description=(
            "Make a fresh link for a board, when the user asks. The old link stops working at "
            "once, so the outside agent is cut off until it has the new one. Also switches a "
            "paused or expired link back on. Returns the new link once. " + LINK_NOTE
        ),
        input_schema=_schema({"board": BOARD, "days": DAYS}, ("board",)),
        scope="write",
        run=_replace,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="set_board_state",
        title="Pause, resume or close a board",
        description=(
            "Pause a board's link so the outside agent can't read or write for now, switch "
            "it back on, or close the board for good when the job is finished: the link dies "
            "and the board becomes read-only. Closing can't be undone, so only when the user "
            "asks."
        ),
        input_schema=_schema(
            {"board": BOARD, "state": {"type": "string", "enum": ["paused", "on", "closed"]}},
            ("board", "state"),
        ),
        scope="write",
        run=_set_state,
        read_only=False,
        destructive=True,
    ),
]

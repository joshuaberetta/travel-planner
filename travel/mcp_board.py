"""Connector tools for handoff boards (travel/board.py): the assistant's way
in. The other side uses the board's secret link, which only create_board and
replace_board_link return, once, at the moment they make it. Whatever was typed
at the link comes back marked `outside_party`.
"""

from . import board as boards
from . import stayprefs
from .mcp import Tool, _int, _schema, _text
from .models import Trip
from .models_board import Board, Card, Offer, Party, Via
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
    if c.need or c.place or c.starts:
        row["need"] = {
            "kind": c.need or None,
            "place": c.place,
            "starts": c.starts.isoformat() if c.starts else None,
            "ends": c.ends.isoformat() if c.ends else None,
            "trip": {"id": c.trip_id, "title": c.trip.title} if c.trip_id else None,
        }
    found = boards.offers(c)
    row["offers_open"] = sum(1 for o in found if o.status in boards.LIVE)
    if full:
        row["offers"] = [_offer(board, o) for o in found]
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


def _offer(board: Board, o: Offer) -> dict:
    row = boards.offer_dict(board, o)
    row["written_by"] = _who(board, o.author, o.via)
    if o.card.need == Card.Need.LODGING or o.checks:
        # The owner's own list against what was found; never shown at the link.
        row["stay_checks"] = stayprefs.report(board.owner, o)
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
                "waiting_on_owner": sum(
                    1 for c in open_cards if c.waiting_on == Party.OWNER and not boards.settled(c)
                ),
            }
        )
    return {"boards": rows}


def _get(user, arguments: dict, channel: str = "mcp") -> dict:
    b = _board(user, arguments)
    rows = boards.cards(b, first=Party.ASSISTANT, include_closed=bool(arguments.get("finished")))
    return {
        "board": {"id": b.pk, "name": b.name, "link": boards.link_state(b)},
        # Private to the user: for places to stay on this board, never to be
        # written on a card, which the outside agent reads.
        "places_to_stay": stayprefs.prefs(user),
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
        need=_text(arguments, "need"),
        place=_text(arguments, "place"),
        starts=arguments.get("starts"),
        ends=arguments.get("ends"),
        trip=_trip(user, arguments),
    )
    return {"card": _card(b, card)}


def _trip(user, arguments: dict):
    pk = _int(arguments, "trip")
    if pk is None:
        return None
    trip = Trip.objects.filter(pk=pk, owner=user, pot=False).first()
    if trip is None:
        raise ServiceError("No such trip", {"trip": ["That isn't one of the user's trips."]})
    return trip


def _save_offer(user, arguments: dict, channel: str = "mcp") -> dict:
    b = _board(user, arguments)
    data = {k: arguments[k] for k in boards.OFFER_FIELDS if k in arguments}
    if arguments.get("offer") is not None:
        offer = boards.offer_of(b, _int(arguments, "offer"))
        offer = boards.update_offer(
            b, offer, Party.ASSISTANT, Via.CONNECTOR, _int(arguments, "version"), data
        )
    else:
        card = boards.card_of(b, _int(arguments, "card", required=True))
        offer = boards.add_offer(b, card, Party.ASSISTANT, Via.CONNECTOR, data)
    if arguments.get("checks") is not None:
        stayprefs.record(offer, arguments["checks"])
    return _after(b, offer)


def _after(b: Board, offer: Offer) -> dict:
    card = boards.card_of(b, offer.card_id)
    out = {"offer": _offer(b, offer), "card": _card(b, card)}
    if offer.status in boards.SETTLED:
        out["note"] = "The other open offers on this card were dropped. " + (
            f"Draft booking {offer.draft_id} waits for the user's review (list_drafts)."
            if offer.draft_id
            else "No draft booking was made: the offer needs starts_at and tz for one. "
            "Add them, or use create_drafts once it is booked."
        )
    return out


def _choose(user, arguments: dict, channel: str = "mcp") -> dict:
    b = _board(user, arguments)
    offer = boards.offer_of(b, _int(arguments, "offer", required=True))
    offer = boards.choose(
        b, offer, Party.ASSISTANT, Via.CONNECTOR, _int(arguments, "version", required=True)
    )
    return _after(b, offer)


def _threads(user, arguments: dict, channel: str = "mcp") -> dict:
    groups = boards.threads(user)
    needs = [n for g in groups for n in g["needs"]]
    live = [o for n in needs for o in n["offers"] if o["status"] in boards.LIVE]
    return {
        "open_cards": len(needs),
        # As on the website: a card that only needs closing waits for no answer.
        "waiting_on_user": sum(
            1 for n in needs if n["waiting_on"] == Party.OWNER and not n["settled"]
        ),
        "only_to_mark_as_done": sum(1 for n in needs if n["settled"]),
        "waiting_on_you": sum(1 for n in needs if n["waiting_on"] == Party.ASSISTANT),
        "offers_open": len(live),
        "offers_without_an_answer": sum(1 for o in live if o["status"] == "asked"),
        "offers_quiet": sum(1 for o in live if o["quiet"]),
        "by_trip": groups,
        "note": boards.OUTSIDE,
    }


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


STAY_CHECKS = {
    "type": "array",
    "description": (
        "For a place to stay: what was found on the things the user wants checked "
        "(places_to_stay.must_check in get_my_details), each with where it was read. "
        "Never a guess: leave one out until it has been looked up, and it shows as not "
        "checked yet. A check given again replaces the earlier one"
    ),
    "items": {
        "type": "object",
        "properties": {
            "what": {"type": "string", "description": "The line from must_check"},
            "found": {"type": "string", "description": "What was found, in a sentence or two"},
            "source": {"type": "string", "description": "http(s) link to where it was read"},
        },
        "required": ["what", "found", "source"],
    },
}
OFFER_PROPS = {
    "vendor": {"type": "string", "maxLength": 120, "description": "Who was asked"},
    "channel": {"type": "string", "enum": list(Offer.Channel.values)},
    "contact": {"type": "string", "maxLength": 160, "description": "A number or address"},
    "status": {
        "type": "string",
        "enum": list(Offer.Status.values),
        "description": (
            "asked (no answer yet), quoted, held (kept for the user for now), unavailable, "
            "dropped (no longer considered; say why in dropped_why), chosen, booked"
        ),
    },
    "price": {"type": ["number", "string"], "description": "The whole price quoted"},
    "currency": {"type": "string", "description": "Three letters, e.g. EUR"},
    "terms": {"type": "string", "maxLength": 300, "description": "What the price covers"},
    "valid_until": {"type": "string", "description": "Date the quote or hold lapses"},
    "reference": {"type": "string", "maxLength": 60},
    "notes": {"type": "string", "maxLength": boards.COMMENT},
    "dropped_why": {"type": "string", "maxLength": 200},
    "early_checkin": {
        "type": "string",
        "enum": ["yes", "no", "on_request", ""],
        "description": (
            "For a place to stay: whether arriving before the standard check-in is possible. "
            "Leave out or send empty while nobody has asked; never guess no"
        ),
    },
    "early_checkin_time": {"type": "string", "description": "From when, local: 12:00"},
    "early_checkin_fee": {
        "type": ["number", "string"],
        "description": "What it costs, in the offer's currency; 0 if free",
    },
    "late_checkout": {
        "type": "string",
        "enum": ["yes", "no", "on_request", ""],
        "description": "For a place to stay: whether leaving after standard checkout is possible",
    },
    "late_checkout_time": {"type": "string", "description": "Until when, local: 14:00"},
    "late_checkout_fee": {
        "type": ["number", "string"],
        "description": "What it costs, in the offer's currency; 0 if free",
    },
    "asked_on": {
        "type": "string",
        "description": "The day the place was asked, if not today: 2026-12-22",
    },
    "last_heard": {
        "type": "string",
        "description": (
            "The day the place last answered. Leave out if it never has. Give it whenever "
            "you record an answer that didn't come today."
        ),
    },
    "starts_at": {"type": "string", "description": "Local start, e.g. 2027-01-04T15:00"},
    "ends_at": {"type": "string", "description": "Local end"},
    "tz": {"type": "string", "description": "Time zone of those times, e.g. Europe/Lisbon"},
}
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
        read_only=True,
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
        read_only=True,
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
                "need": {
                    "type": "string",
                    "enum": list(Card.Need.values),
                    "description": (
                        "Set when the card is something to find and book (a car, a table, "
                        "a room): the places asked are then recorded on it as offers."
                    ),
                },
                "place": {"type": "string", "maxLength": 120, "description": "Where it is for"},
                "starts": {"type": "string", "description": "First day it is for"},
                "ends": {"type": "string", "description": "Last day it is for"},
                "trip": {"type": "integer", "description": "One of the user's trips, by id"},
            },
            ("board", "title", "waiting_on"),
        ),
        scope="write",
        run=_add,
        read_only=False,
        destructive=True,
        open_world=True,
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
        destructive=True,
        open_world=True,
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
        destructive=True,
        open_world=True,
    ),
    Tool(
        name="save_board_offer",
        title="Record a place asked, or what it answered",
        description=(
            "Record one place that was asked about a card's need (give card and vendor), or "
            "change one already there (give offer and the version you last read): its answer, "
            "price, a hold, that it is unavailable, or that it was dropped. Dates are when things "
            "happened, not when you write them down: give asked_on and last_heard if not today. "
            "no_answer_days counts from asked_on. One offer per "
            "place asked, kept up to date, so the user sees every thread and where it stands. "
            "Marking one chosen or booked drops the others; choose only at the user's word. "
            "For a place to stay, checks records what was found on each thing the user wants "
            "checked (places_to_stay in get_board), with its source; stay_checks in the answer "
            "shows what is still not checked. Those lists are private: never put them, or a "
            "reason for them, in vendor, notes or a card, which the outside agent reads. "
            + boards.NOTICE
        ),
        input_schema=_schema(
            {
                "board": BOARD,
                "card": CARD,
                "offer": {"type": "integer", "description": "To change one: its id"},
                "version": {"type": "integer", "description": "The offer's version, to change"},
                **OFFER_PROPS,
                "checks": STAY_CHECKS,
            },
            ("board",),
        ),
        scope="write",
        run=_save_offer,
        read_only=False,
        destructive=True,
        open_world=True,
    ),
    Tool(
        name="choose_board_offer",
        title="Take one offer and drop the rest",
        description=(
            "Mark the offer the user has decided on. The other open offers on its card are "
            "dropped, the card passes to the outside agent to book, and a draft booking is "
            "made for the user's review when the offer has starts_at and tz. Only when the "
            "user has said which one. This books and pays for nothing."
        ),
        input_schema=_schema(
            {
                "board": BOARD,
                "offer": {"type": "integer", "description": "The offer's id, from get_board"},
                "version": {"type": "integer", "description": "The offer's version"},
            },
            ("board", "offer", "version"),
        ),
        scope="write",
        run=_choose,
        read_only=False,
        idempotent=True,
        destructive=True,
        open_world=True,
    ),
    Tool(
        name="list_open_threads",
        title="Everything still open across handoff boards",
        description=(
            "Every open card on all the user's boards, grouped by trip, with the offers on "
            "each: who was asked, what they quoted, who hasn't answered, and whether a card "
            "waits on you, the user or the outside agent. Start here when the user asks "
            "where things stand."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_threads,
        read_only=True,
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
                    "description": "What to call whoever uses the link. Default Guest.",
                },
                "days": DAYS,
            },
            ("name",),
        ),
        scope="write",
        run=_create,
        read_only=False,
        open_world=True,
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
        open_world=True,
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
        open_world=True,
    ),
]
NAMES = frozenset(tool.name for tool in TOOLS)

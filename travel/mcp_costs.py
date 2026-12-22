"""Connector tools for a group trip's shared costs: read them and the
balances, add or change a cost with its split, delete one, and record a
payment between two members. Receipts are pictures and are added in the app.

Money needs the budget scope, like the user's own bookings and spending.
"""

from . import costs, group, services
from .mcp import DRY_RUN, INVALID_PARAMS, RpcError, Tool, _int, _schema, _text
from .mcp_group import DAY, ROLES, TRIP, _trip
from .mcp_money import BUDGET
from .models_costs import TripCost
from .pages import url


def _run(fn):
    try:
        return fn()
    except group.GroupError as exc:
        text = str(exc) or "That isn't allowed at your role on this trip."
        raise services.ServiceError(text, {"__all__": [text]}) from exc


def _link(trip) -> str:
    return url("group_costs", trip.code)


def _get(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    data = _run(lambda: costs.summary(user, trip))
    data["trip"] = trip.title
    data["url"] = _link(trip)
    data["hint"] = (
        "Balances are per currency and never converted: above zero is owed money, "
        "below zero owes. to_settle is the fewest payments that square it; "
        "record_group_payment records one once it has really been paid."
    )
    return data


def _member(trip, who: str, what: str, allowed=None):
    """A member by username or member id."""
    people = allowed if allowed is not None else costs.people(trip)
    text = str(who or "").strip().lstrip("@")
    for m in people:
        if text and (text.lower() == m.user.username.lower() or text == str(m.pk)):
            return m
    names = ", ".join(m.user.username for m in people)
    raise RpcError(INVALID_PARAMS, f"{what}: no traveller {who!r} on this trip. They are: {names}")


def _save(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    cost = None
    if arguments.get("cost_id") is not None:
        cost = costs.costs(trip).filter(pk=_int(arguments, "cost_id", required=True)).first()
        if cost is None:
            raise RpcError(INVALID_PARAMS, "No such cost on this trip")
    allowed = costs.people(trip)
    if cost is not None:
        known = costs.everyone(trip)
        have = {m.pk for m in allowed}
        allowed += [
            known[pk]
            for pk in {cost.paid_by_id, *(s.member_id for s in cost.shares.all())}
            if pk not in have
        ]
    mode = _text(arguments, "split") or (cost.split if cost else "equal")
    given = arguments.get("parts")
    if given is None and cost is not None and "split" not in arguments:
        parts = {s.member_id: s.weight for s in cost.shares.all()}
    elif not given:
        if mode != "equal":
            raise RpcError(INVALID_PARAMS, "parts is required unless the split is equal")
        parts = {m.pk: None for m in costs.people(trip)}
    else:
        if not isinstance(given, list):
            raise RpcError(INVALID_PARAMS, "parts is a list of {who, value}")
        parts = {}
        for part in given:
            if not isinstance(part, dict):
                raise RpcError(INVALID_PARAMS, "parts is a list of {who, value}")
            parts[_member(trip, part.get("who"), "parts", allowed).pk] = part.get("value")

    def pick(key, old):
        return arguments[key] if key in arguments else old

    payer = arguments.get("paid_by")
    data = {
        "description": pick("description", cost.description if cost else ""),
        "amount": pick("amount", cost.amount if cost else None),
        "currency": pick("currency", cost.currency if cost else ""),
        "date": pick("date", cost.date if cost else None),
        "category": pick("category", cost.category if cost else ""),
        "notes": pick("notes", cost.notes if cost else ""),
        "split": mode,
        "parts": parts,
        "paid_by": (
            _member(trip, payer, "paid_by", allowed).pk
            if payer
            else (cost.paid_by_id if cost else _me(user, trip, allowed))
        ),
    }
    if arguments.get("dry_run"):
        amount = _run(lambda: costs._amount(data["amount"]))
        owed = _run(lambda: costs.split(amount, mode, parts))
        names = {m.pk: costs.name(m) for m in allowed}
        return {
            "dry_run": True,
            "would": f"{'change' if cost else 'add'} “{data['description']}”",
            "parts": [{"who": names[m], "amount": str(v)} for m, v in owed.items()],
        }
    saved = _run(lambda: costs.save_cost(user, trip, data, cost))
    fresh = costs.costs(trip).get(pk=saved.pk)
    return {
        "saved": costs.cost_dict(fresh, costs.everyone(trip)),
        "url": _link(trip),
        "note": "Everyone on the trip sees this. A receipt photo can be added in the app.",
    }


def _me(user, trip, allowed):
    mine = next((m.pk for m in allowed if m.user_id == user.pk), None)
    if mine is None:
        raise RpcError(INVALID_PARAMS, "paid_by is required: say who paid, by username")
    return mine


def _delete(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    cost = costs.costs(trip).filter(pk=_int(arguments, "cost_id", required=True)).first()
    if cost is None:
        raise RpcError(INVALID_PARAMS, "No such cost on this trip")
    what = f"{cost.description}, {cost.amount} {cost.currency}"
    if arguments.get("dry_run"):
        return {"dry_run": True, "would": f"delete “{what}” and its receipts"}
    _run(lambda: costs.delete_cost(user, cost))
    return {"deleted": what, "note": "This can't be undone; add it again if it was a mistake."}


def _pay(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    known = list(costs.everyone(trip).values())
    known = [m for m in known if m.user_id]
    payer = _member(trip, _text(arguments, "from"), "from", known)
    receiver = _member(trip, _text(arguments, "to"), "to", known)
    amount, currency = arguments.get("amount"), _text(arguments, "currency")
    would = f"record that {costs.name(payer)} paid {costs.name(receiver)} {amount} {currency}"
    if arguments.get("dry_run"):
        return {"dry_run": True, "would": would}
    saved = _run(
        lambda: costs.record_payment(
            user, trip, payer.pk, receiver.pk, amount, currency, arguments.get("date")
        )
    )
    data = costs.summary(user, trip)
    return {
        "recorded": costs.cost_dict(costs.costs(trip).get(pk=saved.pk), costs.everyone(trip)),
        "balances": data["balances"],
        "to_settle": data["to_settle"],
    }


SPLITS = [value for value, _ in TripCost.Split.choices]
CATEGORIES = [value for value, _ in TripCost._meta.get_field("category").choices]

TOOLS = [
    Tool(
        name="get_group_costs",
        title="Shared costs and balances of a group trip",
        description=(
            "What a group trip's members have paid for and how each cost is split, the "
            "balance of each person per currency, and the payments that would settle "
            "up. Every member of the trip sees the same."
        ),
        input_schema=_schema({"code": TRIP}, ("code",)),
        scope=BUDGET,
        run=_get,
    ),
    Tool(
        name="save_group_cost",
        title="Add or change a shared cost on a group trip",
        description=(
            "Add something that was paid for on a group trip, or with cost_id change "
            "one. Give description, amount, currency and who paid (username; the user "
            "if left out). split is equal (between everyone travelling, or only the "
            "people in parts), shares (parts values like 2 and 1), percent (values "
            "adding up to 100) or amount (values adding up to the amount). Use dry_run "
            "to see what each person would pay. Only the person who added a cost, or "
            "an organiser, can change it." + ROLES
        ),
        input_schema=_schema(
            {
                "code": TRIP,
                "cost_id": {"type": "integer", "description": "To change a cost"},
                "description": {"type": "string"},
                "amount": {"type": "number"},
                "currency": {"type": "string", "description": "Three letters, e.g. EUR"},
                "date": DAY,
                "category": {"type": "string", "enum": CATEGORIES},
                "paid_by": {"type": "string", "description": "Username of who paid"},
                "split": {"type": "string", "enum": SPLITS},
                "parts": {
                    "type": "array",
                    "description": "Who it is split with; value: shares, a percentage or an amount",
                    "items": {
                        "type": "object",
                        "properties": {"who": {"type": "string"}, "value": {"type": "number"}},
                        "required": ["who"],
                    },
                },
                "notes": {"type": "string"},
                "dry_run": DRY_RUN,
            },
            ("code",),
        ),
        scope=BUDGET,
        read_only=False,
        run=_save,
    ),
    Tool(
        name="delete_group_cost",
        title="Delete a shared cost or payment",
        description=(
            "Delete a cost or a recorded payment from a group trip, with its receipts. "
            "It changes everyone's balance and can't be undone, so confirm first." + ROLES
        ),
        input_schema=_schema(
            {"code": TRIP, "cost_id": {"type": "integer"}, "dry_run": DRY_RUN}, ("code", "cost_id")
        ),
        scope=BUDGET,
        read_only=False,
        destructive=True,
        run=_delete,
    ),
    Tool(
        name="record_group_payment",
        title="Record that one member paid another back",
        description=(
            "Record a payment between two members of a group trip, to settle up. Only "
            "record what has really been paid: Vagemo moves no money. The user can "
            "record payments they made or received; an organiser can record any." + ROLES
        ),
        input_schema=_schema(
            {
                "code": TRIP,
                "from": {"type": "string", "description": "Username of who paid"},
                "to": {"type": "string", "description": "Username of who was paid"},
                "amount": {"type": "number"},
                "currency": {"type": "string"},
                "date": DAY,
                "dry_run": DRY_RUN,
            },
            ("code", "from", "to", "amount", "currency"),
        ),
        scope=BUDGET,
        read_only=False,
        run=_pay,
    ),
]

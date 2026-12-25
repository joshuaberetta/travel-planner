"""Connector tools for a group trip's shared costs: read them and the
balances, add or change a cost with its split, delete one, and record a
payment between two members. Receipts are pictures and are added in the app.

Money needs the budget scope, like the user's own bookings and spending.
"""

from . import costs, group, pots, services
from .mcp import DRY_RUN, INVALID_PARAMS, RpcError, Tool, _date, _int, _schema, _text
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
    if trip.pot:
        if "label" in arguments:
            data["label"] = _run(lambda: pots.find_label(trip, arguments.get("label")))
        elif cost is None:
            # No label given: the one whose dates hold the day, if any.
            day = _run(lambda: costs._day(data["date"]))
            data["label"] = pots.label_for(trip, day)
    elif arguments.get("label"):
        raise RpcError(INVALID_PARAMS, "label is for a shared pot; a group trip has none")
    if arguments.get("dry_run"):
        amount = _run(lambda: costs._amount(data["amount"]))
        owed = _run(lambda: costs.split(amount, mode, parts))
        names = {m.pk: costs.name(m) for m in allowed}
        label = data.get("label")
        return {
            "dry_run": True,
            "would": f"{'change' if cost else 'add'} “{data['description']}”",
            "parts": [{"who": names[m], "amount": str(v)} for m, v in owed.items()],
            **({"label": label.name if label else None} if trip.pot else {}),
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


# --- Shared pots ---------------------------------------------------------------


def _pot(user, arguments, key="code"):
    code = _text(arguments, key)
    if not code:
        raise RpcError(INVALID_PARAMS, f"{key} is required (from list_pots)")
    try:
        return pots.get_pot(user, code)
    except (services.NotFound, ValueError):
        raise RpcError(INVALID_PARAMS, "No such pot") from None


def _label_dict(label) -> dict:
    return {
        "id": label.pk,
        "name": label.name,
        "start": label.start_date.isoformat() if label.start_date else None,
        "end": label.end_date.isoformat() if label.end_date else None,
    }


def _amounts(by: dict) -> dict:
    return {currency: str(value) for currency, value in by.items()}


def _list_pots(user, arguments: dict, channel: str = "mcp") -> dict:
    out = []
    for pot in pots.my_pots(user):
        net = costs.balances(pot)
        known = costs.everyone(pot)
        mine = next((m.pk for m in known.values() if m.user_id == user.pk), None)
        out.append(
            {
                "code": pot.code,
                "name": pot.title,
                "people": [
                    {
                        "name": costs.name(m),
                        "username": m.user.username,
                        "you": m.user_id == user.pk,
                    }
                    for m in costs.people(pot)
                ],
                "invited": group.pending(pot).count(),
                "labels": [_label_dict(label) for label in pots.labels(pot)],
                "your_balance": {c: str(by.get(mine, 0)) for c, by in net.items()},
                "url": _link(pot),
            }
        )
    return {
        "pots": out,
        "can_start_one": pots.can_start(user),
        "hint": "your_balance: above zero you are owed money, below zero you owe. "
        "Costs are added with save_group_cost and read with get_pot, using the pot's code.",
    }


def _get_pot(user, arguments: dict, channel: str = "mcp") -> dict:
    pot = _pot(user, arguments)
    start, end = _date(arguments, "start"), _date(arguments, "end")
    label = None
    if arguments.get("label"):
        label = _run(lambda: pots.find_label(pot, arguments.get("label")))
    every = list(costs.costs(pot))
    rows = pots.spending(pot, start, end, label, every)
    known = costs.everyone(pot)
    whole = _run(lambda: costs.summary(user, pot))
    totals = pots.totals(rows)
    return {
        "pot": pot.title,
        "code": pot.code,
        "url": _link(pot),
        "people": whole["people"],
        "labels": [_label_dict(x) for x in pots.labels(pot)],
        "showing": {
            "start": start.isoformat() if start else None,
            "end": end.isoformat() if end else None,
            "label": label.name if label else None,
        },
        "spent": _amounts(totals["spent"]),
        "by_label": {k or "(no trip)": _amounts(v) for k, v in totals["by_label"].items()},
        "by_month": {k: _amounts(v) for k, v in totals["by_month"].items()},
        "by_year": {k: _amounts(v) for k, v in totals["by_year"].items()},
        "by_category": {k: _amounts(v) for k, v in totals["by_category"].items()},
        "balances": whole["balances"],
        "to_settle": whole["to_settle"],
        "costs": [costs.cost_dict(c, known) for c in rows],
        "hint": "spent and the by_ totals cover the costs shown (start, end and label narrow "
        "them) and never count a payment between members. balances and to_settle are for the "
        "whole pot, whatever is shown: above zero is owed money, below zero owes. Amounts "
        "are per currency and not converted.",
    }


def _create_pot(user, arguments: dict, channel: str = "mcp") -> dict:
    name = _text(arguments, "name")
    invite = arguments.get("invite") or []
    if not isinstance(invite, list):
        raise RpcError(INVALID_PARAMS, "invite is a list of usernames")
    from django.contrib.auth import get_user_model

    people = []
    for who in invite:
        text = str(who or "").strip().lstrip("@")
        target = get_user_model().objects.filter(username__iexact=text).first()
        people.append((text, target))
    if arguments.get("dry_run"):
        return {
            "dry_run": True,
            "would": f"start the pot “{name}”"
            + (f" and invite {', '.join(t for t, _u in people)}" if people else ""),
        }

    def run():
        pot = pots.create(user, name)
        for text, target in people:
            if target is None:
                raise group.GroupError(f"No account “{text}” to invite.")
            group.invite_user(user, pot, target)
        return pot

    from django.db import transaction

    with transaction.atomic():
        pot = _run(run)
    return {
        "code": pot.code,
        "name": pot.title,
        "invited": [text for text, _u in people],
        "url": _link(pot),
        "note": "Invited people join when they accept; a cost can be split with them from then.",
    }


def _save_label(user, arguments: dict, channel: str = "mcp") -> dict:
    pot = _pot(user, arguments)
    label = None
    if arguments.get("label_id") is not None:
        label = pots.labels(pot).filter(pk=_int(arguments, "label_id", required=True)).first()
        if label is None:
            raise RpcError(INVALID_PARAMS, "No such label in this pot")

    def pick(key, old):
        return arguments[key] if key in arguments else old

    name = pick("name", label.name if label else "")
    start = pick("start", label.start_date if label else None)
    end = pick("end", label.end_date if label else None)
    if arguments.get("dry_run"):
        return {"dry_run": True, "would": f"{'change' if label else 'add'} the label “{name}”"}
    saved = _run(lambda: pots.save_label(user, pot, name, start, end, label))
    return {"saved": _label_dict(saved), "note": "Everyone in the pot sees this label."}


def _move(user, arguments: dict, channel: str = "mcp") -> dict:
    pot = _pot(user, arguments, "pot_code")
    source = _trip(user, {"code": _text(arguments, "from_code")})
    dry = bool(arguments.get("dry_run"))
    moved = _run(lambda: pots.move_costs(user, source, pot, dry_run=dry))
    text = (
        f"{moved['costs']} costs from “{source.title}” to “{pot.title}”, "
        f"labelled “{moved['label']}”"
    )
    if dry:
        return {"dry_run": True, "would": f"move {text}"}
    return {"moved": text, "url": _link(pot)}


POT = {"type": "string", "description": "The pot's code, from list_pots"}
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
            "an organiser, can change it. A shared pot takes costs the same way, with "
            "the pot's code: for something that is for one person only, put only them in "
            "parts (if they also paid, nobody owes anything)." + ROLES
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
                "label": {
                    "type": "string",
                    "description": "In a pot: a trip label by name or id, or empty for none. "
                    "Left out, a new cost takes the label whose dates hold its day.",
                },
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
    Tool(
        name="list_pots",
        title="Shared pots the user is in",
        description=(
            "Pots: people who share what they spend all year, with no route or dates "
            "(a couple, a group of friends). Each has a code, its people, its trip "
            "labels and the user's balance. Costs in a pot are read with get_pot and "
            "written with save_group_cost, record_group_payment and delete_group_cost, "
            "giving the pot's code."
        ),
        input_schema=_schema({}),
        scope=BUDGET,
        run=_list_pots,
    ),
    Tool(
        name="get_pot",
        title="A pot's costs, totals and balances",
        description=(
            "Everything in a shared pot in one call: the costs, what was spent in all "
            "and by trip label, month, year and category, each person's balance and "
            "the payments that would settle up. start, end and label narrow the costs "
            "and totals; the balances always cover the whole pot. Every member sees the same."
        ),
        input_schema=_schema(
            {
                "code": POT,
                "start": DAY,
                "end": DAY,
                "label": {"type": "string", "description": "A trip label, by name or id"},
            },
            ("code",),
        ),
        scope=BUDGET,
        run=_get_pot,
    ),
    Tool(
        name="create_pot",
        title="Start a shared pot",
        description=(
            "Start a pot for shared spending, such as “Alex and Robin”, and invite "
            "people by username (people the user follows or who follow them). An "
            "invitation is seen by the other person, so only at the user's word."
        ),
        input_schema=_schema(
            {
                "name": {"type": "string"},
                "invite": {"type": "array", "items": {"type": "string"}},
                "dry_run": DRY_RUN,
            },
            ("name",),
        ),
        scope=BUDGET,
        read_only=False,
        run=_create_pot,
    ),
    Tool(
        name="save_pot_label",
        title="Add or change a trip label in a pot",
        description=(
            "A pot keeps its own trip labels, a name and dates if known, because trips "
            "are private to each person. Everyone in the pot sees a label. With "
            "label_id, change one."
        ),
        input_schema=_schema(
            {
                "code": POT,
                "label_id": {"type": "integer"},
                "name": {"type": "string"},
                "start": DAY,
                "end": DAY,
                "dry_run": DRY_RUN,
            },
            ("code",),
        ),
        scope=BUDGET,
        read_only=False,
        run=_save_label,
    ),
    Tool(
        name="move_costs_to_pot",
        title="Move a group trip's costs into a pot",
        description=(
            "Move every cost and payment of a group trip into a pot, under a label "
            "named after the trip. The user has to organise the trip, and everyone on "
            "its costs has to be in the pot already. Balances move over unchanged. "
            "Everyone on both sees it, so confirm first; dry_run says what would move."
        ),
        input_schema=_schema(
            {"from_code": TRIP, "pot_code": POT, "dry_run": DRY_RUN}, ("from_code", "pot_code")
        ),
        scope=BUDGET,
        read_only=False,
        run=_move,
    ),
]

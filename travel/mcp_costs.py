"""Connector tools for a group trip's shared costs: read them and the
balances, add or change a cost with its split, delete one, and record a
payment between two members. Receipts are pictures and are added in the app.

Money needs the budget scope, like the user's own bookings and spending.
"""

from decimal import Decimal

from . import costs, group, pots, services, wall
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


def _charged(trip, arguments: dict, amount):
    """(amount, currency) the card was charged, from charged_amount (in
    charged_currency, or the pot's) or from rate (the pot's currency per one
    of the cost's). None when neither is given."""
    paid, rate = arguments.get("charged_amount"), arguments.get("rate")
    if paid is None and rate is None:
        return None
    if not trip.pot:
        raise RpcError(INVALID_PARAMS, "charged_amount and rate are for a shared pot")
    if paid is not None and rate is not None:
        raise RpcError(INVALID_PARAMS, "Give charged_amount or rate, not both")
    code = _text(arguments, "charged_currency") or pots.currency(trip)
    if paid is not None:
        return _run(lambda: costs._amount(paid)), _run(lambda: pots._code(code))
    value = _run(lambda: costs._amount(rate))
    return (amount * value).quantize(pots.CENT), pots.currency(trip)


def _only_for(trip, given, allowed, amount, sharers: dict) -> dict:
    """One entry where part is for one member only: that part is theirs, and
    the rest is split equally between `sharers`. Returns amounts per member."""
    if not isinstance(given, list) or not all(isinstance(x, dict) for x in given):
        raise RpcError(INVALID_PARAMS, "only_for is a list of {who, amount}")
    own: dict = {}
    for part in given:
        member = _member(trip, part.get("who"), "only_for", allowed).pk
        value = _run(lambda part=part: costs._amount(part.get("amount")))
        own[member] = own.get(member, 0) + value
    rest = amount - sum(own.values())
    if rest < 0:
        raise RpcError(INVALID_PARAMS, "only_for adds up to more than the amount")
    out = _run(lambda: costs.split(rest, "equal", sharers)) if rest else {}
    for member, value in own.items():
        out[member] = out.get(member, 0) + value
    return {m: str(v) for m, v in out.items()}


def _save(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    cost = None
    if arguments.get("cost_id") is not None:
        cost = costs.costs(trip).filter(pk=_int(arguments, "cost_id", required=True)).first()
        if cost is None:
            raise RpcError(INVALID_PARAMS, "No such cost on this trip")
    ref = _text(arguments, "external_ref")
    matched = False
    if cost is None and ref:
        # The same reference twice is the same expense: update it, don't add another.
        cost = costs.by_ref(trip, ref)
        matched = cost is not None
    allowed = costs.people(trip)
    if cost is not None:
        known = costs.everyone(trip)
        have = {m.pk for m in allowed}
        allowed += [
            known[pk]
            for pk in {cost.paid_by_id, *(s.member_id for s in cost.shares.all())}
            if pk not in have
        ]
    filled = []  # what was not said and filled in, for the answer
    mode = _text(arguments, "split") or (cost.split if cost else "equal")
    given = arguments.get("parts")
    if given is None and cost is not None and "split" not in arguments:
        parts = {s.member_id: s.weight for s in cost.shares.all()}
    elif not given:
        if mode != "equal":
            raise RpcError(INVALID_PARAMS, "parts is required unless the split is equal")
        parts = {m.pk: None for m in costs.people(trip)}
        if cost is None and not arguments.get("only_for"):
            filled.append("split equally between everyone")
    else:
        if not isinstance(given, list):
            raise RpcError(INVALID_PARAMS, "parts is a list of {who, value}")
        parts = {}
        for part in given:
            if not isinstance(part, dict):
                raise RpcError(INVALID_PARAMS, "parts is a list of {who, value}")
            parts[_member(trip, part.get("who"), "parts", allowed).pk] = part.get("value")

    booking = None
    if arguments.get("booking_id") is not None:
        # A saved booking of the user's: nothing is retyped, and its price then
        # counts in their own budget as their share, not in full.
        booking = _run(lambda: costs.own_booking(user, trip, arguments["booking_id"], cost))
        if cost is None:
            arguments = {**costs.booking_fields(booking), **arguments}
            filled.append("the description, amount, currency, date and category of the booking")

    def pick(key, old):
        return arguments[key] if key in arguments else old

    day = _run(lambda: costs._day(pick("date", cost.date if cost else None)))
    if cost is None and "date" not in arguments:
        filled.append("today's date")
    description = pick("description", cost.description if cost else "")
    currency = pick("currency", cost.currency if cost else "")
    if not currency and cost is None and trip.pot:
        # Not said: what people pay in where the user is staying that day.
        currency, country = pots.currency_on(user, day)
        if currency:
            filled.append(f"{currency}, the currency where you are staying ({country})")
        else:
            last = costs.costs(trip).filter(is_payment=False).first()
            currency = last.currency if last else user.profile.home_currency
            filled.append(
                f"{currency}, as on the last cost" if last else f"{currency}, your home currency"
            )
    category = pick("category", cost.category if cost else "")
    if not category and cost is None:
        category = pots.guess_category(description)
        if category:
            filled.append(f"category {category}, from the words")
    payer = arguments.get("paid_by")
    if not payer and cost is None:
        filled.append("paid by you")
    data = {
        "description": description,
        "amount": pick("amount", cost.amount if cost else None),
        "currency": currency,
        "date": day,
        "category": category,
        "own_category": pick("own_category", cost.own_category if cost else ""),
        "notes": pick("notes", cost.notes if cost else ""),
        "split": mode,
        "parts": parts,
        "paid_by": (
            _member(trip, payer, "paid_by", allowed).pk
            if payer
            else (cost.paid_by_id if cost else _me(user, trip, allowed))
        ),
    }
    if ref:
        data["external_ref"] = ref
    if booking is not None:
        data["booking"] = booking
    amount = _run(lambda: costs._amount(data["amount"]))
    charged = _charged(trip, arguments, amount)
    if charged is not None:
        data["charged"] = charged
    if arguments.get("only_for"):
        if mode != "equal":
            raise RpcError(INVALID_PARAMS, "only_for goes with an equal split of the rest")
        data["parts"] = parts = _only_for(trip, arguments["only_for"], allowed, amount, parts)
        data["split"] = mode = "amount"
    if trip.pot:
        if "label" in arguments:
            data["label"] = _run(lambda: pots.find_label(trip, arguments.get("label")))
        elif cost is None:
            # No label given: the one whose dates hold the day, if any.
            data["label"] = pots.label_for(trip, day)
            if data["label"]:
                filled.append(f"the label “{data['label'].name}”, whose dates hold that day")
    elif arguments.get("label"):
        raise RpcError(INVALID_PARAMS, "label is for a shared pot; a group trip has none")
    names = {m.pk: costs.name(m) for m in allowed}
    # The same checks whether or not anything is saved.
    code = _run(lambda: costs._currency(data["currency"]))
    owed = _run(lambda: costs.split(amount, mode, parts))
    if not str(description or "").strip():
        raise RpcError(INVALID_PARAMS, "description is required: a few words on what it was for")
    same = []
    if cost is None and trip.pot and not arguments.get("confirm_duplicate"):
        known = costs.everyone(trip)
        same = [costs.cost_dict(c, known) for c in costs.duplicates(trip, amount, code, day)]
        if not same and booking is None:
            from .mcp_money import _same_expense

            # Entered elsewhere first: the user's own expenses, another pot, a booking.
            same = _same_expense(
                user, {"actual": amount, "currency": code, "date": day, "booking": None}
            )
    if same:
        return {
            "saved": False,
            **({"dry_run": True} if arguments.get("dry_run") else {}),
            "possible_duplicate": same,
            "note": "Nothing was saved: the same amount and currency is already recorded "
            "within a day of this one, in this pot or elsewhere of the user's (each says "
            "where). Ask the user. If it is the same expense, leave it or change that one "
            "with cost_id; a booking's price goes in the pot with booking_id, so it counts "
            "once; if it is another expense, send this again with confirm_duplicate true.",
        }
    if arguments.get("dry_run"):
        label = data.get("label")
        return {
            "dry_run": True,
            "would": f"{'change' if cost else 'add'} “{data['description']}”",
            "parts": [{"who": names[m], "amount": str(v)} for m, v in owed.items()],
            **({"label": label.name if label else None} if trip.pot else {}),
            **({"filled_in": filled} if filled else {}),
        }
    saved = _run(lambda: costs.save_cost(user, trip, data, cost))
    fresh = costs.costs(trip).get(pk=saved.pk)
    shown = costs.cost_dict(fresh, costs.everyone(trip))
    rate_note = {}
    if trip.pot:
        counted = pots.count(trip, list(costs.costs(trip)))
        value = counted.of(fresh, fresh.amount)
        if value is None:
            rate_note = {
                "no_rate": f"Saved. There is no rate for {fresh.currency}, so it is left out of "
                f"the pot's balance and totals (which say so) until one is known. Ask the "
                f"user what the card was charged (charged_amount, in {counted.currency} "
                "unless charged_currency says otherwise) or for a rate, and send it with "
                "this cost_id. Later costs in this currency then use that rate."
            }
        elif fresh.currency != counted.currency:
            rate_note = {
                "in_pot_currency": f"{value:,.2f} {counted.currency}",
                **({"approximate": True} if fresh.pk in counted.rough else {}),
            }
    line = (
        f"{'Updated' if cost else 'Saved'}: {fresh.description}, {fresh.amount:,.2f} "
        f"{fresh.currency}, {fresh.get_category_display().lower()}, {fresh.date.isoformat()}, "
        f"paid by {shown['paid_by']}, "
        + "; ".join(f"{p['who']} {p['amount']}" for p in shown["parts"])
        + (f", label {fresh.label.name}" if fresh.label_id else "")
        + (f". Filled in: {'; '.join(filled)}" if filled else "")
        + "."
    )
    return {
        "saved": shown,
        "summary": line,
        **rate_note,
        **({"filled_in": filled} if filled else {}),
        **({"updated_by_reference": True} if matched else {}),
        "url": shown["url"],
        **(
            {
                "booking_id": booking.pk,
                "your_budget": "This booking's price now counts in your own budget as your "
                "share of this cost, not in full. Removing the cost from the pot puts the "
                "full price back.",
            }
            if booking is not None
            else {}
        ),
        "note": (
            "Everyone in the pot sees this, and any of them can change or remove it."
            if trip.pot
            else "Everyone on the trip sees this. A receipt photo can be added in the app."
        ),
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
    if not costs.can_change(user, cost):
        _run(lambda: costs.delete_cost(user, cost))  # says why not, deletes nothing
    if arguments.get("dry_run"):
        return {
            "dry_run": True,
            "would": f"remove “{what}” (it can be put back)"
            if trip.pot
            else f"delete “{what}” and its receipts",
        }
    _run(lambda: costs.delete_cost(user, cost))
    if trip.pot:
        return {
            "removed": what,
            "cost_id": cost.pk,
            "note": "It is out of the list, the totals and the balance. restore_group_cost "
            "with this cost_id puts it back.",
        }
    return {"deleted": what, "note": "This can't be undone; add it again if it was a mistake."}


def _restore(user, arguments: dict, channel: str = "mcp") -> dict:
    pot = _pot(user, arguments)
    pk = _int(arguments, "cost_id", required=True)
    if arguments.get("dry_run"):
        gone = costs.removed(pot, 200)
        found = next((c for c in gone if c.pk == pk), None)
        if found is None:
            raise RpcError(INVALID_PARAMS, "No removed cost like that to put back")
        return {"dry_run": True, "would": f"put back “{found.description}”"}
    cost = _run(lambda: costs.restore_cost(user, pot, pk))
    fresh = costs.costs(pot).get(pk=cost.pk)
    return {"restored": costs.cost_dict(fresh, costs.everyone(pot)), "url": _link(pot)}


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
    counted = pots.count(pot, every)
    totals = pots.totals(rows, counted)
    entered = pots.totals(rows)

    def one(by: dict) -> str:
        return str(by.get(counted.currency, Decimal("0.00")))

    def shown(c) -> dict:
        out = costs.cost_dict(c, known)
        value = counted.of(c, c.amount)
        if value is None:
            out["left_out"] = True
        elif c.currency != counted.currency:
            out["in_pot_currency"] = str(value)
            if c.pk in counted.rough:
                out["approximate"] = True
        return out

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
        "currency": counted.currency,
        "spent": one(totals["spent"]),
        "spent_as_entered": _amounts(entered["spent"]),
        "by_label": {k or "(no trip)": one(v) for k, v in totals["by_label"].items()},
        "by_month": {k: one(v) for k, v in totals["by_month"].items()},
        "by_year": {k: one(v) for k, v in totals["by_year"].items()},
        "by_category": {k: one(v) for k, v in totals["by_category"].items()},
        "approximate": bool(counted.rough),
        "left_out": [{**c, "date": c["date"].isoformat()} for c in pots.left_out(counted)],
        "balances": whole["balances"],
        "to_settle": whole["to_settle"],
        "costs": [shown(c) for c in rows],
        "removed": [
            {
                **costs.cost_dict(c, known),
                "removed_by": costs.notify.display_name(c.deleted_by) if c.deleted_by_id else None,
            }
            for c in costs.removed(pot)
        ],
        "changes": [
            {"who": c["who"], "what": c["what"], "when": c["when"].isoformat(timespec="minutes")}
            for c in costs.changes(pot)
        ],
        "hint": "spent and the by_ totals cover the costs shown (start, end and label narrow "
        "them) and never count a payment between members. balances and to_settle are for the "
        "whole pot, whatever is shown: above zero is owed money, below zero owes. Every "
        "total and the balance are in the pot's one currency (currency); each cost keeps "
        "the amount and currency it was entered in. approximate means a cost was counted "
        "at an earlier day's rate. A cost in left_out has no rate and counts in no total "
        "and no balance: say so when you give a figure, and offer to add what the card "
        "was charged.",
    }


def _set_currency(user, arguments: dict, channel: str = "mcp") -> dict:
    pot = _pot(user, arguments)
    code = _run(lambda: pots._code(arguments.get("currency")))
    if not costs.can_add(user, pot):
        _run(lambda: pots.set_currency(user, pot, code))  # says why not
    was = pots.currency(pot)
    if arguments.get("dry_run"):
        return {"dry_run": True, "would": f"count the pot in {code} (now {was})"}
    _run(lambda: pots.set_currency(user, pot, code))
    return {
        "currency": code,
        "was": was,
        "note": "Only what the balance and totals are counted in changed; each cost keeps "
        "the amount and currency it was entered in.",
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
        if target is not None and not wall.same_side(user, target):
            target = None  # as if nobody by that name: the two sides never meet
        people.append((text, target))
    if arguments.get("dry_run"):
        return {
            "dry_run": True,
            "would": f"start the pot “{name}”"
            + (f" and invite {', '.join(t for t, _u in people)}" if people else ""),
        }

    def run():
        pot = pots.create(user, name, _text(arguments, "currency"))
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
        read_only=True,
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
            "parts (if they also paid, nobody owes anything). In a pot an amount and a "
            "few words are enough: the rest is filled in (today, paid by the user, split "
            "equally, the label whose dates match, the currency of the country the user "
            "is staying in that day, a category from the words) and the answer says what "
            "was filled in; tell the user in one line. In a pot any member can change any "
            "cost, and a cost that looks like one already there is not saved until the "
            "user confirms. Each member's own budget (get_budget) counts their share of "
            "a pot's costs once." + ROLES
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
                "own_category": {
                    "type": "string",
                    "description": "A category of their own, such as Coffee; made by using "
                    "it. Everyone in the pot or trip sees it. Empty takes it off.",
                },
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
                "charged_amount": {
                    "type": "number",
                    "description": "In a pot: what the card was charged for a cost in "
                    'another currency ("50 GEL, card charged 18.00"), in the pot\'s '
                    "currency unless charged_currency says otherwise. Used instead of a "
                    "rate; needed only for a currency with no published rate.",
                },
                "charged_currency": {"type": "string"},
                "rate": {
                    "type": "number",
                    "description": "In a pot, instead of charged_amount: the pot's "
                    "currency per one of the cost's currency.",
                },
                "booking_id": {
                    "type": "integer",
                    "description": "In a pot: one of the user's own saved bookings (from "
                    "list_bookings). Its description, price, currency, date and category "
                    "are used, so nothing is retyped; the members see the cost, not the "
                    "booking. The price then counts in the user's own budget as their "
                    "share only.",
                },
                "only_for": {
                    "type": "array",
                    "description": "One receipt, part of it for one person only: who and how "
                    "much of the amount is only theirs. The rest is split equally.",
                    "items": {
                        "type": "object",
                        "properties": {"who": {"type": "string"}, "amount": {"type": "number"}},
                        "required": ["who", "amount"],
                    },
                },
                "external_ref": {
                    "type": "string",
                    "description": "Where it came from, such as an email's message id. The "
                    "same reference again updates that cost instead of adding another.",
                },
                "confirm_duplicate": {
                    "type": "boolean",
                    "description": "In a pot: save although the same amount and currency is "
                    "already there within a day. Only after the user says it is another expense.",
                },
                "dry_run": DRY_RUN,
            },
            ("code",),
        ),
        scope=BUDGET,
        read_only=False,
        run=_save,
        destructive=True,
    ),
    Tool(
        name="delete_group_cost",
        title="Delete a shared cost or payment",
        description=(
            "Delete a cost or a recorded payment from a group trip, with its receipts. "
            "It changes everyone's balance and can't be undone, so confirm first. In a "
            "shared pot any member can remove any cost, and it can be put back with "
            "restore_group_cost." + ROLES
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
        name="set_pot_currency",
        title="Choose the currency a pot is counted in",
        description=(
            "Set the one currency of a shared pot's balance and totals. Nothing stored "
            "on a cost changes. Everyone in the pot sees the new figures, so only when "
            "the user asks."
        ),
        input_schema=_schema(
            {"code": POT, "currency": {"type": "string"}, "dry_run": DRY_RUN},
            ("code", "currency"),
        ),
        scope=BUDGET,
        read_only=False,
        run=_set_currency,
        destructive=True,
    ),
    Tool(
        name="restore_group_cost",
        title="Put back a cost removed from a pot",
        description=(
            "Undo delete_group_cost in a shared pot: the cost or payment comes back as "
            "it was. get_pot lists what was removed, and by whom."
        ),
        input_schema=_schema(
            {"code": POT, "cost_id": {"type": "integer"}, "dry_run": DRY_RUN}, ("code", "cost_id")
        ),
        scope=BUDGET,
        read_only=False,
        run=_restore,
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
        read_only=True,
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
        read_only=True,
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
                "currency": {
                    "type": "string",
                    "description": "The one currency of the pot's balance and totals "
                    "(default: the user's home currency). Each cost keeps its own.",
                },
                "dry_run": DRY_RUN,
            },
            ("name",),
        ),
        scope=BUDGET,
        read_only=False,
        run=_create_pot,
        destructive=True,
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
        destructive=True,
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
        destructive=True,
    ),
]

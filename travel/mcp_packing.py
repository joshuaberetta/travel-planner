"""Connector tools for packing lists: read them, make one, fill and tick it.

The lists are the user's alone, as on the website (travel/packing.py). Vee has
all but deleting: see FOR_VEE."""

from . import packing, switches
from .mcp import DRY_RUN, INVALID_PARAMS, RpcError, Tool, _int, _schema, _text
from .pages import url
from .services import preview

LOGGED = packing.LOGGED
GROUPS = list(packing.Group.values)
MANY = 100
OFF = (
    "Packing lists are switched off in the user's menu, so they won't see it there. "
    "update_settings with menu_packing true turns them on, if the user wants that."
)


def _out(user, head: dict) -> dict:
    out = {k: head[k] for k in ("name", "template", "for", "items", "packed", "url")}
    out = {"id": head["code"], **out}
    if "rows" in head:
        out |= {"items": head["rows"], "packed": f"{head['packed']} of {head['items']}"}
    return out


def _code(arguments: dict) -> str:
    code = _text(arguments, "list")
    if not code:
        raise RpcError(INVALID_PARAMS, "list is required: its id from list_packing_lists")
    return code


def _rows(arguments: dict, key: str) -> list[dict]:
    rows = arguments.get(key) or []
    if not isinstance(rows, list) or len(rows) > MANY or any(not isinstance(r, dict) for r in rows):
        raise RpcError(INVALID_PARAMS, f"{key} is a list of up to {MANY} items")
    return rows


def _ids(arguments: dict, key: str) -> list[int]:
    ids = arguments.get(key) or []
    if not isinstance(ids, list) or any(isinstance(i, bool) or not isinstance(i, int) for i in ids):
        raise RpcError(INVALID_PARAMS, f"{key} is a list of item ids")
    return ids


def _run(user, arguments: dict, change) -> dict:
    """`change` writes and returns the answer; a dry run is rolled back."""
    if arguments.get("dry_run"):
        return {"dry_run": True, **preview(change)}
    from django.db import transaction

    with transaction.atomic():
        out = change()
    note = {} if switches.on(user, "packing") else {"note": OFF}
    return {"dry_run": False, **out, **note}


def _list(user, arguments: dict, channel: str = "mcp") -> dict:
    if arguments.get("list"):
        return {"list": _out(user, packing.full(user, _code(arguments)))}
    trip, stay = _int(arguments, "trip_id"), _int(arguments, "stay_id")
    rows = [
        r
        for r in packing.heads(user)
        if not (trip or stay)
        or (r["for"] and (r["for"]["kind"], r["for"]["id"]) in (("trip", trip), ("stay", stay)))
    ]
    return {"lists": [_out(user, r) for r in rows], "url": url("packing")}


def _save(user, arguments: dict, channel: str = "mcp") -> dict:
    target = {"trip": _int(arguments, "trip_id"), "stay": _int(arguments, "stay_id")}
    name, rows = _text(arguments, "name"), _rows(arguments, "items")
    if arguments.get("list") and (arguments.get("start_from") or "template" in arguments):
        raise RpcError(INVALID_PARAMS, "start_from and template are for a new list only")

    def change():
        if arguments.get("list"):
            code = packing.change(user, _code(arguments), name=name or None, **target).code
        else:
            code = packing.create(
                user,
                name,
                **target,
                start=_text(arguments, "start_from"),
                template=arguments.get("template") is True,
            ).code
        if rows:
            packing.add(user, code, rows)
        return {"list": _out(user, packing.full(user, code))}

    return _run(user, arguments, change)


def _change(user, arguments: dict, channel: str = "mcp") -> dict:
    code = _code(arguments)
    add, update = _rows(arguments, "add"), _rows(arguments, "update")
    tick, untick, gone = (_ids(arguments, k) for k in ("tick", "untick", "remove"))
    if any(isinstance(r.get("id"), bool) or not isinstance(r.get("id"), int) for r in update):
        raise RpcError(INVALID_PARAMS, "each item in update needs its id")
    untick_all = arguments.get("untick_all") is True
    if not (add or update or tick or untick or gone or untick_all):
        raise RpcError(INVALID_PARAMS, "Give add, update, tick, untick, untick_all or remove")

    def change():
        if untick_all:
            packing.untick_all(user, code)
        for ids, packed in ((untick, False), (tick, True)):
            if ids:
                packing.tick(user, code, ids, packed)
        for row in update:
            packing.change_item(user, code, row["id"], row)
        if gone:
            packing.remove(user, code, gone, channel)
        if add:
            packing.add(user, code, add)
        return {"list": _out(user, packing.full(user, code))}

    return _run(user, arguments, change)


def _delete(user, arguments: dict, channel: str = "mcp") -> dict:
    code = _code(arguments)

    def change():
        head = _out(user, packing.heads(user, [packing.get(user, code)])[0])
        packing.delete(user, code, channel)
        return {"deleted": head["name"], "items_lost": head["items"]}

    return _run(user, arguments, change)


LIST = {"type": "string", "description": "The list's id, from list_packing_lists"}
TRIP = {"type": "integer", "description": "For this trip: its id, a group trip's too"}
STAY = {"type": "integer", "description": "For this stay"}
IDS = {"type": "array", "items": {"type": "integer"}}
ITEM = {
    "name": {"type": "string", "description": "One thing, such as Socks"},
    "quantity": {"type": "integer", "description": "How many; leave out when it goes without"},
    "group": {"type": "string", "enum": GROUPS},
}
ITEMS = {"type": "array", "maxItems": MANY, "items": _schema(ITEM, ("name",))}

TOOLS = [
    Tool(
        name="list_packing_lists",
        title="Packing lists",
        description=(
            "The user's packing lists and templates, with how many things are on each and how "
            "many are packed. trip_id or stay_id gives only those for that trip or stay; list "
            "gives one in full, with each item's id, quantity, group and whether it is packed. "
            "Only the user ever sees their lists: not followers, nor people on the same trip."
        ),
        input_schema=_schema({"list": LIST, "trip_id": TRIP, "stay_id": STAY}),
        scope="read",
        run=_list,
        read_only=True,
    ),
    Tool(
        name="save_packing_list",
        title="Make or change a packing list",
        description=(
            "Make a packing list, with its items in the same call, for a trip (trip_id), a stay "
            "(stay_id) or neither. Without a name it takes the trip's or the stay's. start_from "
            "copies another list or template of the user's with nothing ticked, or 'basics' for "
            "a short starter list. template true makes one to start other lists from. With list, "
            "it renames that list, moves it to another trip or stay, and adds the items. Check "
            "list_packing_lists first, so as not to make a second list for the same trip. "
            "dry_run previews."
        ),
        input_schema=_schema(
            {
                "list": {**LIST, "description": "Only to change a list: its id"},
                "name": {"type": "string", "maxLength": 80},
                "trip_id": TRIP,
                "stay_id": STAY,
                "start_from": {"type": "string", "description": "A list's id, or basics"},
                "template": {"type": "boolean"},
                "items": ITEMS,
                "dry_run": DRY_RUN,
            }
        ),
        scope="write",
        run=_save,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="change_packing_items",
        title="Add, tick and change things on a packing list",
        description=(
            "Change what is on one packing list, several things at once: add items, tick or "
            "untick them by id, update an item's name, quantity or group, remove items, or "
            "untick_all for the way home. All of it is done, or nothing when one part can't be. "
            "undo_last_change puts a removed item back, one at a time. Item ids come from "
            "list_packing_lists with list. The answer has the whole list. "
            "dry_run previews."
        ),
        input_schema=_schema(
            {
                "list": LIST,
                "add": ITEMS,
                "tick": IDS,
                "untick": IDS,
                "untick_all": {"type": "boolean"},
                "update": {
                    "type": "array",
                    "maxItems": MANY,
                    "items": _schema({"id": {"type": "integer"}, **ITEM}, ("id",)),
                },
                "remove": IDS,
                "dry_run": DRY_RUN,
            },
            ("list",),
        ),
        scope="write",
        run=_change,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="delete_packing_list",
        title="Delete a packing list",
        description=(
            "Delete a packing list or template with everything on it. Say which "
            "list and how many things are on it, and do it only at the user's word. "
            "undo_last_change puts it back. "
            "dry_run previews."
        ),
        input_schema=_schema({"list": LIST, "dry_run": DRY_RUN}, ("list",)),
        scope="write",
        run=_delete,
        read_only=False,
        destructive=True,
    ),
]

# For the assistant in the app, and only for someone who has packing lists on:
# each question pays for the tools it is given. What it changes here shows no Undo
# under its answer, so it takes nothing off a list and deletes none.
FOR_VEE = {
    "list_packing_lists": (),
    "save_packing_list": ("dry_run",),
    "change_packing_items": ("remove", "dry_run"),
}
VEE_SAYS = " It isn't shown under your answer: say what you did, with the list linked to its url."


def for_vee(tool: Tool) -> dict:
    kept = {k: v for k, v in tool.input_schema["properties"].items() if k not in FOR_VEE[tool.name]}
    about = tool.description.replace(" dry_run previews.", "").replace(" remove items,", "")
    about = about.replace(" undo_last_change puts a removed item back, one at a time.", "")
    return {
        "name": tool.name,
        "description": about if tool.read_only else about + VEE_SAYS,
        "input_schema": {**tool.input_schema, "properties": kept},
    }

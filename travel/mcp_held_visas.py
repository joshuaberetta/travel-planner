"""Connector tools for the visas a traveller holds. They exist only for an app
that was given the "visas" permission, which no app gets by asking: the owner
ticks it on the consent page (travel/plug.py)."""

from django.db import transaction

from . import held_visas, visa_checks
from .mcp import DATE, DRY_RUN, INVALID_PARAMS, RpcError, Tool, _int, _schema, _text
from .pages import url

PRIVATE = (
    "Private to the user, contacts' visas included: never put it in notes, trips, to-dos, "
    "messages, boards or anything others can see. Never ask for or pass a passport, visa or "
    "application number."
)
FIELDS = {
    "area": "area",
    "type": "type",
    "passport": "passport",
    "valid_from": "start",
    "valid_until": "end",
    "entries": "entries",
    "days_per_visit": "days",
    "note": "note",
}


def _open() -> None:
    if not held_visas.readable():
        raise held_visas.HeldVisaError(
            "What is stored can't be read with the server's present key, so nothing is shown and "
            "nothing can be saved. The person who runs the site has to put the right key back."
        )


def _list(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    return {
        "visas": [held_visas.visa_data(user, v) for v in held_visas.record(user)],
        "days_left": [held_visas.days_data(user, row) for row in held_visas.days_left(user)],
        "note": (
            "Worked out from the stays in Vagemo and what the user typed. A last legal day they "
            "entered beats everything else. not_checked means exactly that: never call it fine. "
            "days_not_in_source are visits that were looked up, where the source gives no number "
            "of days; days_a_visit_in_source are those where it does, which is the most one "
            "visit may last and is not counted down here. "
            "Not legal advice: the user must confirm with the official source."
        ),
        "url": url("visas"),
    }


def _check(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    return {
        "trips": visa_checks.as_data(user),
        "note": (
            "Worked out by Vagemo from the passports, the visas held and each country's rules, "
            "for the user and their contacts. not_checked means that nobody has looked it up or "
            "something is missing: never call it fine, and never fill it in from memory. Rules "
            "change: the user must confirm with the official source before applying or going."
        ),
        "url": url("visas"),
    }


def _save(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    given = {ours: arguments[key] for key, ours in FIELDS.items() if key in arguments}
    if arguments.get("person_id") is not None:
        given["person"] = _int(arguments, "person_id")
    for key in ("type", "entries"):
        if key in given and not isinstance(given[key], str):
            raise RpcError(INVALID_PARAMS, f"{key} is a word from its list")
    code = _text(arguments, "code")
    with transaction.atomic():
        data = held_visas.visa_data(user, held_visas.save(user, given, code))
        if arguments.get("dry_run"):
            transaction.set_rollback(True)
            if not code:
                data.pop("code")
            return {"dry_run": True, "visa": data}
    return {"visa": data, "url": url("visas")}


def _remove(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    held = held_visas.get(user, _text(arguments, "code"))
    data = held_visas.visa_data(user, held)
    if not arguments.get("dry_run"):
        held_visas.remove(user, held.code)
    return {"dry_run": bool(arguments.get("dry_run")), "removed": data, "url": url("visas")}


CODE = {"type": "string", "description": "The visa's code, from list_visas"}
TOOLS = [
    Tool(
        name="list_visas",
        title="Visas you hold, and days left",
        description=(
            "The visas and permits the user keeps for themself and their contacts, each with its "
            "state (valid, ending within 60 days, coming, expired), and days_left: for each "
            "traveller, how far their present and coming visits may run, by the day they "
            "entered, by a visa they hold, or by the Schengen rule. Where limit_known is false "
            "nobody knows that their passport may enter without a visa, so there is no last "
            "legal day and none to spare: says tells why. " + PRIVATE
        ),
        input_schema=_schema({}),
        scope=held_visas.SCOPE,
        run=_list,
        read_only=True,
    ),
    Tool(
        name="check_visas",
        title="Visas for trips now and coming",
        description=(
            "For each visit abroad of the user and their contacts that is under way (under_way) "
            "or coming: whether a visa is "
            "not_needed, needed, already held (have), check (nothing found that is needed, but "
            "something such as a new travel authorisation is left open: never say it is fine) or "
            "not_checked, on which passport, what kind "
            "it is, when to apply and by when, how long the passport must be valid, what is wrong "
            "with a visa that doesn't cover it, and the official sources with the day they were "
            "read. " + PRIVATE
        ),
        input_schema=_schema({}),
        scope=held_visas.SCOPE,
        run=_check,
        read_only=True,
    ),
    Tool(
        name="save_visa",
        title="Add or change a visa",
        description=(
            "Add a visa or permit the user holds, or change the one with this code (fields left "
            "out stay as they are). Only what the user reads from the visa itself: never guess a "
            "date, the entries or the days allowed. A new one needs area, valid_from and "
            "valid_until. " + PRIVATE
        ),
        input_schema=_schema(
            {
                "code": CODE,
                "person_id": {"type": "integer", "description": "A contact; default the user"},
                "area": {
                    "type": "string",
                    "description": 'Two-letter country code, or "schengen" for the whole area',
                },
                "type": {"type": "string", "enum": list(held_visas.TYPES)},
                "passport": {
                    "type": ["string", "null"],
                    "description": "Two-letter code of the country whose passport it is in",
                },
                "valid_from": DATE,
                "valid_until": DATE,
                "entries": {"type": "string", "enum": list(held_visas.ENTRIES)},
                "days_per_visit": {
                    "type": ["integer", "null"],
                    "description": "Days allowed for each visit, if the visa says",
                },
                "note": {"type": "string", "maxLength": held_visas.NOTE},
                "dry_run": DRY_RUN,
            }
        ),
        scope=held_visas.SCOPE,
        run=_save,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="remove_visa",
        title="Remove a visa",
        description=(
            "Take one visa out of the user's list for good. Preview with dry_run and ask first."
        ),
        input_schema=_schema({"code": CODE, "dry_run": DRY_RUN}, ("code",)),
        scope=held_visas.SCOPE,
        run=_remove,
        read_only=False,
        destructive=True,
    ),
]

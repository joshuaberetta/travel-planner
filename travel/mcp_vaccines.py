"""Connector tools for the traveller's vaccinations. They exist only for an app
that was given the "vaccinations" permission, which no app gets by asking: the
owner ticks it on the consent page (travel/plug.py)."""

from django.db import transaction

from . import health_consent, vaccine_checks, vaccines
from .mcp import DATE, DRY_RUN, INVALID_PARAMS, RpcError, Tool, _schema, _text
from .pages import url

PRIVATE = (
    "This is health data, private to the user: never put it in notes, trips, to-dos, messages, "
    "boards or anything others can see."
)
FIELDS = ("vaccine", "name", "date", "dose", "of", "note")


def _open() -> None:
    if not vaccines.readable():
        raise vaccines.VaccineError(
            "What is stored can't be read with the server's present key, so nothing is shown and "
            "nothing can be saved. The person who runs the site has to put the right key back."
        )


def _list(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    return {
        "vaccinations": [vaccines.as_data(v) for v in vaccines.record(user)],
        "note": "Not medical advice: a travel clinic says what someone should take, and when.",
        "url": url("vaccines"),
    }


def _check(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    return {
        "trips": vaccine_checks.as_data(user),
        "note": (
            "Worked out by Vagemo from the order of the user's stays, each country's rules and "
            "their own record. looked_up false means nobody has checked that country: never say "
            "nothing is needed. Changing planes is not in the plan, so ask about it where a rule "
            "names it. Requirements change: the user must confirm them with the official source. "
            "Not medical advice: a travel clinic says what someone should take."
        ),
        "url": url("vaccines"),
    }


def _save(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    given = {key: arguments[key] for key in FIELDS if key in arguments}
    if "valid_until_or_next_due" in arguments:
        given["until"] = arguments["valid_until_or_next_due"] or ""
    if "has_certificate" in arguments:
        if not isinstance(arguments["has_certificate"], bool):
            raise RpcError(INVALID_PARAMS, "has_certificate is true or false")
        given["certificate"] = arguments["has_certificate"]
    code = _text(arguments, "code")
    if not code:
        health_consent.by_the_person(user, health_consent.VACCINATIONS)
    for key in ("dose", "of", "note"):  # null clears them
        if key in given and given[key] is None:
            given[key] = ""
    with transaction.atomic():
        data = vaccines.dose_data(vaccines.save(user, given, code))
        if arguments.get("dry_run"):
            transaction.set_rollback(True)
            if not code:
                data.pop("code")
            return {"dry_run": True, "dose": data}
    return {"dose": data, "url": url("vaccines")}


def _remove(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    dose = vaccines.get(user, _text(arguments, "code"))
    if not arguments.get("dry_run"):
        vaccines.remove(user, dose.code)
    return {
        "dry_run": bool(arguments.get("dry_run")),
        "removed": vaccines.dose_data(dose),
        "url": url("vaccines"),
    }


CODE = {"type": "string", "description": "The dose's code, from list_vaccinations"}
TOOLS = [
    Tool(
        name="list_vaccinations",
        title="Your vaccinations",
        description=(
            "The user's own record of travel vaccinations: each vaccine once, with its doses "
            "(newest first) and where it stands: due, soon (within 60 days), unfinished (doses "
            "still to come), ok, or no_end. " + PRIVATE
        ),
        input_schema=_schema({}),
        scope=vaccines.SCOPE,
        run=_list,
        read_only=True,
    ),
    Tool(
        name="check_vaccinations",
        title="Vaccinations for coming trips",
        description=(
            "For each trip abroad that is under way (under_way) or coming: the vaccines the "
            "country requires for entry and, apart from those, the ones only recommended, with "
            "sources and the day they were checked; "
            "whether a requirement applies on the user's route; and how the user's own record "
            "stands: covered, missing (a dose is still to come, or was given too late), "
            "runs_out, or not_listed. Where looked_up is false nothing is known: "
            "nothing_found_on is the day research looked and found no official source, "
            "lookup_failed_on the day a look-up broke off (research tries again). When "
            "list_may_be_incomplete is true, say that the source may recommend more. also_advised "
            "is what the source advises beside vaccines, such as malaria tablets. No list is the "
            "last word: always say that a travel clinic may advise others. " + PRIVATE
        ),
        input_schema=_schema({}),
        scope=vaccines.SCOPE,
        run=_check,
        read_only=True,
    ),
    Tool(
        name="save_vaccination",
        title="Add or change a dose",
        description=(
            "Add one dose to the user's record, or change the one with this code (fields left out "
            "stay as they are). Only what the user reads from their card or was told by a clinic: "
            "never work out or guess a date for the next dose, and leave it out if they don't "
            "have one. Never pass a certificate or ID number. The first dose is stored only once "
            "the user has agreed on the site to health data being kept: if that is missing, the "
            "answer says where they do it. " + PRIVATE
        ),
        input_schema=_schema(
            {
                "code": CODE,
                "vaccine": {"type": "string", "enum": [*vaccines.VACCINES, vaccines.OTHER]},
                "name": {
                    "type": "string",
                    "maxLength": 80,
                    "description": "Which vaccine, when vaccine is other",
                },
                "date": {**DATE, "description": "The day it was given"},
                "dose": {"type": ["integer", "null"], "description": "Which dose: 2 of 3 is 2"},
                "of": {"type": ["integer", "null"], "description": "Out of how many: 3"},
                "valid_until_or_next_due": {
                    "type": ["string", "null"],
                    "format": "date",
                    "description": "From their card or clinic. Null clears it",
                },
                "has_certificate": {"type": "boolean"},
                "note": {"type": "string", "maxLength": 300},
                "dry_run": DRY_RUN,
            }
        ),
        scope=vaccines.SCOPE,
        run=_save,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="remove_vaccination",
        title="Remove a dose",
        description=(
            "Take one dose out of the user's record for good. Preview with dry_run and ask first."
        ),
        input_schema=_schema({"code": CODE, "dry_run": DRY_RUN}, ("code",)),
        scope=vaccines.SCOPE,
        run=_remove,
        read_only=False,
        destructive=True,
    ),
]

"""Connector tools for stay limits: the last legal day each traveller typed
in from their stamp or visa, and where each stands. Private to the user."""

from . import visa
from .mcp import DRY_RUN, INVALID_PARAMS, RpcError, Tool, _date, _int, _schema, _text
from .models import Stay, StayPermit
from .pages import url
from .services import ServiceError, preview


def _list(user, arguments: dict, channel: str = "mcp") -> dict:
    rows = [visa.as_dict(user, pos) for pos in visa.positions(user)]
    person = _int(arguments, "person_id")
    if person is not None:
        rows = [r for r in rows if r["person_id"] == person]
    profile = user.profile
    return {
        "stay_limits": rows,
        "your_details": {
            "nationalities": profile.nationality_codes,
            "passport_expiry_known": profile.passport_dates_known,
        },
        "note": (
            "status not_checked means nobody has checked: never tell the user a stay is "
            "fine. last_legal_day is what the user typed from their stamp or visa and beats "
            "any general rule. A general_rule count covers only the stays in Vagemo; the "
            "user must confirm it with the official source."
        ),
    }


def _save(user, arguments: dict, channel: str = "mcp") -> dict:
    stay = Stay.objects.filter(pk=_int(arguments, "stay_id", required=True)).first()
    if "last_legal_day" not in arguments:
        raise RpcError(INVALID_PARAMS, "last_legal_day is required (null clears it)")
    day = _date(arguments, "last_legal_day")

    def change():
        try:
            if stay is None:
                raise visa.VisaError("No stay of yours with that id.")
            who = visa.traveller(user, _int(arguments, "person_id"))
            visa.save_permit(
                user, stay, who, day, _text(arguments, "basis"), _text(arguments, "note")
            )
            found = [p for p in visa.for_stay(user, stay) if p["person"].pk == who.pk]
        except visa.VisaError as exc:
            raise ServiceError(str(exc), {"__all__": [str(exc)]}) from exc
        return {
            "stay_limit": visa.as_dict(user, found[0]) if found else None,
            "url": url("stay_detail", stay.code),
        }

    if arguments.get("dry_run"):
        return {"dry_run": True, **preview(change)}
    return {"dry_run": False, **change()}


TOOLS = [
    Tool(
        name="list_stay_limits",
        title="Stay limits and last legal days",
        description=(
            "How long the user, and each contact travelling with them, may stay on current "
            "and coming visits abroad: the last legal day they entered, days left, booked "
            "travel out, or a rolling count under a general rule where Vagemo holds one "
            "(Schengen 90 days in any 180). status not_checked means exactly that: never "
            "describe it as fine. Private: not shown to followers or on shared pages."
        ),
        input_schema=_schema({"person_id": {"type": "integer"}}),
        scope="read",
        run=_list,
        read_only=True,
    ),
    Tool(
        name="save_stay_limit",
        title="Set a last legal day",
        description=(
            "Record the last legal day for a visit, exactly as the user read it from their "
            "passport stamp or visa: never work it out or guess it. It covers the whole "
            "visit the stay is in and beats any general rule. A later day is an extension "
            "and starts the reminders again; null clears it. person_id is a contact on the "
            "stay (default: the user). Never ask for or pass a passport or visa number."
        ),
        input_schema=_schema(
            {
                "stay_id": {"type": "integer"},
                "last_legal_day": {
                    "type": ["string", "null"],
                    "format": "date",
                    "description": "YYYY-MM-DD, or null to clear",
                },
                "person_id": {"type": "integer", "description": "A contact; default the user"},
                "basis": {"type": "string", "enum": list(StayPermit.Basis.values)},
                "note": {"type": "string", "maxLength": 120, "description": "Words only"},
                "dry_run": DRY_RUN,
            },
            required=["stay_id", "last_legal_day"],
        ),
        scope="write",
        read_only=False,
        run=_save,
        destructive=True,
    ),
]

"""Connector tools for people, the user's own details, and plan checks.

So an assistant can do what the web app does without it: list who is on the
timeline, add a contact without an account (to mark them as travelling with
you), keep the user's name and travel details current (the to-do list needs
them), and find duplicate or clashing stays.
"""

from django.db import transaction

from . import access, plan_checks
from .forms import TravelDetailsForm
from .mcp import DATE, DRY_RUN, INVALID_PARAMS, WINDOW, RpcError, Tool, _schema, _text, _window
from .models import Person
from .services import ServiceError, preview
from .views_people import ContactForm, _next_colour


def _person_row(user, p) -> dict:
    if p.user_id == user.pk:
        kind = "you"
    elif p.owner_id == user.pk:
        kind = "contact"
    else:
        kind = "followed"
    row = {"id": p.pk, "name": p.name, "kind": kind}
    if kind == "contact" and p.notes:
        row["notes"] = p.notes
    return row


def _list_people(user, arguments: dict, channel: str = "mcp") -> dict:
    people = access.visible_people(user).order_by("name")
    return {
        "people": [_person_row(user, p) for p in people],
        "hint": (
            "Use these ids as companion_ids on plan_stay, or person_id to plan "
            "for a contact. 'contact' means no account: only you see them."
        ),
    }


def _errors(form) -> dict:
    return {k: [str(m) for m in v] for k, v in form.errors.items()}


def _add_contact(user, arguments: dict, channel: str = "mcp") -> dict:
    name = _text(arguments, "name")
    if not name:
        raise RpcError(INVALID_PARAMS, "name is required")
    same = access.visible_people(user).filter(name__iexact=name).first()
    if same is not None:
        return {
            "action": "unchanged",
            "person": _person_row(user, same),
            "note": "Someone with this name is already on your timeline; use their id.",
        }
    form = ContactForm(
        {
            "name": name,
            "colour": _text(arguments, "colour") or _next_colour(user),
            "notes": _text(arguments, "notes"),
        }
    )
    if not form.is_valid():
        raise ServiceError("Contact not saved", _errors(form))

    def run(dry):
        contact = form.save(commit=False)
        contact.owner = user
        contact.save()
        return {
            "dry_run": dry,
            "action": "create",
            "person": {"id": None if dry else contact.pk, "name": contact.name, "kind": "contact"},
        }

    if arguments.get("dry_run"):
        return preview(lambda: run(True))
    with transaction.atomic():
        return run(False)


DETAIL_FIELDS = ("nationalities", "passport_expiry", "home_airports", "interests", "travel_style")


def _my_details(user) -> dict:
    p = user.profile
    return {
        "name": user.person.name,
        "username": user.get_username(),
        "nationalities": p.nationality_codes,
        "passport_expiry": p.passport_expiry.isoformat() if p.passport_expiry else None,
        "home_airports": p.home_airports,
        "interests": p.interests,
        "travel_style": p.travel_style,
    }


def _update_my_details(user, arguments: dict, channel: str = "mcp") -> dict:
    profile, person = user.profile, user.person
    form_fields = TravelDetailsForm.Meta.fields
    data = {f: getattr(profile, f) for f in form_fields}
    data["passport_expiry"] = profile.passport_expiry.isoformat() if profile.passport_expiry else ""
    given = {k: arguments[k] for k in DETAIL_FIELDS if arguments.get(k) is not None}
    if isinstance(given.get("nationalities"), list):
        given["nationalities"] = ", ".join(given["nationalities"])
    data |= given
    name = _text(arguments, "name")
    if not given and not name:
        raise RpcError(INVALID_PARAMS, "Nothing to change: give at least one field")
    form = TravelDetailsForm(data, instance=profile)
    if not form.is_valid():
        raise ServiceError("Details not saved", _errors(form))
    before = _my_details(user)

    def run(dry):
        form.save()
        if name:
            person.name = name[: Person._meta.get_field("name").max_length]
            person.save(update_fields=["name"])
        after = _my_details(user)
        changes = {k: [before[k], after[k]] for k in after if before[k] != after[k]}
        return {"dry_run": dry, "details": after, "changes": changes}

    if arguments.get("dry_run"):
        return preview(lambda: run(True))
    with transaction.atomic():
        return run(False)


def _check_plan(user, arguments: dict, channel: str = "mcp") -> dict:
    start, end = _window(arguments)
    person_id = arguments.get("person_id")
    people = access.editable_people(user)
    if person_id is not None:
        people = people.filter(pk=person_id)
        if not people.exists():
            raise RpcError(INVALID_PARAMS, "person_id must be you or one of your contacts")
    found = []
    for person in people:
        for issue in plan_checks.issues(person, start, end):
            found.append({"person": {"id": person.pk, "name": person.name}, **issue})
    return {
        "issues": found,
        "rules": (
            "possible_duplicate: same person, overlapping nights, same place (within "
            f"{plan_checks.DUPLICATE_KM} km). clash: overlapping nights in different "
            f"places, except a short trip inside a base of {plan_checks.BASE_NIGHTS}+ nights. "
            "Sharing only a travel day is fine."
        ),
    }


TOOLS = [
    Tool(
        name="list_people",
        title="People on your timeline",
        description=(
            "You, your contacts (people without an account whom you track) and "
            "people you follow, with ids for companion_ids and person_id."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_list_people,
    ),
    Tool(
        name="add_contact",
        title="Add a contact",
        description=(
            "Add someone without an account (a partner, a friend) so stays can "
            "list them as companions (companion_ids) or be planned for them "
            "(person_id), e.g. plans they told you about. Only you see them; "
            "their stays count in list_overlaps. If the name is already on your "
            "timeline, returns that person instead. dry_run previews."
        ),
        input_schema=_schema(
            {
                "name": {"type": "string"},
                "notes": {"type": "string", "description": "Private to you"},
                "colour": {"type": "string", "description": "e.g. #2563eb; default picked"},
                "dry_run": DRY_RUN,
            },
            ("name",),
        ),
        scope="write",
        run=_add_contact,
        read_only=False,
        idempotent=True,
    ),
    Tool(
        name="get_my_details",
        title="Your name and travel details",
        description=(
            "The user's display name and private travel details (nationalities, "
            "passport expiry, home airports, interests, travel style). The to-do "
            "list's entry and passport checks need nationalities and passport expiry."
        ),
        input_schema=_schema({}),
        scope="read",
        run=lambda user, arguments, channel="mcp": {"details": _my_details(user)},
    ),
    Tool(
        name="update_my_details",
        title="Change your name or travel details",
        description=(
            "Change the user's display name or travel details; fields left out "
            "stay as they are. Only with what the user told you: never guess a "
            "nationality or passport date. Never a passport number. dry_run previews."
        ),
        input_schema=_schema(
            {
                "name": {"type": "string", "description": "Shown to people who follow you"},
                "nationalities": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Two-letter country codes, e.g. ['ZA', 'GB']",
                },
                "passport_expiry": {**DATE, "description": "YYYY-MM-DD"},
                "home_airports": {"type": "string", "description": "e.g. 'CPT, LIS'"},
                "interests": {"type": "string"},
                "travel_style": {"type": "string"},
                "dry_run": DRY_RUN,
            }
        ),
        scope="write",
        run=_update_my_details,
        read_only=False,
        idempotent=True,
    ),
    Tool(
        name="check_plan",
        title="Duplicates and clashes in your plan",
        description=(
            "Stays of yours (or your contacts') that look like the same stay "
            "twice, or that overlap in different places. Run it after adding "
            "several stays or importing a plan, and before filling gaps. Fix "
            "with update_item or delete_item, after asking the user."
        ),
        input_schema=_schema({**WINDOW, "person_id": {"type": "integer"}}),
        scope="read",
        run=_check_plan,
    ),
]

"""Connector tools for people, the user's own details, and plan checks.

So an assistant can do what the web app does without it: list who is on the
timeline, add a contact without an account (to mark them as travelling with
you), keep the user's name and travel details current (the to-do list needs
them), and find duplicate or clashing stays.
"""

from dataclasses import asdict

from django.db import transaction
from django.urls import reverse

from . import access, contacts, following, group, invites, plan_checks, present, stayprefs
from .forms import TravelDetailsForm
from .geocoding import get_or_create_place
from .mcp import (
    DATE,
    DRY_RUN,
    INVALID_PARAMS,
    PLACE_HINTS,
    WINDOW,
    RpcError,
    Tool,
    _int,
    _place_or_error,
    _schema,
    _text,
    _window,
)
from .models import Follow, FollowLevel, Invite, KnownPerson, KnownPlace, Person
from .services import NotFound, ServiceError, preview
from .views_people import ContactForm, _next_colour


def _person_row(user, p, known=None) -> dict:
    if p.user_id == user.pk:
        kind = "you"
    elif p.owner_id == user.pk:
        kind = "contact"
    else:
        kind = "followed"
    row = {"id": p.pk, "name": p.name, "kind": kind}
    if kind != "you":  # the user's own page on them: nobody else can open it
        row["url"] = reverse("travel:person_detail", args=[p.code])
    if kind == "contact" and p.notes:
        row["notes"] = p.notes
    if kind == "contact":  # the user's own note of it: never anyone else's to see
        row["nationalities"] = p.nationality_codes
    if kind == "contact" and p.linked_user_id:
        # The user's private record of someone with an account. That person
        # is never shown it; their own entries come under their own id.
        row["linked_account"] = {
            "person_id": p.linked_user.person.pk,
            "name": p.linked_user.person.name,
            "plans_copied": contacts.offered(p),
            "plans_not_copied_yet": sum(map(len, contacts.to_offer(p))),
        }
    if kind == "followed":
        record = Person.objects.filter(owner=user, linked_user_id=p.user_id).first()
        if record:  # what they told the user goes there, not here
            row["private_record"] = {"contact_id": record.pk, "name": record.name}
    if known and p.pk in known:  # the user's private notes on them
        row |= known[p.pk]
    return row


def _list_people(user, arguments: dict, channel: str = "mcp") -> dict:
    from . import mcp_bases

    people = list(access.visible_people(user).order_by("name"))
    known = mcp_bases.about(user, people)
    return {
        "people": [_person_row(user, p, known) for p in people],
        "hint": (
            "Use these ids as companion_ids on plan_stay, or person_id to plan "
            "for a contact. 'contact' means no account: only you see them. bases is "
            "where the user noted they live (save_home_base); their travel is in stays."
        ),
    }


def _errors(form) -> dict:
    return {k: [str(m) for m in v] for k, v in form.errors.items()}


def _codes(arguments: dict) -> str:
    """nationalities as the form wants them: a list or text of two-letter codes."""
    given = arguments.get("nationalities") or ""
    return ", ".join(str(c) for c in given) if isinstance(given, list) else str(given)


def _add_contact(user, arguments: dict, channel: str = "mcp") -> dict:
    name = _text(arguments, "name")
    if not name:
        raise RpcError(INVALID_PARAMS, "name is required")
    target = None
    if arguments.get("link_to_person_id"):
        target = Person.objects.filter(pk=_int(arguments, "link_to_person_id")).first()
        if target is None or target.user_id not in access.followed_levels(user):
            raise RpcError(INVALID_PARAMS, "link_to_person_id must be someone the user follows")
        record = Person.objects.filter(owner=user, linked_user_id=target.user_id).first()
        if record is not None:
            return {
                "action": "unchanged",
                "person": _person_row(user, record),
                "note": "The user already keeps a private record of them; use its id.",
            }
    same = None if target else access.visible_people(user).filter(name__iexact=name).first()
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
            "nationalities": _codes(arguments),
        }
    )
    if not form.is_valid():
        raise ServiceError("Contact not saved", _errors(form))

    based = _text(arguments, "based_in")
    place = _place_or_error(based, arguments) if based else None

    def run(dry):
        contact = form.save(commit=False)
        contact.owner = user
        contact.linked_user = target.user if target else None
        contact.save()
        out = {
            "dry_run": dry,
            "action": "create",
            "person": {"id": None if dry else contact.pk, "name": contact.name, "kind": "contact"},
        }
        if not dry:
            out["person"]["url"] = reverse("travel:person_detail", args=[contact.code])
        if target:
            out["person"]["linked_account"] = {"person_id": target.pk, "name": target.name}
        if place is not None:
            record = KnownPerson.objects.create(owner=user, person=contact)
            kp = KnownPlace.objects.create(known=record, place=get_or_create_place(asdict(place)))
            out["person"]["bases"] = [
                {"base_id": None if dry else kp.pk, "place": present.place_label(kp.place)}
            ]
        return out

    if arguments.get("dry_run"):
        return preview(lambda: run(True))
    with transaction.atomic():
        return run(False)


# --- Who follows whom -----------------------------------------------------------


LEVELS = {
    FollowLevel.BUSY: "only that the user is away, not where",
    FollowLevel.LOCATION: "city and dates",
    FollowLevel.DETAILS: "also titles, events and who they are with",
    FollowLevel.FULL: "also notes and bookings, never costs",
}


def _who(u) -> dict:
    return {"name": u.person.name, "username": u.get_username()}


def _list_follows(user, arguments: dict, channel: str = "mcp") -> dict:
    theirs = Follow.objects.filter(followed=user).select_related("follower__person")
    mine = Follow.objects.filter(follower=user, asks=None).select_related("followed__person")
    asked = Follow.Status.REQUESTED
    return {
        "requests_waiting": [
            {"follow_id": f.pk, **_who(f.follower)} for f in theirs if f.status == asked
        ],
        "followers": [
            {"follow_id": f.pk, **_who(f.follower), "sees": f.level}
            for f in theirs
            if f.status != asked
        ],
        "you_follow": [
            {
                "follow_id": f.pk,
                **_who(f.followed),
                "status": "waiting for their answer" if f.status == asked else "approved",
            }
            for f in mine
        ],
        # In the user's own words. Whether they reached anyone isn't known.
        "you_asked_to_follow": [
            {"request_id": a.pk, "asked_for": a.typed} for a in following.waiting(user)
        ],
        "invites_sent": [
            {"email": i.email}
            for i in invites.pending(
                Invite.objects.filter(inviter=user, asks=None, subscriber=None)
            )
        ],
        "blocked": [_who(u) for u in group.blocked_people(user)],
        "levels": {str(k): v for k, v in LEVELS.items()},
        "hint": (
            "set_follower_access approves a request or changes what a follower sees; "
            "remove_follow declines, removes a follower, or unfollows; block_person blocks someone."
        ),
    }


def _follow_someone(user, arguments: dict, channel: str = "mcp") -> dict:
    who = _text(arguments, "who").lstrip("@")
    if not who:
        raise RpcError(INVALID_PARAMS, "who is required: a username or an email address")
    dry_run = bool(arguments.get("dry_run"))
    try:
        following.ask(user, who, dry_run=dry_run)
    except following.CantFollow as exc:
        if exc.reason == exc.YOURSELF:
            raise RpcError(INVALID_PARAMS, "That's the user's own account") from None
        if exc.reason == exc.LIMIT:
            raise ServiceError(
                "The free plan follows a limited number of people.",
                {"__all__": ["Following more people is part of Plus."]},
            ) from None
        raise ServiceError(
            "Not asked", {"who": [f"{who!r} is not a username or an email address."]}
        ) from None
    if dry_run:
        return {"dry_run": True, "would": f"Ask to follow {who}, by email in the user's name."}
    # Same answer whether or not the account exists, as in the web app, so this
    # can't be used to find out who is on here.
    return {
        "saved": "asked",
        "who": who,
        "note": (
            "If they have an account they've been sent the request, and they choose "
            "what the user sees. An email address with no account gets an invite, "
            "where invites are on. Nothing shows until they approve."
        ),
    }


def _follow(find, user, arguments, missing: str) -> Follow:
    try:
        return find(user, _int(arguments, "follow_id", required=True))
    except NotFound:
        raise RpcError(INVALID_PARAMS, f"{missing} (see list_follows)") from None


def _set_access(user, arguments: dict, channel: str = "mcp") -> dict:
    follow = _follow(following.follower, user, arguments, "No follower with that follow_id")
    level = _text(arguments, "level")
    if level not in FollowLevel.values:
        raise RpcError(INVALID_PARAMS, f"level must be one of {', '.join(FollowLevel.values)}")
    name = follow.follower.person.name
    new = follow.status == Follow.Status.REQUESTED
    if arguments.get("dry_run"):
        verb = "Approve" if new else "Change what"
        return {"dry_run": True, "would": f"{verb} {name}: they see {LEVELS[level]}."}
    if new:
        following.approve(user, follow.pk, level)
    else:
        following.set_level(user, follow.pk, level)
    return {
        "saved": "approved" if new else "level",
        "follower": name,
        "sees": level,
        "meaning": LEVELS[level],
    }


def _remove_follow(user, arguments: dict, channel: str = "mcp") -> dict:
    if arguments.get("request_id") is not None:
        pk = _int(arguments, "request_id", required=True)
        ask = following.waiting(user).filter(pk=pk).first()
        if ask is None:
            raise RpcError(INVALID_PARAMS, "No request with that request_id (see list_follows)")
        if arguments.get("dry_run"):
            return {"dry_run": True, "would": f"Take back the request to {ask.typed}."}
        following.cancel(user, ask.pk)
        return {"saved": "cancelled", "asked_for": ask.typed}
    follow = _follow(following.between, user, arguments, "No follow with that follow_id")
    theirs = follow.followed_id == user.pk
    other = (follow.follower if theirs else follow.followed).person.name
    if theirs:
        would = f"Stop {other} seeing the user's plans. No email is sent."
    else:
        would = f"Stop following {other}. No email is sent."
    if arguments.get("dry_run"):
        return {"dry_run": True, "would": would}
    following.end(user, follow.pk)
    return {"saved": "removed", "who": other, "was": "a follower" if theirs else "followed"}


def _block_person(user, arguments: dict, channel: str = "mcp") -> dict:
    who = _text(arguments, "username").lstrip("@")
    if arguments.get("unblock"):
        other = group.blocked_people(user).filter(username__iexact=who).first() if who else None
        if other is None:
            raise RpcError(INVALID_PARAMS, "Nobody blocked with that username (see list_follows)")
        name = other.person.name
        if arguments.get("dry_run"):
            return {"dry_run": True, "would": f"Unblock {name}. No follow comes back."}
        group.unblock(user, other)
        return {"saved": "unblocked", "who": name}
    follow = _follow(following.between, user, arguments, "No follow with that follow_id")
    other = follow.follower if follow.followed_id == user.pk else follow.followed
    name = other.person.name
    would = (
        f"Block {name}: they stop seeing the user's plans and the user stops seeing theirs. "
        "The user won't see what they write on any trip, and they can't follow or invite the "
        "user. Invitations to a group trip or pot still open between them are withdrawn. They "
        "aren't told."
    )
    if group.together(user, other):
        would += (
            " Both stay on the trips they share, and what is on them is still seen by "
            "everyone there."
        )
    if arguments.get("dry_run"):
        return {"dry_run": True, "would": would}
    group.block(user, other)
    return {"saved": "blocked", "who": name, "username": other.get_username()}


def _update_contact(user, arguments: dict, channel: str = "mcp") -> dict:
    pk = _int(arguments, "id", required=True)
    contact = Person.objects.filter(owner=user, left=False, pk=pk).first()
    if contact is None:
        raise RpcError(INVALID_PARAMS, "No contact of yours with that id (see list_people)")
    if arguments.get("delete"):
        stays, events = contact.stays.count(), contact.events.count()
        if arguments.get("dry_run"):
            return {
                "dry_run": True,
                "would": f"Delete {contact.name}, with their {stays} stay(s) and "
                f"{events} event(s). This can't be undone.",
            }
        name = contact.name
        from . import mcp_bases  # here, so the two modules never import each other at load

        mcp_bases.log_contact_deleted(user, channel, contact)
        contact.delete()
        return {"action": "delete", "name": name, "stays_deleted": stays, "events_deleted": events}
    linking = [k for k in ("link_to_person_id", "unlink", "give_plans_copy") if arguments.get(k)]
    if linking:
        return _link(user, contact, arguments, linking)
    data = {
        "name": contact.name,
        "colour": contact.colour,
        "notes": contact.notes,
        "nationalities": contact.nationalities,
    }
    given = {k: _text(arguments, k) for k in data if k in arguments and k != "nationalities"}
    if "nationalities" in arguments:
        given["nationalities"] = _codes(arguments)
    if not given:
        raise RpcError(
            INVALID_PARAMS,
            "Give a name, notes, colour or nationalities to change, a link to make, or delete",
        )
    form = ContactForm(data | given, instance=contact)
    if not form.is_valid():
        raise ServiceError("Contact not saved", _errors(form))

    def run(dry):
        saved = form.save()
        return {"dry_run": dry, "action": "update", "person": _person_row(user, saved)}

    if arguments.get("dry_run"):
        return preview(lambda: run(True))
    with transaction.atomic():
        return run(False)


def _plans_with(contact) -> dict:
    """The user's coming stays and events with this contact on them that their
    account doesn't see yet, and what it would see."""
    stays, events = contacts.naming(contact)
    follow = contacts.follow_of(contact)
    private = [
        {
            "kind": kind,
            "id": item.pk,
            "title": str(item),
            "start": item.start_date.isoformat(),
            "end": item.end_date.isoformat(),
        }
        for kind, items in (("stay", stays), ("event", events))
        for item in items
        if contacts.unshown(contact, item)
    ]
    if not private:
        hint = "No private plans name them: nothing to offer."
    else:
        hint = (
            "They don't see these. Offer to share them: for each one the user agrees to, "
            "update_item with visibility 'people' shows it to the people on it only, at the "
            "level each has (set_follower_access changes that)."
        )
        if follow is None:
            hint += " They don't follow the user yet, so until then they would see nothing."
    return {"still_private": private, "their_level": follow.level if follow else None, "hint": hint}


def _link(user, contact, arguments, linking) -> dict:
    """Link a contact to an account, unlink it, or give the account a copy of
    the plans kept on it. One at a time."""
    if len(linking) > 1:
        raise RpcError(INVALID_PARAMS, "One of link_to_person_id, unlink, give_plans_copy")

    def run(dry):
        if linking == ["link_to_person_id"]:
            person = Person.objects.filter(pk=_int(arguments, "link_to_person_id")).first()
            if person is None:
                raise contacts.LinkError("No such person (see list_people)")
            opens = contacts.opens_to(contact, person)
            contacts.link_to_followed(contact, person)
            # Those set to "only the people on it" open with the link itself.
            done = {
                "action": "link",
                "plans_open_straight_away": opens,
                "plans_with_them": _plans_with(contact),
            }
        elif linking == ["unlink"]:
            contacts.unlink(contact)
            done = {"action": "unlink"}
        else:
            done = {"action": "give_plans_copy", "plans_copied": contacts.share_plans(contact)}
        return {"dry_run": dry, **done, "person": _person_row(user, contact)}

    try:
        if arguments.get("dry_run"):
            return preview(lambda: run(True))
        with transaction.atomic():
            return run(False)
    except contacts.LinkError as exc:
        raise ServiceError(str(exc)) from exc


NATIONALITIES = {
    "type": "array",
    "items": {"type": "string"},
    "description": (
        "Two-letter country codes of their passports, for the stay-limit checks. Only the "
        "user sees it. Never a passport number"
    ),
}
DETAIL_FIELDS = ("nationalities", "passport_expiry", "home_airports", "interests", "travel_style")


def _my_details(user) -> dict:
    p = user.profile
    return {
        "name": user.person.name,
        "username": user.get_username(),
        "nationalities": p.nationality_codes,
        "passport_expiry": p.passport_expiry.isoformat() if p.passport_expiry else None,
        "passports": [
            {"country": c, "expires": d.isoformat() if d else None} for c, d in p.passports()
        ],
        "home_airports": p.home_airports,
        "interests": p.interests,
        "travel_style": p.travel_style,
        # For any place to stay being looked for or booked: must_check before one
        # is chosen, ask_for when booking. Private to the user.
        "places_to_stay": {**stayprefs.prefs(user), "request_text": stayprefs.request_text(user)},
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
    each = arguments.get("passport_expiries")
    if each is not None:
        if not isinstance(each, dict):
            raise RpcError(INVALID_PARAMS, "passport_expiries is an object: {'IT': '2030-01-31'}")
        for code, day in each.items():
            data[f"expiry_{str(code).strip().upper()}"] = str(day or "")
        given["passport_expiries"] = each
    name = _text(arguments, "name")
    stays = {k: arguments[k] for k in ("stay_must_check", "stay_ask_for") if k in arguments}
    stays = {k: v for k, v in stays.items() if v is not None}
    if not given and not name and not stays:
        raise RpcError(INVALID_PARAMS, "Nothing to change: give at least one field")
    # Before the form: checking it writes the new values onto the profile in memory.
    before = _my_details(user)
    form = TravelDetailsForm(data, instance=profile)
    if not form.is_valid():
        raise ServiceError("Details not saved", _errors(form))

    def run(dry):
        form.save()
        if stays:
            stayprefs.replace(user, stays.get("stay_must_check"), stays.get("stay_ask_for"))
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
            "You, your contacts (people you track yourself) and people you follow, with ids "
            "for companion_ids and person_id, and the user's private notes on each: where "
            "they are based, how to reach them. A contact with linked_account is the "
            "user's private record of someone who has an account; that followed person's "
            "row names it as private_record. What they entered themselves is under their "
            "own id; what they told the user, and the user's own notes, are on the "
            "contact, and are never shown to them or copied to them unless the user asks."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_list_people,
        read_only=True,
    ),
    Tool(
        name="add_contact",
        title="Add a contact",
        description=(
            "Add someone the user tracks themselves (a partner, a friend) so stays can "
            "list them as companions (companion_ids) or be planned for them "
            "(person_id), e.g. plans they told you about. Only you see them; "
            "their stays count in list_overlaps. If the name is already on your "
            "timeline, returns that person instead. To keep a private record of someone "
            "the user follows (things they told the user, the user's own notes; never "
            "shown to them), give link_to_person_id: the contact is made and linked to "
            "their account. dry_run previews."
        ),
        input_schema=_schema(
            {
                "name": {"type": "string"},
                "notes": {"type": "string", "description": "Private to you"},
                "nationalities": NATIONALITIES,
                "based_in": {
                    "type": "string",
                    "description": "The city they live in, if the user said; private to the user",
                },
                **PLACE_HINTS,
                "colour": {"type": "string", "description": "e.g. #2563eb; default picked"},
                "link_to_person_id": {
                    "type": "integer",
                    "description": "A followed person's id, to make this the user's private "
                    "record of them",
                },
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
            "list's entry and passport checks need nationalities and passport expiry. "
            "places_to_stay has what the user wants checked about any place to stay "
            "(must_check) and what to ask it for when booking (ask_for): read it before "
            "researching, comparing or booking a hotel, flat or other place to stay, and "
            "report on every must_check line with a source."
        ),
        input_schema=_schema({}),
        scope="read",
        run=lambda user, arguments, channel="mcp": {"details": _my_details(user)},
        read_only=True,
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
                "passport_expiry": {
                    **DATE,
                    "description": "YYYY-MM-DD. Used for any passport without its own date",
                },
                "passport_expiries": {
                    "type": "object",
                    "description": (
                        "For someone with several passports: a date for each, by country "
                        "code, e.g. {'IT': '2027-07-31', 'ZA': '2033-12-01'}. null or '' "
                        "clears one. Dates only: never a passport number"
                    ),
                },
                "home_airports": {"type": "string", "description": "e.g. 'CPT, LIS'"},
                "interests": {"type": "string"},
                "travel_style": {"type": "string"},
                "stay_must_check": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Places to stay: the whole list of what must be checked before one "
                        "is chosen, e.g. 'What reviews say about the bed'. Short lines, no "
                        "reasons. Replaces the list; [] clears it"
                    ),
                },
                "stay_ask_for": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Places to stay: the whole list of what to ask the place for when "
                        "booking, e.g. 'A room on an upper floor'. Replaces the list"
                    ),
                },
                "dry_run": DRY_RUN,
            }
        ),
        scope="write",
        run=_update_my_details,
        read_only=False,
        idempotent=True,
        destructive=True,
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
        read_only=True,
    ),
    Tool(
        name="list_follows",
        title="Who follows you, and whom you follow",
        description=(
            "Follow requests waiting for the user's answer, their followers with what "
            "each one sees (busy, location, details or full), the people they follow, "
            "what they typed to ask someone and is unanswered (never whether it reached "
            "an account), "
            "invites they sent by email, and whom they blocked."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_list_follows,
        read_only=True,
    ),
    Tool(
        name="follow_someone",
        title="Ask to follow someone",
        description=(
            "Ask to follow a person's plans, by exact username or email address. It "
            "emails them in the user's name, so only when the user names the person. "
            "They decide whether to approve and how much to show; nothing is revealed "
            "about whether an account exists. The free plan follows a limited number."
        ),
        input_schema=_schema(
            {"who": {"type": "string"}, "dry_run": DRY_RUN},
            ("who",),
        ),
        scope="write",
        read_only=False,
        run=_follow_someone,
        destructive=True,
        open_world=True,
    ),
    Tool(
        name="set_follower_access",
        title="Approve a follower, or change what they see",
        description=(
            "Approve a waiting follow request at a level, or change the level of someone "
            "who already follows (follow_id from list_follows). Levels: busy (only that "
            "the user is away), location (city and dates), details (also titles, events "
            "and companions), full (also notes and bookings, never costs). This decides "
            "who sees the user's plans: only at the level the user names, never a guess."
        ),
        input_schema=_schema(
            {
                "follow_id": {"type": "integer"},
                "level": {"type": "string", "enum": list(FollowLevel.values)},
                "dry_run": DRY_RUN,
            },
            ("follow_id", "level"),
        ),
        scope="write",
        read_only=False,
        run=_set_access,
        destructive=True,
    ),
    Tool(
        name="remove_follow",
        title="Decline, remove or unfollow",
        description=(
            "End a follow (follow_id from list_follows): decline a request, remove a "
            "follower so they no longer see the user's plans, cancel the user's own "
            "request (with request_id from you_asked_to_follow instead), or unfollow "
            "someone. No email is sent."
        ),
        input_schema=_schema(
            {
                "follow_id": {"type": "integer"},
                "request_id": {"type": "integer"},
                "dry_run": DRY_RUN,
            },
        ),
        scope="write",
        read_only=False,
        destructive=True,
        run=_remove_follow,
    ),
    Tool(
        name="block_person",
        title="Block or unblock someone",
        description=(
            "Block someone who follows the user, asked to, or whom the user follows "
            "(follow_id from list_follows). The follows between them end both ways, "
            "neither sees the other's plans, the user no longer sees what they write on "
            "any trip, and they can't follow or invite the user. Invitations to a group trip or "
            "pot still open between them are withdrawn. They aren't told. What is on a trip "
            "they share is still seen by everyone there. Only when the user asks; tell them "
            "this first (dry_run says it). With unblock and the username from list_follows it "
            "is undone; no follow comes back."
        ),
        input_schema=_schema(
            {
                "follow_id": {"type": "integer"},
                "unblock": {"type": "boolean"},
                "username": {"type": "string", "description": "Only with unblock."},
                "dry_run": DRY_RUN,
            },
        ),
        scope="write",
        read_only=False,
        destructive=True,
        run=_block_person,
    ),
    Tool(
        name="update_contact",
        title="Change or delete a contact",
        description=(
            "Rename a contact (from list_people), change the private notes or colour, or "
            "delete them. Where they are based is save_home_base. A contact can be the "
            "user's private record of someone who has an account: link_to_person_id links "
            "it to someone they follow, unlink undoes that. Linking opens only the user's own "
            "plans already set to visibility 'people' with this contact on them, and the "
            "answer's plans_with_them lists those still private, to offer. The contact's "
            "notes, bases and noted stays stay the user's alone, so "
            "stays they were told about still go on the contact. give_plans_copy offers the "
            "noted stays and events (dates, places, titles; never notes) that the linked "
            "account hasn't been offered yet (plans_not_copied_yet) to that account, where "
            "each waits for them to keep or discard: they will see the offer and who it is "
            "from, it can't be taken back, so only when the user asks. Deleting also deletes "
            "the stays and events noted for them and "
            "can't be undone, so preview with dry_run and ask."
        ),
        input_schema=_schema(
            {
                "id": {"type": "integer"},
                "name": {"type": "string"},
                "notes": {"type": "string"},
                "nationalities": NATIONALITIES,
                "colour": {"type": "string", "description": "Like #2563eb"},
                "link_to_person_id": {
                    "type": "integer",
                    "description": "A followed person's id: this contact becomes the user's "
                    "private record of them",
                },
                "unlink": {"type": "boolean"},
                "give_plans_copy": {"type": "boolean"},
                "delete": {"type": "boolean"},
                "dry_run": DRY_RUN,
            },
            ("id",),
        ),
        scope="write",
        read_only=False,
        destructive=True,
        run=_update_contact,
    ),
]

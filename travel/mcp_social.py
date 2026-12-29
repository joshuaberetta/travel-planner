"""Connector tools for travelling with friends: places been together, tips
and questions about places friends have been, and the city someone shows
they are in.

A question or an answer is read by another person, in the user's name, and
showing a city tells followers where the user is: each of those tools has a
dry run, and the server's instructions ask the assistant to confirm first.
"""

from django.contrib.auth import get_user_model

from . import countries, history, notes, notify, now, starred, tips, together
from .geocoding import get_or_create_place
from .mcp import (
    DRY_RUN,
    INVALID_PARAMS,
    PLACE_HINTS,
    RpcError,
    Tool,
    _int,
    _place_or_error,
    _schema,
    _text,
)
from .models import Profile
from .models_social import Tip, TipRequest
from .pages import url
from .services import ServiceError, preview


def _code(text: str) -> str:
    code = countries.find(text)
    if code is None:
        raise ServiceError("Unknown country", {"country": [f"Don't know a country {text!r}."]})
    return code


def _checked(fn):
    """Run a change, turning the services' own errors into the connector's."""
    try:
        return fn()
    except (tips.TipError, now.NowError, notes.NoteError) as exc:
        raise ServiceError(str(exc), {"__all__": [str(exc)]}) from exc


def _run(arguments: dict, change, after=None) -> dict:
    """`change` writes and returns the answer. In a dry run it is rolled
    back; otherwise `after` (an email) follows it."""
    if arguments.get("dry_run"):
        return {"dry_run": True, **preview(lambda: _checked(change)[0])}
    out, made = _checked(change)
    if after is not None:
        after(made)
    return {"dry_run": False, **out}


# --- Travelled together --------------------------------------------------------


def _together(user, arguments: dict, channel: str = "mcp") -> dict:
    data = together.together(user)
    names = {p["key"]: p["name"] for p in data["people"]}
    return {
        "people": [
            {
                "name": p["name"],
                "username": p["username"],
                "places": p["places"],
                "countries": [countries.name(c) for c in p["codes"]],
            }
            for p in data["people"]
        ],
        "places": [
            {
                "place": r["name"],
                "country": countries.name(r["country"]) if r["country"] else "",
                "with": [names[k] for k in r["people"]],
                "times": r["times"],
            }
            for r in data["places"]
        ],
        "url": url("history_together"),
        "hint": (
            "Worked out from group trips and from the companions on stays, once they "
            "have started. To add a past trip with someone, save a past stay with "
            "companions (plan_stay) or add them to the stay."
        ),
    }


# --- Tips and questions --------------------------------------------------------


def _question(r: TipRequest, other) -> dict:
    return {
        "request_id": r.pk,
        "name": other.person.name,
        "username": other.username,
        "country": countries.name(r.country),
        "city": r.city,
        "message": r.message,
        "status": r.status,
        "asked": r.created.date().isoformat(),
    }


def _tip_row(t: Tip, user, have=frozenset()) -> dict:
    d = tips.tip_dict(t, user, have)
    return {
        "starred_by_you": d["saved"],
        "tip_id": d["id"],
        "country": d["country_name"],
        "city": d["city"],
        "kind": d["kind"],
        "title": d["title"],
        "text": d["body"],
        "link": d["link"],
        "by": d["by"],
        "yours": d["mine"],
        "answers_request": d["request"],
    }


def _get_tips(user, arguments: dict, channel: str = "mcp") -> dict:
    country = _text(arguments, "country")
    code = _code(country) if country else ""
    been = tips.friends_been(user)
    have = starred.mine(user)
    if code:
        been = [row for row in been if code in row["codes"]]
    return {
        "tips": [_tip_row(t, user, have) for t in tips.visible(user, code)[:200]],
        "friends_who_have_been": [
            {
                "name": row["user"].person.name,
                "username": row["user"].username,
                **(
                    {"cities": [c["name"] for c in row["cities"] if c["country"] == code]}
                    if code
                    else {"countries": sorted(countries.name(c) for c in row["codes"])}
                ),
            }
            for row in been
        ],
        "questions_for_you": [_question(r, r.asker) for r in tips.inbox(user)],
        "questions_you_asked": [
            {
                **_question(r, r.asked),
                "answers": [_tip_row(t, user, have) for t in r.tips.all()],
            }
            for r in tips.sent(user)[:50]
        ],
        "you_share_your_history": history.shares(user),
        "url": url("history_friends"),
        "hint": (
            "Friends are the people the user follows who share where they've been. "
            "ask_for_tips puts a question to one of them; save_tip with request_id "
            "answers a question put to the user. Both are read by the other person."
        ),
    }


def _ask(user, arguments: dict, channel: str = "mcp") -> dict:
    name = _text(arguments, "username").lstrip("@")
    country, message = _text(arguments, "country"), _text(arguments, "message")
    if not (name and country and message):
        raise RpcError(INVALID_PARAMS, "username, country and message are required")
    asked = get_user_model().objects.filter(username__iexact=name).first()

    def change():
        if asked is None:
            raise tips.TipError(
                "You can only ask people about places on a list they share with you."
            )
        req = tips.ask(user, asked, _code(country), message, _text(arguments, "city"))
        return {"asked": _question(req, asked), "url": url("history_friends")}, req

    return _run(arguments, change, notify.tip_asked)


def _save_tip(user, arguments: dict, channel: str = "mcp") -> dict:
    tip_id, request_id = _int(arguments, "tip_id"), _int(arguments, "request_id")
    fields = {
        key: _text(arguments, name)
        for key, name in [
            ("title", "title"), ("body", "text"), ("kind", "kind"), ("city", "city"),
            ("link", "link"),
        ]
        if name in arguments
    }  # fmt: skip

    def change():
        if tip_id is not None:
            tip = tips.edit_tip(user, tip_id, **fields)
            return {"tip": _tip_row(tip, user)}, None
        req = tips.get_request(user, request_id) if request_id is not None else None
        country = _text(arguments, "country")
        if req is None and not country:
            raise tips.TipError("Say which country the tip is about.")
        fields.setdefault("kind", Tip.Kind.DO)
        tip = tips.add_tip(user, country=_code(country) if country else "", request=req, **fields)
        return {"tip": _tip_row(tip, user), "url": url("history_friends")}, tip if req else None

    return _run(arguments, change, lambda tip: tip and notify.tip_answered(tip))


def _remove_tip(user, arguments: dict, channel: str = "mcp") -> dict:
    tip_id = _int(arguments, "tip_id", required=True)

    def change():
        if not Tip.objects.filter(pk=tip_id, author=user).exists():
            raise tips.TipError("No such tip of yours.")
        tips.delete_tip(user, tip_id)
        return {"removed": tip_id}, None

    return _run(arguments, change)


def _close_request(user, arguments: dict, channel: str = "mcp") -> dict:
    request_id = _int(arguments, "request_id", required=True)

    def change():
        row = TipRequest.objects.filter(pk=request_id, status=TipRequest.Status.OPEN).first()
        if row is not None and row.asked_id == user.pk:
            tips.decline(user, request_id)
            return {"request_id": request_id, "now": "declined: nothing to add"}, None
        if row is not None and row.asker_id == user.pk:
            tips.withdraw(user, request_id)
            return {"request_id": request_id, "now": "withdrawn"}, None
        raise tips.TipError("No open question with that id.")

    return _run(arguments, change)


# --- Right now -----------------------------------------------------------------


def _mine(user) -> dict:
    row = now.setting(user)
    return {
        "show": row.mode,
        "showing": now.mine(user),
        "note": row.note,
        "seen_by": now.audience(user),
    }


def _friends_now(user, arguments: dict, channel: str = "mcp") -> dict:
    return {
        "friends": [
            {k: v for k, v in f.items() if k not in ("colour", "lat", "lng", "email")}
            for f in now.friends(user)
        ],
        "you": _mine(user),
        "url": url("history_now"),
        "hint": (
            "Only friends who chose to show their city, to followers at Location level "
            "or above. A city, never an address. source says how it is known: stay "
            "(from their plans), home, or set (by hand, until the date given)."
        ),
    }


def _set_city(user, arguments: dict, channel: str = "mcp") -> dict:
    show, city = _text(arguments, "show"), _text(arguments, "city")
    show = show or ("city" if city else "")
    if show not in ("off", "plans", "city"):
        raise RpcError(INVALID_PARAMS, "show is off, plans or city")
    if show == "city" and not city:
        raise RpcError(INVALID_PARAMS, "Give the city to show")
    days = _int(arguments, "days") or now.DEFAULT_DAYS
    note = arguments.get("note")
    note = note if isinstance(note, str) else None

    def change():
        if show == "off":
            now.turn_off(user)
        elif show == "plans":
            now.from_plans(user, note)
        else:
            found = _place_or_error(city)
            place = get_or_create_place(
                {
                    "place_id": found.place_id,
                    "name": found.name,
                    "city": found.city,
                    "country": found.country,
                    "lat": found.lat,
                    "lng": found.lng,
                    "source": found.source,
                    "source_id": found.source_id,
                }
            )
            now.set_city(user, place, days, note or "")
        return {"you": _mine(user), "url": url("history_now")}, None

    return _run(arguments, change)


# --- Travel-day notes ----------------------------------------------------------


def _notes(user) -> dict:
    profile = Profile.objects.get(user=user)
    return {
        "people": [
            {"id": p.pk, "name": p.name, "email": p.email, "status": p.status}
            for p in notes.people(user)
        ],
        "note_when_setting_off": profile.departure_notes,
        "email_day_before": profile.day_before_email,
        "recent": [
            {"kind": n.kind, "text": n.text, "sent": n.sent_at.isoformat(), "to": n.sent_to}
            for n in notes.recent(user)
        ],
        "url": url("history_now"),
    }


def _get_notes(user, arguments: dict, channel: str = "mcp") -> dict:
    return {
        **_notes(user),
        "hint": (
            "People with status yes get a short email when a booked flight, train "
            "or bus is due to leave (booked times only, nothing follows the journey) "
            "and when the user says they've arrived. asked: they haven't answered "
            "the one question they were sent. stopped: they said no."
        ),
    }


def _save_notes(user, arguments: dict, channel: str = "mcp") -> dict:
    name, email = _text(arguments, "add_name"), _text(arguments, "add_email")
    remove = _int(arguments, "remove_id")
    switches = {
        field: arguments[key]
        for key, field in (
            ("note_when_setting_off", "departure_notes"),
            ("email_day_before", "day_before_email"),
        )
        if isinstance(arguments.get(key), bool)
    }
    if bool(name) != bool(email):
        raise RpcError(INVALID_PARAMS, "Give both add_name and add_email")
    if not (name or remove or switches):
        raise RpcError(INVALID_PARAMS, "Nothing to change")

    def change():
        added = notes.add(user, name, email) if name else None
        if remove:
            notes.remove(user, remove)
        if switches:
            Profile.objects.filter(user=user).update(**switches)
        return _notes(user), added

    return _run(arguments, change, lambda added: added and notify.note_ask(added))


def _arrived(user, arguments: dict, channel: str = "mcp") -> dict:
    city = _text(arguments, "city")

    def change():
        note = notes.send_arrived(user, city or notes.arrival_city(user))
        return {"sent": note.text, "to": note.sent_to}, None

    if arguments.get("dry_run"):
        to = [p.name for p in notes.listening(user)]
        place = city or notes.arrival_city(user)
        return {"dry_run": True, "would_tell": to, "city": place}
    return _run(arguments, change)


ID = {"type": "integer"}
TEXT = {"type": "string"}

TOOLS = [
    Tool(
        name="get_travelled_together",
        title="Where the user has travelled with other people",
        description=(
            "The places the user has been with others and who with, from group trips "
            "and the companions on their stays. Private to the user."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_together,
        read_only=True,
    ),
    Tool(
        name="get_tips",
        title="Friends' tips and questions about places",
        description=(
            "Tips the user may read (their own, and those of friends who share where "
            "they've been), the friends who have been somewhere, questions waiting "
            "for the user's answer and the questions the user asked. Give a country "
            "to narrow it to one."
        ),
        input_schema=_schema({"country": TEXT}),
        scope="read",
        run=_get_tips,
        read_only=True,
    ),
    Tool(
        name="ask_for_tips",
        title="Ask a friend what they recommend somewhere",
        description=(
            "Put a question to a friend about a country on the travel history they "
            "share (see get_tips). They get an email with the message, in the user's "
            "name: agree the wording with the user first."
        ),
        input_schema=_schema(
            {
                "username": TEXT,
                "country": TEXT,
                "message": {"type": "string", "maxLength": 500},
                "city": TEXT,
                "dry_run": DRY_RUN,
            },
            ("username", "country", "message"),
        ),
        scope="write",
        read_only=False,
        run=_ask,
        destructive=True,
    ),
    Tool(
        name="save_tip",
        title="Write or change a tip about a place",
        description=(
            "A recommendation from the user about somewhere they've been: the name of "
            "the place or thing (title), why (text), what kind, the city, a link. "
            "With request_id it answers a question put to the user (the country "
            "comes from the question, and the person who asked gets an email). With "
            "tip_id it changes one of the user's tips. Friends who may see the "
            "user's travel history read it: write only what the user said."
        ),
        input_schema=_schema(
            {
                "country": TEXT,
                "title": {"type": "string", "maxLength": 120},
                "text": {"type": "string", "maxLength": 1000},
                "kind": {"type": "string", "enum": list(Tip.Kind.values)},
                "city": TEXT,
                "link": TEXT,
                "request_id": ID,
                "tip_id": ID,
                "dry_run": DRY_RUN,
            }
        ),
        scope="write",
        read_only=False,
        run=_save_tip,
        destructive=True,
    ),
    Tool(
        name="remove_tip",
        title="Remove one of the user's tips",
        description="Delete a tip the user wrote (tip_id from get_tips).",
        input_schema=_schema({"tip_id": ID, "dry_run": DRY_RUN}, ("tip_id",)),
        scope="write",
        read_only=False,
        destructive=True,
        run=_remove_tip,
    ),
    Tool(
        name="close_tip_request",
        title="Decline or withdraw a question about a place",
        description=(
            "For a question put to the user: say they have nothing to add. For one "
            "the user asked and nobody answered: take it back."
        ),
        input_schema=_schema({"request_id": ID, "dry_run": DRY_RUN}, ("request_id",)),
        scope="write",
        read_only=False,
        destructive=True,
        run=_close_request,
    ),
    Tool(
        name="friends_now",
        title="Where friends are right now",
        description=(
            "The city each friend is in today, for friends who chose to show it, and "
            "what the user shows of their own."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_friends_now,
        read_only=True,
    ),
    Tool(
        name="set_current_city",
        title="Show, change or hide the user's current city",
        description=(
            "What the user's followers (Location level or above) see of where the "
            "user is now. show: off (nobody sees), plans (the stay they're in today, "
            "else their home base) or city (a city named here, for `days` days, 7 "
            "unless given, at most 30). note is a short line beside it. Only on the "
            "user's say-so: it tells other people where they are. A city name alone "
            "can match the wrong country, so give country (two letters); if the answer "
            "has place_check, tell the user what was found before leaving it shown."
        ),
        input_schema=_schema(
            {
                "show": {"type": "string", "enum": ["off", "plans", "city"]},
                "city": TEXT,
                **PLACE_HINTS,
                "days": {"type": "integer", "minimum": 1, "maximum": now.MAX_DAYS},
                "note": {"type": "string", "maxLength": 120},
                "dry_run": DRY_RUN,
            }
        ),
        scope="write",
        read_only=False,
        run=_set_city,
        destructive=True,
    ),
    Tool(
        name="get_travel_notes",
        title="Who gets the user's travel-day notes",
        description=(
            "The people who get a short email when the user sets off on a booked "
            "journey and when they say they've arrived, whether each has said yes, "
            "the two switches, and the notes sent lately."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_get_notes,
        read_only=True,
    ),
    Tool(
        name="save_travel_notes",
        title="Change who gets travel-day notes",
        description=(
            "Add someone (add_name and add_email: they are emailed one question in "
            "the user's name and get nothing more until they say yes, so confirm "
            "the person and address with the user first), remove someone "
            "(remove_id), or set the switches: note_when_setting_off, and "
            "email_day_before (an email to the user the day before a stay starts)."
        ),
        input_schema=_schema(
            {
                "add_name": TEXT,
                "add_email": TEXT,
                "remove_id": ID,
                "note_when_setting_off": {"type": "boolean"},
                "email_day_before": {"type": "boolean"},
                "dry_run": DRY_RUN,
            }
        ),
        scope="write",
        run=_save_notes,
        read_only=False,
        destructive=True,
        open_world=True,
    ),
    Tool(
        name="say_arrived",
        title="Tell people the user has arrived",
        description=(
            "Emails the people who get the user's travel-day notes that the user "
            "has arrived, with the city if given. Only when the user says they "
            "have arrived: never from a timetable. Dry run first to see who "
            "would be told."
        ),
        input_schema=_schema({"city": TEXT, "dry_run": DRY_RUN}),
        scope="write",
        run=_arrived,
        read_only=False,
        destructive=True,
        open_world=True,
    ),
]

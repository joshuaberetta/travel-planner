"""Connector tools for undecided plans: the options a traveller is weighing.

So their own assistant can do the reading that the app does not: look at a
decision and what matters for it, add a route to consider, and save how each
option does on each priority, with sources. The traveller's own ratings are
never overwritten, and choosing is theirs to ask for.
"""

from django.contrib.auth import get_user_model

from . import access, decide, decide_share, notify, stayprefs
from .forms_decide import DecisionForm
from .geocoding import get_or_create_place
from .mcp import (
    DRY_RUN,
    INVALID_PARAMS,
    PLACE_HINTS,
    RpcError,
    Tool,
    _date,
    _int,
    _place_or_error,
    _schema,
    _text,
)
from .models_decide import Option, Rating, Weight
from .pagedata_decide import decision_head, option_row, priority_row
from .pages import url
from .services import NotFound, ServiceError, preview

RULES = (
    "Ranking is plain arithmetic: unknown never counts as good, and an option "
    "rated weak on a must-have ranks below every option that is not."
)


def _by(channel: str) -> str:
    """Who is writing, for the history and for ratings: the assistant's name."""
    name = channel.split(":", 1)[1] if ":" in channel else "assistant"
    return (name.strip() or "assistant")[:40]


def _decision(user, arguments):
    ref = arguments.get("decision")
    if not ref:
        raise RpcError(INVALID_PARAMS, "decision is required (its code from list_decisions)")
    try:
        return decide.get_decision(user, str(ref))
    except NotFound:
        raise RpcError(INVALID_PARAMS, "No such decision") from None


def _option(user, decision, arguments) -> Option:
    try:
        return decide.get_option(user, decision, _int(arguments, "option_id", required=True))
    except NotFound:
        raise RpcError(INVALID_PARAMS, "No such option on this decision") from None


def _summary(d) -> dict:
    return {
        **decision_head(d),
        "url": url("decision_detail", d.code),
        "options": [{"id": o.pk, "title": o.title, "status": o.status} for o in d.options.all()],
    }


def _list_decisions(user, arguments: dict, channel: str = "mcp") -> dict:
    rows = decide.decisions(user).prefetch_related("options")
    if not arguments.get("include_closed"):
        rows = rows.filter(status="open")
    return {
        "decisions": [_summary(d) for d in rows],
        "standing_priorities": [priority_row(p) for p in decide.standing(user)],
        # Other people's, which they asked the user to compare with them.
        "asked_to_compare": [
            {
                "decision": d.code,
                "title": d.title,
                "by": d.owner.person.name,
                "status": d.status,
                "dates": [d.start_date.isoformat(), d.end_date.isoformat()],
            }
            for d in access.shared_decisions(user).select_related("owner__person")
        ],
        "hint": "get_decision gives the options, ratings and checks for one of these; "
        "get_shared_decision gives what the user was shown of someone else's.",
    }


def _full(user, decision) -> dict:
    options = decide.options_of(decision)
    live = [o for o in options if o.status != Option.Status.ASIDE]
    checks = decide.all_checks(user, decision, live)
    priorities = decide.priorities_of(decision)
    labels = {p.pk: p.label for p in priorities}
    rows = []
    for o in options:
        row = option_row(decision, o)
        row.pop("edit", None)
        row["ratings"] = [
            {"priority_id": int(pid), "priority": labels.get(int(pid), ""), **r}
            for pid, r in row["ratings"].items()
        ]
        if o.pk in checks:
            row["checks"] = checks[o.pk]
        rows.append(row)
    return {
        "decision": {**decision_head(decision), "url": url("decision_detail", decision.code)},
        "priorities": [priority_row(p) for p in priorities],
        # Where an option is or includes a place to stay: check these, with sources.
        "places_to_stay": stayprefs.prefs(user),
        "options": rows,
        "ranking": decide.ranking(decision, live),
        "rules": RULES,
        # Who the user compares this with, and what each said (share_decision).
        "comparing_together": decide_share.for_owner(decision),
    }


def _get_decision(user, arguments: dict, channel: str = "mcp") -> dict:
    return _full(user, _decision(user, arguments))


def _run(arguments, fn) -> dict:
    if arguments.get("dry_run"):
        return preview(lambda: fn(True))
    return fn(False)


def _add_option(user, arguments: dict, channel: str = "mcp") -> dict:
    decision = _decision(user, arguments)
    title = _text(arguments, "title")
    stops = arguments.get("stops") or []
    if not title:
        raise RpcError(INVALID_PARAMS, "title is required")
    if not isinstance(stops, list) or not stops:
        raise RpcError(INVALID_PARAMS, "stops is required: [{place, nights}] in order")
    if len(stops) > decide.MAX_STOPS:
        raise RpcError(INVALID_PARAMS, f"At most {decide.MAX_STOPS} stops")
    places = []
    for s in stops:
        if not isinstance(s, dict) or not s.get("place"):
            raise RpcError(INVALID_PARAMS, "Each stop needs a place")
        nights = s.get("nights")
        if nights is not None and (not isinstance(nights, int) or not 0 < nights <= 366):
            raise RpcError(INVALID_PARAMS, "nights must be a whole number of nights")
        places.append((_place_or_error(str(s["place"]), s), nights))
    cost = arguments.get("cost")
    by = _by(channel)

    def run(dry):
        if decision.options.count() >= decide.MAX_OPTIONS:
            raise ServiceError("Too many options.", {"title": ["This decision is full."]})
        option = Option.objects.create(
            decision=decision,
            title=title[:200],
            notes=_text(arguments, "notes"),
            cost=cost if isinstance(cost, int | float) and cost >= 0 else None,
            position=decision.options.count(),
            added_via=channel[:40],
        )
        for n, (found, nights) in enumerate(places):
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
            option.stops.create(place=place, position=n, nights=nights)
        decide.record(decision, f"Added the option “{option.title}”", by)
        row = option_row(decision, option)
        row.pop("edit", None)
        return {
            "dry_run": dry,
            "action": "create",
            "option": {**row, "id": None if dry else option.pk},
            "checks": decide.checks(user, decision, option),
            "url": url("decision_detail", decision.code),
        }

    return _run(arguments, run)


def _save_rating(user, arguments: dict, channel: str = "mcp") -> dict:
    decision = _decision(user, arguments)
    option = _option(user, decision, arguments)
    pid = _int(arguments, "priority_id", required=True)
    priority = next((p for p in decide.priorities_of(decision) if p.pk == pid), None)
    if priority is None:
        raise RpcError(INVALID_PARAMS, "No such priority on this decision")
    rating = _text(arguments, "rating")
    if rating not in Rating.values:
        raise RpcError(INVALID_PARAMS, "rating must be strong, fine, weak or unknown")

    def run(dry):
        saved, done = decide.save_rating(
            user,
            option,
            priority,
            rating,
            _text(arguments, "note"),
            arguments.get("sources"),
            by=_by(channel),
        )
        result = {
            "dry_run": dry,
            "action": "saved" if done else "unchanged",
            "option": option.title,
            "priority": priority.label,
            "rating": saved.rating,
            "by": saved.by,
        }
        if not done:
            result["note"] = (
                "The traveller rated this themselves; their rating stands. Tell them "
                "what you found and let them change it."
            )
        return result

    return _run(arguments, run)


def _choose_option(user, arguments: dict, channel: str = "mcp") -> dict:
    decision = _decision(user, arguments)
    option = _option(user, decision, arguments)

    def run(dry):
        result = decide.choose(user, option, _text(arguments, "reason"), channel, _by(channel))
        return {
            "dry_run": dry,
            "action": "chosen",
            "option": option.title,
            "stays": [
                {
                    "id": None if dry else s.pk,
                    "place": s.place.name,
                    "start": s.start_date.isoformat(),
                    "end": s.end_date.isoformat(),
                    "status": s.status,
                    "change_id": None if dry or s.change is None else s.change.pk,
                }
                for s in result["stays"]
            ],
            "warnings": result["warnings"],
            "note": (
                "The stays are tentative and private. The other options are kept, set "
                "aside; the traveller can open the question again in the app, which "
                "removes these stays while they are unchanged."
            ),
        }

    return _run(arguments, run)


def _save_decision(user, arguments: dict, channel: str = "mcp") -> dict:
    existing = _decision(user, arguments) if arguments.get("decision") else None
    fields = DecisionForm.Meta.fields
    data = {f: getattr(existing, f) for f in fields} if existing else {}
    data = {k: ("" if v is None else v) for k, v in data.items()}
    for key in fields:
        if key in arguments:
            data[key] = "" if arguments[key] is None else arguments[key]
    by = _by(channel)

    def run(dry):
        form = DecisionForm(data, instance=existing)
        if not form.is_valid():
            raise ServiceError(
                "Please fix these.", {k: [str(e) for e in v] for k, v in form.errors.items()}
            )
        if existing:
            decision = decide.update_decision(user, form, by)
        else:
            decision = decide.create_decision(user, form, by, channel)
        return {
            "dry_run": dry,
            "action": "update" if existing else "create",
            "decision": {**decision_head(decision), "code": None if dry else decision.code},
            "url": None if dry else url("decision_detail", decision.code),
            "hint": "add_option adds routes to weigh; save_priority sets what matters for it.",
        }

    return _run(arguments, run)


def _save_priority(user, arguments: dict, channel: str = "mcp") -> dict:
    decision = _decision(user, arguments) if arguments.get("decision") else None
    label = _text(arguments, "label")
    if not label:
        raise RpcError(INVALID_PARAMS, "label is required: what matters, in a few words")
    weight = _text(arguments, "weight") or None
    note = arguments.get("note")
    by = _by(channel)

    def run(dry):
        mine = decide.priorities_of(decision) if decision else list(decide.standing(user))
        found = next((p for p in mine if p.label.lower() == label.lower()), None)
        if arguments.get("remove"):
            if found is None:
                raise ServiceError("Not on the list.", {"label": ["That isn't on the list."]})
            decide.remove_priority(user, found, by)
            return {"dry_run": dry, "action": "delete", "label": found.label}
        if found is None:
            found = decide.add_priority(
                user, label, weight or "important", _text(arguments, "note"), decision, by
            )
            action = "create"
        else:
            decide.set_priority(user, found, weight, note if isinstance(note, str) else None, by)
            action = "update"
        return {"dry_run": dry, "action": action, "priority": priority_row(found)}

    return _run(arguments, run)


def _update_option(user, arguments: dict, channel: str = "mcp") -> dict:
    decision = _decision(user, arguments)
    option = _option(user, decision, arguments)
    action = _text(arguments, "action")
    by = _by(channel)
    actions = {
        "set_aside": lambda: decide.set_aside(user, option, _text(arguments, "reason"), by),
        "bring_back": lambda: decide.bring_back(user, option, by),
        "copy": lambda: decide.copy_option(user, option, _text(arguments, "title"), by),
        "delete": lambda: decide.delete_option(user, option, by),
    }
    if action not in actions:
        raise RpcError(INVALID_PARAMS, f"action must be one of {', '.join(actions)}")

    def run(dry):
        title = option.title
        made = actions[action]()
        out = {"dry_run": dry, "action": action, "option": title}
        if action == "copy":
            out["copy"] = {"id": None if dry else made.pk, "title": made.title}
        out["url"] = url("decision_detail", decision.code)
        return out

    return _run(arguments, run)


def _nights(arguments) -> int | None:
    nights = arguments.get("nights")
    if nights is not None and (not isinstance(nights, int) or not 0 < nights <= 366):
        raise RpcError(INVALID_PARAMS, "nights must be a whole number of nights")
    return nights


def _change_stops(user, arguments: dict, channel: str = "mcp") -> dict:
    decision = _decision(user, arguments)
    option = _option(user, decision, arguments)
    action = _text(arguments, "action")
    by = _by(channel)
    stop = None
    if action != "add":
        stop = option.stops.filter(pk=_int(arguments, "stop_id", required=True)).first()
        if stop is None:
            raise RpcError(INVALID_PARAMS, "No such stop on this option (see get_decision)")
    start, end = _date(arguments, "start_date"), _date(arguments, "end_date")
    pinned = bool(arguments.get("pinned"))
    if action == "add":
        found = _place_or_error(_text(arguments, "place"))
        nights = _nights(arguments)

        def change():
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
            decide.add_stop(user, option, place, nights, start, end, pinned, by)

    elif action == "change":
        nights = _nights(arguments) if "nights" in arguments else stop.nights
        if "start_date" not in arguments and "end_date" not in arguments:
            start, end = stop.start_date, stop.end_date
        if "pinned" not in arguments:
            pinned = stop.pinned

        def change():
            decide.update_stop(user, stop, nights, start, end, pinned, by)

    elif action == "remove":

        def change():
            decide.remove_stop(user, stop, by)

    elif action in ("move_up", "move_down"):

        def change():
            decide.move_stop(user, stop, action.removeprefix("move_"), by)

    else:
        raise RpcError(INVALID_PARAMS, "action must be add, change, remove, move_up or move_down")

    def run(dry):
        change()
        row = option_row(decision, decide.get_option(user, decision, option.pk))
        row.pop("edit", None)
        return {
            "dry_run": dry,
            "action": action,
            "option": row,
            "checks": decide.checks(user, decision, option),
            "url": url("decision_detail", decision.code),
        }

    return _run(arguments, run)


def _set_state(user, arguments: dict, channel: str = "mcp") -> dict:
    decision = _decision(user, arguments)
    action = _text(arguments, "action")
    by = _by(channel)
    if action not in ("drop", "pick_up", "undo_choice"):
        raise RpcError(INVALID_PARAMS, "action must be drop, pick_up or undo_choice")

    def run(dry):
        out = {"dry_run": dry, "action": action}
        if action == "drop":
            decide.drop(user, decision, by)
        elif action == "pick_up":
            decide.pick_up(user, decision, by)
        else:
            result = decide.undo_choice(user, decision, channel, by)
            out["stays_removed"] = result["removed"]
            out["stays_kept_because_changed_since"] = [str(s) for s in result["kept"]]
        decision.refresh_from_db()
        out["decision"] = _summary(decision)
        return out

    return _run(arguments, run)


# --- Comparing with named people -------------------------------------------------

NEVER_SHARED = (
    "Never shown to them: budget, costs, notes, priorities and ratings, research, "
    "history, set-aside options, the user's other plans, or who else was asked."
)


def _people(arguments) -> list:
    names = [str(n).strip().lstrip("@") for n in arguments.get("usernames") or [] if str(n).strip()]
    found = []
    for name in names:
        person = get_user_model().objects.filter(username__iexact=name).first()
        if person is None:
            raise RpcError(INVALID_PARAMS, "You can't compare with that person.")
        found.append(person)
    return found


def _share_decision(user, arguments: dict, channel: str = "mcp") -> dict:
    decision = _decision(user, arguments)
    people = _people(arguments)
    stop = bool(arguments.get("stop"))
    dry = bool(arguments.get("dry_run"))
    made = []

    def change():
        if stop:
            decide_share.stop(user, decision, people[0] if people else None)
        else:
            made.extend(decide_share.share(user, decision, people))
        return {
            "dry_run": dry,
            "comparing_with": [u.person.name for u in decide_share.guests(decision)],
            "they_see": decide_share.view(decision),
            "never_shared": NEVER_SHARED,
        }

    try:
        if dry:
            return preview(change)
        out = change()
    except ServiceError as exc:
        raise RpcError(INVALID_PARAMS, str(exc)) from exc
    for row in made:
        notify.decision_shared(row)
    return out


def _guest_decision(user, arguments):
    try:
        return decide_share.for_guest(user, str(arguments.get("decision") or ""))
    except NotFound:
        raise RpcError(INVALID_PARAMS, "No such decision") from None


def _get_shared(user, arguments: dict, channel: str = "mcp") -> dict:
    decision = _guest_decision(user, arguments)
    return {
        **decide_share.view(decision, user),
        "note": "This is someone else's decision. The user can say which option they "
        "would go for and suggest one; nothing else can be changed, and for_you is "
        "worked out from the user's own plans only.",
    }


def _prefer(user, arguments: dict, channel: str = "mcp") -> dict:
    decision = _guest_decision(user, arguments)
    dry = bool(arguments.get("dry_run"))

    def change():
        if arguments.get("remove"):
            decide_share.unprefer(user, decision, channel)
        else:
            decide_share.prefer(
                user,
                decision,
                _int(arguments, "option_id", required=True),
                _text(arguments, "comment"),
                channel,
            )
        return {
            "dry_run": dry,
            "your_preference": decide_share.view(decision, user)["your_preference"],
        }

    try:
        return preview(change) if dry else change()
    except NotFound:
        raise RpcError(INVALID_PARAMS, "No such option on this decision") from None
    except ServiceError as exc:
        raise RpcError(INVALID_PARAMS, str(exc)) from exc


def _suggest(user, arguments: dict, channel: str = "mcp") -> dict:
    decision = _guest_decision(user, arguments)
    dry = bool(arguments.get("dry_run"))

    def change():
        made = decide_share.suggest(
            user, decision, _text(arguments, "title"), _text(arguments, "note")
        )
        return {
            "dry_run": dry,
            "suggested": {"id": made.pk, "title": made.title, "note": made.note},
        }

    try:
        return preview(change) if dry else change()
    except ServiceError as exc:
        raise RpcError(INVALID_PARAMS, str(exc)) from exc


def _answer_suggestion(user, arguments: dict, channel: str = "mcp") -> dict:
    decision = _decision(user, arguments)
    take = arguments.get("add")
    if not isinstance(take, bool):
        raise RpcError(INVALID_PARAMS, "add is true or false")
    dry = bool(arguments.get("dry_run"))

    def change():
        found = decide_share.answer(
            user, decision, _int(arguments, "suggestion_id", required=True), take, channel
        )
        return {
            "dry_run": dry,
            "suggestion": {"id": found.pk, "title": found.title, "status": found.status},
            "option_id": found.option_id,
        }

    try:
        return preview(change) if dry else change()
    except NotFound:
        raise RpcError(INVALID_PARAMS, "No such suggestion waiting on this decision") from None
    except ServiceError as exc:
        raise RpcError(INVALID_PARAMS, str(exc)) from exc


CODE = {"type": "string", "description": "The decision's code, from list_decisions"}
DAY = {"type": "string", "description": "A date like 2027-08-04"}

TOOLS = [
    Tool(
        name="list_decisions",
        title="Undecided plans",
        description=(
            "Stretches of time the user hasn't decided how to spend, each with the "
            "options they are weighing, and their standing list of what matters to "
            "them. Private to the user. include_closed adds decided and dropped ones."
        ),
        input_schema=_schema({"include_closed": {"type": "boolean", "default": False}}),
        scope="read",
        run=_list_decisions,
        read_only=True,
    ),
    Tool(
        name="get_decision",
        title="One decision, in full",
        description=(
            "A decision's limits, what matters for it (with weights), and each "
            "option: its stops with the dates they would have, the ratings so far, "
            "and checks worked out from the plan as if it were chosen (nights, "
            "distance, Schengen days, friends nearby, clashes, cost against budget). " + RULES
        ),
        input_schema=_schema({"decision": CODE}, ("decision",)),
        scope="read",
        run=_get_decision,
        read_only=True,
    ),
    Tool(
        name="add_option",
        title="Add an option to a decision",
        description=(
            "Add a route for the user to consider: a name and its stops in order, "
            "each a place and a number of nights. Only when the user asked for "
            "suggestions or named the option. It is not a stay: nothing shows on "
            "their plan or to followers until they choose it. dry_run previews, "
            "with the checks."
        ),
        input_schema=_schema(
            {
                "decision": CODE,
                "title": {"type": "string"},
                "notes": {"type": "string"},
                "cost": {"type": "number", "description": "Rough total, decision's currency"},
                "stops": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "place": {"type": "string", "description": "City or place name"},
                            **PLACE_HINTS,
                            "nights": {"type": "integer"},
                        },
                        "required": ["place"],
                        "additionalProperties": False,
                    },
                },
                "dry_run": DRY_RUN,
            },
            ("decision", "title", "stops"),
        ),
        scope="write",
        run=_add_option,
        read_only=False,
    ),
    Tool(
        name="save_rating",
        title="Rate an option on one priority",
        description=(
            "Save how an option does on one of the decision's priorities: strong, "
            "fine, weak or unknown, with a short note saying why and sources "
            "([{title, url}]) for anything you looked up. Say unknown rather than "
            "guess. A rating the user set themselves is never overwritten: you get "
            "'unchanged' back. dry_run previews."
        ),
        input_schema=_schema(
            {
                "decision": CODE,
                "option_id": {"type": "integer"},
                "priority_id": {"type": "integer"},
                "rating": {"type": "string", "enum": list(Rating.values)},
                "note": {"type": "string"},
                "sources": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"title": {"type": "string"}, "url": {"type": "string"}},
                        "required": ["url"],
                        "additionalProperties": False,
                    },
                },
                "dry_run": DRY_RUN,
            },
            ("decision", "option_id", "priority_id", "rating"),
        ),
        scope="write",
        run=_save_rating,
        read_only=False,
        idempotent=True,
        destructive=True,
    ),
    Tool(
        name="choose_option",
        title="Choose an option",
        description=(
            "Only when the user says they have decided. Turns the option's stops "
            "into tentative, private stays (each logged, so undo_last_change works "
            "on them), marks the decision decided and keeps the other options, set "
            "aside. Returns warnings where a new stay clashes with an existing one. "
            "Run with dry_run first and show the user the dates."
        ),
        input_schema=_schema(
            {
                "decision": CODE,
                "option_id": {"type": "integer"},
                "reason": {"type": "string", "description": "Why, in the user's words"},
                "dry_run": DRY_RUN,
            },
            ("decision", "option_id"),
        ),
        scope="write",
        run=_choose_option,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="save_decision",
        title="Start or change an undecided plan",
        description=(
            "Start a decision: a stretch of time the user hasn't decided how to "
            "spend (a question as its title, the dates it covers, and optionally "
            "nights away, a budget, the longest flight they'd take). With decision, "
            "change one. It starts with a copy of what matters to the user. Private "
            "to them, and never shown to followers."
        ),
        input_schema=_schema(
            {
                "decision": CODE,
                "title": {"type": "string"},
                "start_date": DAY,
                "end_date": DAY,
                "nights": {"type": "integer"},
                "budget": {"type": "number"},
                "budget_currency": {"type": "string"},
                "max_flight_hours": {"type": "number"},
                "notes": {"type": "string"},
                "dry_run": DRY_RUN,
            }
        ),
        scope="write",
        read_only=False,
        run=_save_decision,
        destructive=True,
    ),
    Tool(
        name="save_priority",
        title="Set what matters to the user",
        description=(
            "Add or change something that matters when the user chooses where to "
            "go (“walkable”, “good for remote work”), with its weight. Without "
            "decision it goes on their standing list, used for new decisions; with "
            "decision, on that one only. remove takes it off. Use the user's own "
            "words, and only what they said matters to them."
        ),
        input_schema=_schema(
            {
                "label": {"type": "string"},
                "weight": {"type": "string", "enum": list(Weight.values)},
                "note": {"type": "string"},
                "decision": CODE,
                "remove": {"type": "boolean", "default": False},
                "dry_run": DRY_RUN,
            },
            ("label",),
        ),
        scope="write",
        read_only=False,
        run=_save_priority,
        destructive=True,
    ),
    Tool(
        name="update_option",
        title="Set aside, bring back, copy or delete an option",
        description=(
            "Change where an option stands in a decision: set_aside (kept, with a "
            "reason), bring_back, copy (a variant to change, with a new title), or "
            "delete. Every change is in the decision's history and can be restored "
            "from there. To make an option the plan, use choose_option."
        ),
        input_schema=_schema(
            {
                "decision": CODE,
                "option_id": {"type": "integer"},
                "action": {"type": "string", "enum": ["set_aside", "bring_back", "copy", "delete"]},
                "reason": {"type": "string"},
                "title": {"type": "string", "description": "For a copy"},
                "dry_run": DRY_RUN,
            },
            ("decision", "option_id", "action"),
        ),
        scope="write",
        read_only=False,
        run=_update_option,
        destructive=True,
    ),
    Tool(
        name="change_option_stops",
        title="Change the stops of an option",
        description=(
            "Edit an option's route without replacing it: add a stop at the end (place, "
            "and nights or dates), change one's nights or dates (pinned keeps a stop on "
            "its start date while the others move around it), remove one, or move one up "
            "or down. stop_id is from get_decision. Returns the option with its checks "
            "worked out again. It stays an option: nothing shows on the user's plan."
        ),
        input_schema=_schema(
            {
                "decision": CODE,
                "option_id": {"type": "integer"},
                "action": {
                    "type": "string",
                    "enum": ["add", "change", "remove", "move_up", "move_down"],
                },
                "stop_id": {"type": "integer"},
                "place": {"type": "string"},
                **PLACE_HINTS,
                "nights": {"type": "integer"},
                "start_date": DAY,
                "end_date": DAY,
                "pinned": {"type": "boolean"},
                "dry_run": DRY_RUN,
            },
            ("decision", "option_id", "action"),
        ),
        scope="write",
        read_only=False,
        run=_change_stops,
        destructive=True,
    ),
    Tool(
        name="set_decision_state",
        title="Drop, pick up or reopen a decision",
        description=(
            "Stop weighing a decision without deleting anything (drop), pick a dropped "
            "one up again (pick_up), or open a decided one again (undo_choice): the stays "
            "the choice made are taken off the plan, except any the user has changed "
            "since, which are kept and named. Only when the user asks."
        ),
        input_schema=_schema(
            {
                "decision": CODE,
                "action": {"type": "string", "enum": ["drop", "pick_up", "undo_choice"]},
                "dry_run": DRY_RUN,
            },
            ("decision", "action"),
        ),
        scope="write",
        read_only=False,
        destructive=True,
        run=_set_state,
    ),
    Tool(
        name="share_decision",
        title="Compare a decision with named people",
        description=(
            "Ask people the user follows, or who follow them, to look at ONE decision: "
            "its question, dates and each option's name and route. They can say which "
            "they'd go for and suggest an option; only the user changes, removes or "
            "chooses options. " + NEVER_SHARED + " They get an email in the user's name. "
            "Private unless shared, so only at the user's word: run it with dry_run "
            "first and show the user they_see, which is exactly what those people will "
            "see. With stop it ends at once, for the usernames given or for everyone."
        ),
        input_schema=_schema(
            {
                "decision": CODE,
                "usernames": {"type": "array", "items": {"type": "string"}, "maxItems": 12},
                "stop": {"type": "boolean"},
                "dry_run": DRY_RUN,
            },
            ("decision",),
        ),
        scope="write",
        read_only=False,
        run=_share_decision,
        destructive=True,
    ),
    Tool(
        name="get_shared_decision",
        title="Someone else's decision the user was asked to compare",
        description=(
            "What the user was shown of another person's decision (asked_to_compare in "
            "list_decisions): the question, dates, each option's route, "
            "the user's own preference and suggestions, and for_you: how "
            "each option fits the user's own plans, from their own data only."
        ),
        input_schema=_schema({"decision": CODE}, ("decision",)),
        scope="read",
        run=_get_shared,
        read_only=True,
    ),
    Tool(
        name="prefer_option",
        title="Say which option the user would go for",
        description=(
            "On someone else's decision the user was asked to compare: the option they "
            "would go for, with a short why. One at a time: a new one replaces the "
            "last; remove takes it back. The owner reads it in the user's name, so "
            "only when the user says so."
        ),
        input_schema=_schema(
            {
                "decision": CODE,
                "option_id": {"type": "integer"},
                "comment": {"type": "string", "maxLength": 200},
                "remove": {"type": "boolean"},
                "dry_run": DRY_RUN,
            },
            ("decision",),
        ),
        scope="write",
        read_only=False,
        run=_prefer,
        destructive=True,
    ),
    Tool(
        name="suggest_option",
        title="Suggest an option on someone else's decision",
        description=(
            "Put an option forward on a decision the user was asked to compare. The "
            "owner reads it in the user's name and decides whether to add it: agree "
            "the wording with the user first."
        ),
        input_schema=_schema(
            {
                "decision": CODE,
                "title": {"type": "string", "maxLength": 200},
                "note": {"type": "string", "maxLength": 300},
                "dry_run": DRY_RUN,
            },
            ("decision", "title"),
        ),
        scope="write",
        read_only=False,
        run=_suggest,
        destructive=True,
    ),
    Tool(
        name="answer_option_suggestion",
        title="Add or turn down a suggested option",
        description=(
            "On the user's own decision: make a suggestion from someone they compare "
            "with (comparing_together in get_decision) an option of theirs, or turn it "
            "down. The person who suggested it sees which."
        ),
        input_schema=_schema(
            {
                "decision": CODE,
                "suggestion_id": {"type": "integer"},
                "add": {"type": "boolean"},
                "dry_run": DRY_RUN,
            },
            ("decision", "suggestion_id", "add"),
        ),
        scope="write",
        read_only=False,
        run=_answer_suggestion,
        destructive=True,
    ),
]

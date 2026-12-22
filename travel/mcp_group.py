"""Connector tools for group trips.

An assistant sees a group trip as its user does at their role: the route,
tasks, ideas, shared bookings (never costs), budgets people chose to share,
and the recent feed without anyone the user has blocked. It can do what the
user could at that role: add to the route, tasks, ideas and feed, say which
stops they join, and (as organiser) invite people. Every rule is the web
app's own (travel.group); nothing here widens it.
"""

from django.contrib.auth import get_user_model

from . import group, pagedata_group, services
from .forms_group import IdeaForm, TaskForm
from .geocoding import get_or_create_place
from .mcp import (
    DRY_RUN,
    INVALID_PARAMS,
    RpcError,
    Tool,
    _date,
    _int,
    _place_or_error,
    _schema,
    _text,
)
from .models_group import TripIdea, TripMember, TripMessage, TripStop, TripTask


def _list(user, arguments: dict, channel: str = "mcp") -> dict:
    trips = []
    for trip in group.my_trips(user):
        me = group.membership(user, trip)
        trips.append(
            {
                "code": trip.code,
                "title": trip.title,
                "your_role": me.role,
                "dates": pagedata_group.trip_dates(trip),
                "members": group.joined(trip).count(),
                "your_open_tasks": trip.tasks.filter(assignee=user, done_at__isnull=True).count(),
                "unread_messages": group.unread(user, trip),
                "url": group.trip_url(trip),
            }
        )
    return {
        "group_trips": trips,
        "invitations": [
            {"code": m.trip.code, "trip": m.trip.title, "role": m.role, "url": group.join_url(m)}
            for m in group.invitations(user)
        ],
        "hint": "get_group_trip with a code gives the route, tasks, ideas and feed.",
    }


def _get(user, arguments: dict, channel: str = "mcp") -> dict:
    code = _text(arguments, "code")
    if not code:
        raise RpcError(INVALID_PARAMS, "code is required (from list_group_trips)")
    try:
        trip = group.get_trip(user, code)
    except (services.NotFound, ValueError) as exc:
        raise RpcError(INVALID_PARAMS, "No such group trip") from exc
    data = group.trip_dict(user, trip)
    data["roles"] = {
        TripMember.Role.ORGANISER: "runs the trip",
        TripMember.Role.MEMBER: "takes part",
        TripMember.Role.VIEWER: "reads only",
    }
    data["hint"] = (
        "Ids here go to add_group_stop, save_group_task, save_group_idea, "
        "join_group_stop and post_group_message. Shared costs are in "
        "get_group_costs; private budgets are never shown."
    )
    return data


# --- Writes --------------------------------------------------------------------


def _trip(user, arguments):
    code = _text(arguments, "code")
    if not code:
        raise RpcError(INVALID_PARAMS, "code is required (from list_group_trips)")
    try:
        return group.get_trip(user, code)
    except (services.NotFound, ValueError):
        raise RpcError(INVALID_PARAMS, "No such group trip") from None


def _one(model, trip, arguments, key):
    found = model.objects.filter(trip=trip, pk=_int(arguments, key, required=True)).first()
    if found is None:
        raise RpcError(INVALID_PARAMS, f"No such {key.removesuffix('_id')} on this trip")
    return found


def _place(query: str):
    found = _place_or_error(query)
    return get_or_create_place(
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


def _do(arguments, would: str, fn):
    """Run a change, or only say what it would do. A dry run runs nothing:
    several of these email other people, which can't be taken back."""
    if arguments.get("dry_run"):
        return {"dry_run": True, "would": would}
    try:
        return fn()
    except group.GroupError as exc:
        text = str(exc) or "That isn't allowed at your role on this trip."
        raise services.ServiceError(text, {"__all__": [text]}) from exc


def _form_errors(form):
    errors = {k: [str(e) for e in v] for k, v in form.errors.items()}
    raise services.ServiceError("Please fix these.", errors)


def _add_stop(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    query = _text(arguments, "place")
    if not query:
        raise RpcError(INVALID_PARAMS, "place is required")
    start, end = _date(arguments, "start_date"), _date(arguments, "end_date")
    if (start is None) != (end is None) or (start and end < start):
        raise RpcError(INVALID_PARAMS, "Give both dates, in order, or neither")

    def run():
        stop = group.add_stop(
            user, trip, _place(query), start, end, notes=_text(arguments, "notes")
        )
        return {"saved": "stop", "id": stop.pk, "place": str(stop.place), "url": _url(trip)}

    return _do(arguments, f"Add {query} to the route of “{trip.title}”.", run)


def _url(trip, tab: str = "") -> str:
    return group.trip_url(trip, tab)


def _save_task(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    task = _one(TripTask, trip, arguments, "task_id") if arguments.get("task_id") else None
    done = arguments.get("done")
    data = {
        "task-title": task.title if task else "",
        "task-notes": task.notes if task else "",
        "task-due": task.due.isoformat() if task and task.due else "",
        "task-assignee": task.assignee_id if task and task.assignee_id else "",
    }
    changed = False
    for key in ("title", "notes"):
        if key in arguments:
            data[f"task-{key}"], changed = _text(arguments, key), True
    if "due" in arguments:
        due = _date(arguments, "due")
        data["task-due"], changed = due.isoformat() if due else "", True
    if "assignee" in arguments:
        name = _text(arguments, "assignee").lstrip("@")
        who = get_user_model().objects.filter(username__iexact=name).first() if name else None
        if name and (who is None or not group.participants(trip).filter(user=who).exists()):
            raise RpcError(INVALID_PARAMS, "assignee must be the username of someone on the trip")
        data["task-assignee"], changed = who.pk if who else "", True
    if task is None and not data["task-title"]:
        raise RpcError(INVALID_PARAMS, "title is required for a new task")

    def run():
        saved = task
        if task is None or changed:
            form = TaskForm(data, trip=trip, instance=task)
            if not form.is_valid():
                _form_errors(form)
            saved = group.save_task(user, form)
        if isinstance(done, bool):
            group.toggle_task(user, saved, done)
        return {"saved": "task", "id": saved.pk, "title": saved.title, "url": _url(trip, "tasks")}

    what = "Add a task" if task is None else f"Change the task “{task.title}”"
    return _do(arguments, f"{what} on “{trip.title}”.", run)


def _post(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    text = _text(arguments, "text")
    if not text:
        raise RpcError(INVALID_PARAMS, "text is required")
    parent = _one(TripMessage, trip, arguments, "reply_to") if arguments.get("reply_to") else None

    def run():
        message = group.post(user, trip, text, parent)
        return {"saved": "message", "id": message.pk, "url": _url(trip, "feed")}

    return _do(
        arguments,
        f"Post to everyone on “{trip.title}”, in the user's name; people mentioned get an email.",
        run,
    )


def _save_idea(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    if arguments.get("idea_id"):
        idea = _one(TripIdea, trip, arguments, "idea_id")
        vote = arguments.get("vote")
        if not isinstance(vote, bool):
            raise RpcError(INVALID_PARAMS, "With idea_id, give vote: true or false")

        def run_vote():
            group.vote(user, idea, vote)
            return {"saved": "vote", "id": idea.pk, "votes": idea.voters.count()}

        return _do(
            arguments,
            f"{'Vote for' if vote else 'Withdraw the vote for'} “{idea.title}”.",
            run_vote,
        )
    title = _text(arguments, "title")
    if not title:
        raise RpcError(INVALID_PARAMS, "title is required for a new idea")
    query = _text(arguments, "place")

    def run():
        data = {"idea-title": title, "idea-notes": _text(arguments, "notes")}
        if query:
            data["idea-place_id"] = _place(query).pk
        form = IdeaForm(data, trip=trip)
        if not form.is_valid():
            _form_errors(form)
        idea = group.save_idea(user, form)
        return {"saved": "idea", "id": idea.pk, "url": _url(trip, "ideas")}

    return _do(arguments, f"Suggest “{title}” on “{trip.title}”.", run)


def _join_stop(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    stop = _one(TripStop, trip, arguments, "stop_id")
    going = arguments.get("going", True)
    if not isinstance(going, bool):
        raise RpcError(INVALID_PARAMS, "going must be true or false")
    to_plan = bool(arguments.get("add_to_my_plan"))

    def run():
        group.set_going(user, stop, going)
        out = {"saved": "going" if going else "not going", "stop": str(stop.place)}
        if going and to_plan:
            stay = group.stay_from_stop(user, stop)
            out["stay"] = {"id": stay.pk, "dates": f"{stay.start_date} to {stay.end_date}"}
        return out

    return _do(arguments, f"Say the user {'joins' if going else 'skips'} {stop.place}.", run)


def _invite(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    name, email = _text(arguments, "username").lstrip("@"), _text(arguments, "email")
    role = _text(arguments, "role") or TripMember.Role.MEMBER
    if bool(name) == bool(email):
        raise RpcError(INVALID_PARAMS, "Give a username or an email, one of them")
    if role not in (TripMember.Role.MEMBER, TripMember.Role.VIEWER):
        raise RpcError(INVALID_PARAMS, "role must be member or viewer")

    def run():
        if name:
            target = get_user_model().objects.filter(username__iexact=name).first()
            if target is None:
                raise group.GroupError("You can't invite that person.")
            group.invite_user(user, trip, target, role)
        else:
            group.invite_email(user, trip, email, role)
        return {"saved": "invitation", "to": name or email, "role": role, "url": _url(trip)}

    return _do(
        arguments,
        f"Email {name or email} an invitation to “{trip.title}” as {role}, in the user's name.",
        run,
    )


def _answer(user, arguments: dict, channel: str = "mcp") -> dict:
    code = _text(arguments, "code")
    accept = arguments.get("accept")
    if not isinstance(accept, bool):
        raise RpcError(INVALID_PARAMS, "accept must be true or false")
    member = next((m for m in group.invitations(user) if m.trip.code == code), None)
    if member is None:
        raise RpcError(INVALID_PARAMS, "No invitation to that trip (see list_group_trips)")

    def run():
        if accept:
            group.accept(user, member)
            return {"saved": "joined", "trip": member.trip.title, "url": _url(member.trip)}
        group.decline(user, member)
        return {"saved": "declined", "trip": member.trip.title}

    return _do(arguments, f"{'Join' if accept else 'Decline'} “{member.trip.title}”.", run)


TRIP = {"type": "string", "description": "The group trip's code, from list_group_trips"}
DAY = {"type": "string", "description": "A date like 2027-03-06"}
ROLES = (
    " Works at the user's role on the trip: view-only members can't add things, and "
    "only the organiser invites. Other members see it straight away, in the user's name."
)


TOOLS = [
    Tool(
        name="list_group_trips",
        title="Your group trips",
        description=(
            "Trips the user plans together with other people, with their role on "
            "each (organiser, member or viewer), their open tasks and unread "
            "messages, and any invitations waiting for an answer."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_list,
    ),
    Tool(
        name="get_group_trip",
        title="One group trip",
        description=(
            "A group trip as the user sees it: members, the route in order with "
            "who joins each stop, tasks, ideas and votes, bookings members chose "
            "to share (when, where, reference; never cost), who still has no "
            "transport or bed, shared budgets, and recent messages. Other "
            "members' private budgets and plans are not included."
        ),
        input_schema=_schema({"code": {"type": "string"}}, required=("code",)),
        scope="read",
        run=_get,
    ),
    Tool(
        name="add_group_stop",
        title="Add a stop to a group trip",
        description="Add a place to a group trip's route, with dates if known." + ROLES,
        input_schema=_schema(
            {
                "code": TRIP,
                "place": {"type": "string"},
                "start_date": DAY,
                "end_date": DAY,
                "notes": {"type": "string"},
                "dry_run": DRY_RUN,
            },
            ("code", "place"),
        ),
        scope="write",
        read_only=False,
        run=_add_stop,
    ),
    Tool(
        name="save_group_task",
        title="Add, change or tick a group trip task",
        description=(
            "Add a task to a group trip (title, and optionally who by username, a due "
            "date, notes), or with task_id change one or tick it off (done)." + ROLES
        ),
        input_schema=_schema(
            {
                "code": TRIP,
                "task_id": {"type": "integer"},
                "title": {"type": "string"},
                "assignee": {"type": "string", "description": "Username; empty for anyone"},
                "due": DAY,
                "notes": {"type": "string"},
                "done": {"type": "boolean"},
                "dry_run": DRY_RUN,
            },
            ("code",),
        ),
        scope="write",
        read_only=False,
        run=_save_task,
    ),
    Tool(
        name="post_group_message",
        title="Write in a group trip's feed",
        description=(
            "Post a message to everyone on a group trip, or reply to one (reply_to). "
            "It is sent as the user, so write what they asked for and confirm the "
            "wording first; @username emails that person." + ROLES
        ),
        input_schema=_schema(
            {
                "code": TRIP,
                "text": {"type": "string"},
                "reply_to": {"type": "integer", "description": "A message id from the feed"},
                "dry_run": DRY_RUN,
            },
            ("code", "text"),
        ),
        scope="write",
        read_only=False,
        run=_post,
    ),
    Tool(
        name="save_group_idea",
        title="Suggest or vote on a group trip idea",
        description=(
            "Suggest an idea for a group trip (title, notes, optionally a place), or "
            "with idea_id vote for it or withdraw the vote." + ROLES
        ),
        input_schema=_schema(
            {
                "code": TRIP,
                "idea_id": {"type": "integer"},
                "vote": {"type": "boolean"},
                "title": {"type": "string"},
                "notes": {"type": "string"},
                "place": {"type": "string"},
                "dry_run": DRY_RUN,
            },
            ("code",),
        ),
        scope="write",
        read_only=False,
        run=_save_idea,
    ),
    Tool(
        name="join_group_stop",
        title="Join or skip a stop on a group trip",
        description=(
            "Say whether the user joins one stop of a group trip. add_to_my_plan "
            "also makes a stay in their own plan with the stop's dates."
        ),
        input_schema=_schema(
            {
                "code": TRIP,
                "stop_id": {"type": "integer"},
                "going": {"type": "boolean", "default": True},
                "add_to_my_plan": {"type": "boolean", "default": False},
                "dry_run": DRY_RUN,
            },
            ("code", "stop_id"),
        ),
        scope="write",
        read_only=False,
        run=_join_stop,
    ),
    Tool(
        name="invite_to_group_trip",
        title="Invite someone to a group trip",
        description=(
            "As the trip's organiser, invite someone the user follows (username) or "
            "anyone by email. This emails that person in the user's name, so ask "
            "first. They see nothing until they accept; without an account, the "
            "invitation lets them make one."
        ),
        input_schema=_schema(
            {
                "code": TRIP,
                "username": {"type": "string"},
                "email": {"type": "string"},
                "role": {"type": "string", "enum": ["member", "viewer"], "default": "member"},
                "dry_run": DRY_RUN,
            },
            ("code",),
        ),
        scope="write",
        read_only=False,
        run=_invite,
    ),
    Tool(
        name="answer_group_invitation",
        title="Accept or decline a group trip invitation",
        description=(
            "Join or decline a group trip the user was invited to (the invitations "
            "in list_group_trips). Joining shares nothing from their own account."
        ),
        input_schema=_schema(
            {"code": TRIP, "accept": {"type": "boolean"}, "dry_run": DRY_RUN},
            ("code", "accept"),
        ),
        scope="write",
        read_only=False,
        run=_answer,
    ),
]

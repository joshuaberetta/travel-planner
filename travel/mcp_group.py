"""Connector tools for group trips.

An assistant sees a group trip as its user does at their role: the route,
tasks, ideas, shared bookings (never costs), budgets people chose to share,
and the recent feed without anyone the user has blocked. It can do what the
user could at that role: add to the route, tasks, ideas and feed, say which
stops they join, and (as organiser) invite people. Every rule is the web
app's own (travel.group); nothing here widens it.
"""

from django.contrib.auth import get_user_model
from django.urls import reverse

from . import group, group_assistant, pagedata_group, services, trips
from .forms_group import IdeaForm, TaskForm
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
from .models import Booking
from .models_assistant import TripProposal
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
        TripMember.Role.ORGANISER: "runs the trip, which is theirs",
        TripMember.Role.CO_ORGANISER: "runs it too; can't end it, hand it over or choose "
        "co-organisers",
        TripMember.Role.MEMBER: "takes part",
        TripMember.Role.VIEWER: "reads only",
    }
    if group.can_manage(user, trip):
        data["invitations_waiting"] = [
            {
                "to": m.user.get_username() if m.user_id else m.email or "a link",
                "role": m.role,
                "invitation_id": m.pk,
            }
            for m in group.pending(trip)
        ]
    data["usernames"] = {
        m.user.get_username(): m.user.person.name
        for m in group.joined(trip).select_related("user__person")
    }
    data["proposals_waiting"] = [
        {
            "id": p.pk,
            "summary": p.summary,
            "you_can_approve": group.can_post(user, trip) and not group_assistant.approver(user, p),
        }
        for p in TripProposal.objects.filter(ask__trip=trip, status=TripProposal.Status.OPEN)
    ]
    data["hint"] = (
        "Ids here go to add_group_stop, change_group_stop, save_group_task, "
        "save_group_idea, join_group_stop and post_group_message; usernames go to "
        "manage_group_member. proposals_waiting are changes the trip's built-in "
        "assistant suggested: answer_group_proposal approves or declines one. "
        "Shared costs are in get_group_costs; private budgets are never shown."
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
        return {
            "saved": "stop",
            "id": stop.pk,
            "place": str(stop.place),
            "url": _stop_url(trip, stop),
        }

    return _do(arguments, f"Add {query} to the route of “{trip.title}”.", run)


def _url(trip, tab: str = "") -> str:
    return group.trip_url(trip, tab)


def _stop_url(trip, stop) -> str:
    return reverse("travel:group_stop", args=[trip.code, stop.pk])


def _task_url(trip, task) -> str:
    return reverse("travel:group_task", args=[trip.code, task.pk])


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
    if arguments.get("delete"):
        if task is None:
            raise RpcError(INVALID_PARAMS, "delete needs a task_id")

        def run_delete():
            group.delete_task(user, task)
            return {"deleted": "task", "id": task.pk, "title": task.title}

        return _do(arguments, f"Delete the task “{task.title}” from “{trip.title}”.", run_delete)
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
        return {
            "saved": "task",
            "id": saved.pk,
            "title": saved.title,
            "url": _task_url(trip, saved),
        }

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
        decision = _text(arguments, "decision")
        if decision:
            return _decide_idea(user, arguments, trip, idea, decision)
        vote = arguments.get("vote")
        if not isinstance(vote, bool):
            raise RpcError(INVALID_PARAMS, "With idea_id, give vote (true or false) or decision")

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


def _decide_idea(user, arguments, trip, idea, decision: str) -> dict:
    if decision not in ("accept", "drop", "reopen"):
        raise RpcError(INVALID_PARAMS, "decision must be accept, drop or reopen")

    def run():
        out = {"saved": "idea", "id": idea.pk, "decision": decision, "url": _url(trip, "ideas")}
        if decision == "accept":
            stop = group.accept_idea(user, idea)
            out["stop"] = {"id": stop.pk, "place": str(stop.place)}
        elif decision == "drop":
            group.drop_idea(user, idea)
        else:
            group.reopen_idea(user, idea)
        return out

    would = {
        "accept": f"Add “{idea.title}” to the route of “{trip.title}” as a stop.",
        "drop": f"Drop the idea “{idea.title}”.",
        "reopen": f"Open the idea “{idea.title}” for votes again.",
    }
    return _do(arguments, would[decision], run)


def _start(user, arguments: dict, channel: str = "mcp") -> dict:
    try:
        trip = trips.get_trip(user, _int(arguments, "trip_id", required=True))
    except services.NotFound:
        raise RpcError(INVALID_PARAMS, "No trip of yours with that id (see list_trips)") from None
    copy = arguments.get("copy_stays", True) is not False

    def run():
        group.start(user, trip, copy)
        return {
            "saved": "group trip",
            "code": trip.code,
            "stops": trip.stops.count(),
            "url": _url(trip),
            "next": "invite_to_group_trip brings the others in; nobody sees it until they accept.",
        }

    if trip.shared:
        return {"saved": "unchanged", "code": trip.code, "url": _url(trip)}
    return _do(
        arguments,
        f"Make “{trip.title}” a group trip. Members will see its route, tasks, ideas and "
        "feed, never the user's notes, costs or other plans.",
        run,
    )


def _change_stop(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    stop = _one(TripStop, trip, arguments, "stop_id")
    action = _text(arguments, "action") or "change"
    where = stop.place.city or stop.place.name
    if action in ("move_up", "move_down"):

        def run_move():
            group.move_stop(user, stop, action.removeprefix("move_"))
            order = [str(s.place) for s in trip.stops.all()]
            return {"saved": "route", "order": order, "url": _url(trip)}

        return _do(arguments, f"Move {where} one place {action[5:]} the route.", run_move)
    if action == "delete":

        def run_delete():
            group.delete_stop(user, stop)
            return {"deleted": "stop", "id": stop.pk, "place": where, "url": _url(trip)}

        return _do(arguments, f"Take {where} off the route of “{trip.title}”.", run_delete)
    if action != "change":
        raise RpcError(INVALID_PARAMS, "action must be change, move_up, move_down or delete")
    query = _text(arguments, "place")
    dates = None
    if "start_date" in arguments or "end_date" in arguments:
        start, end = _date(arguments, "start_date"), _date(arguments, "end_date")
        if (start is None) != (end is None) or (start and end < start):
            raise RpcError(INVALID_PARAMS, "Give both dates, in order, or both empty")
        dates = (start, end)
    notes = _text(arguments, "notes") if "notes" in arguments else None
    if not query and dates is None and notes is None:
        raise RpcError(INVALID_PARAMS, "Give a place, dates or notes to change")

    def run():
        saved = group.change_stop(user, stop, _place(query) if query else None, dates, notes)
        return {
            "saved": "stop",
            "id": saved.pk,
            "place": str(saved.place),
            "dates": group.stop_dates(saved),
            "url": _stop_url(trip, saved),
        }

    return _do(arguments, f"Change the stop {where} on “{trip.title}”.", run)


def _member(trip, arguments) -> TripMember:
    name = _text(arguments, "username").lstrip("@")
    rows = TripMember.objects.filter(trip=trip).exclude(status=TripMember.Status.LEFT)
    if arguments.get("invitation_id"):
        found = rows.filter(pk=_int(arguments, "invitation_id")).first()
    elif name:
        found = rows.filter(user__username__iexact=name).first()
    else:
        raise RpcError(INVALID_PARAMS, "Give a username, or an invitation_id from get_group_trip")
    if found is None:
        raise RpcError(INVALID_PARAMS, "Nobody like that on this trip")
    return found


def _manage_member(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    member = _member(trip, arguments)
    action = _text(arguments, "action")
    who = member.user.person.name if member.user_id else member.email or "that invitation"
    actions = {
        "remove": (
            f"Remove {who} from “{trip.title}”. They lose access at once.",
            lambda: group.remove(user, trip, member),
        ),
        "make_member": (
            f"Let {who} take part in “{trip.title}”.",
            lambda: group.set_role(user, trip, member, TripMember.Role.MEMBER),
        ),
        "make_co_organiser": (
            f"Make {who} a co-organiser of “{trip.title}”: they can change any stop, task or "
            "idea, and invite and remove people. They get a message and an email about it.",
            lambda: group.set_role(user, trip, member, TripMember.Role.CO_ORGANISER),
        ),
        "make_viewer": (
            f"Make {who} view-only on “{trip.title}”.",
            lambda: group.set_role(user, trip, member, TripMember.Role.VIEWER),
        ),
        "cancel_invitation": (
            f"Cancel the invitation to {who}.",
            lambda: group.cancel_invitation(user, member),
        ),
        "hand_over": (
            f"Hand “{trip.title}” over to {who}: they become its organiser and owner, and "
            "the user stays on as a member. Only they can hand it back.",
            lambda: group.hand_over(user, trip, member),
        ),
    }
    if action not in actions:
        raise RpcError(INVALID_PARAMS, f"action must be one of {', '.join(actions)}")
    would, fn = actions[action]

    def run():
        fn()
        return {"saved": action, "who": who, "url": _url(trip, "people")}

    return _do(arguments, would, run)


def _leave(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    end = bool(arguments.get("end_for_everyone"))

    def run():
        if end:
            group.stop_sharing(user, trip)
            return {"saved": "ended", "trip": trip.title}
        group.leave(user, trip)
        return {"saved": "left", "trip": trip.title}

    would = (
        f"End “{trip.title}” as a group trip: every member loses access at once. It stays "
        "the user's own trip, and what was written comes back if it is shared again."
        if end
        else f"Take the user off “{trip.title}”. Their own stays and bookings stay theirs."
    )
    return _do(arguments, would, run)


def _share_booking(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    booking = Booking.objects.filter(
        owner=user, pk=_int(arguments, "booking_id", required=True)
    ).first()
    if booking is None:
        raise RpcError(INVALID_PARAMS, "No booking of yours with that id (see list_bookings)")
    share = arguments.get("share", True) is not False
    names = arguments.get("for_usernames") or []
    if not isinstance(names, list):
        raise RpcError(INVALID_PARAMS, "for_usernames must be a list of usernames")
    wanted = {str(n).lstrip("@").lower() for n in names}
    members = [
        m for m in group.participants(trip).select_related("user")
        if m.user.get_username().lower() in wanted
    ]  # fmt: skip
    if len(members) != len(wanted):
        raise RpcError(INVALID_PARAMS, "for_usernames must be people travelling on this trip")

    def run():
        if share:
            group.share_booking(user, trip, booking, [m.pk for m in members])
        else:
            group.unshare_booking(user, trip, booking)
        return {
            "saved": "shared" if share else "hidden again",
            "booking": booking.label,
            "url": _url(trip, "bookings"),
        }

    would = (
        f"Show “{booking.label}” to everyone on “{trip.title}”: when, where and the "
        "reference, never the cost."
        if share
        else f"Hide “{booking.label}” from “{trip.title}” again."
    )
    return _do(arguments, would, run)


def _proposal(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    approve = arguments.get("approve")
    if not isinstance(approve, bool):
        raise RpcError(INVALID_PARAMS, "approve must be true or false")
    found = TripProposal.objects.filter(
        ask__trip=trip, pk=_int(arguments, "proposal_id", required=True)
    ).first()
    if found is None:
        raise RpcError(INVALID_PARAMS, "No such proposal on this trip")

    def run():
        group_assistant.decide(user, found, approve)
        return {"saved": "approved" if approve else "declined", "proposal": found.summary}

    verb = "Approve, and make the change in the user's name" if approve else "Decline"
    return _do(arguments, f"{verb}: {found.summary}", run)


def _delete_message(user, arguments: dict, channel: str = "mcp") -> dict:
    trip = _trip(user, arguments)
    message = _one(TripMessage, trip, arguments, "message_id")

    def run():
        group.delete_message(user, message)
        return {"deleted": "message", "id": message.pk, "url": _url(trip, "feed")}

    return _do(arguments, f"Delete a message from the feed of “{trip.title}”.", run)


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
    "only the organiser and co-organisers invite. Other members see it straight away, "
    "in the user's name."
)


TOOLS = [
    Tool(
        name="list_group_trips",
        title="Your group trips",
        description=(
            "Trips the user plans together with other people, with their role on "
            "each (organiser, co_organiser, member or viewer), their open tasks and unread "
            "messages, and any invitations waiting for an answer."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_list,
        read_only=True,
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
        read_only=True,
    ),
    Tool(
        name="add_group_stop",
        title="Add a stop to a group trip",
        description="Add a place to a group trip's route, with dates if known." + ROLES,
        input_schema=_schema(
            {
                "code": TRIP,
                "place": {"type": "string"},
                **PLACE_HINTS,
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
            "date, notes), or with task_id change one, tick it off (done) or delete it "
            "(delete; an organiser or whoever added it)." + ROLES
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
                "delete": {"type": "boolean"},
                "dry_run": DRY_RUN,
            },
            ("code",),
        ),
        scope="write",
        read_only=False,
        run=_save_task,
        destructive=True,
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
        destructive=True,
    ),
    Tool(
        name="save_group_idea",
        title="Suggest or vote on a group trip idea",
        description=(
            "Suggest an idea for a group trip (title, notes, optionally a place), or "
            "with idea_id vote for it or withdraw the vote. decision settles one: "
            "accept (an organiser: an idea with a place becomes a stop), drop (an organiser, or "
            "the user's own idea) or reopen (an organiser)." + ROLES
        ),
        input_schema=_schema(
            {
                "code": TRIP,
                "idea_id": {"type": "integer"},
                "vote": {"type": "boolean"},
                "decision": {"type": "string", "enum": ["accept", "drop", "reopen"]},
                "title": {"type": "string"},
                "notes": {"type": "string"},
                "place": {"type": "string"},
                **PLACE_HINTS,
                "dry_run": DRY_RUN,
            },
            ("code",),
        ),
        scope="write",
        read_only=False,
        run=_save_idea,
        destructive=True,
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
        destructive=True,
    ),
    Tool(
        name="invite_to_group_trip",
        title="Invite someone to a group trip",
        description=(
            "As an organiser or co-organiser of the trip, invite someone the "
            "user follows (username) or anyone by email. This emails that person in the "
            "user's name, so ask first. They see nothing until they accept; without an account, "
            "the invitation lets them make one."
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
        destructive=True,
        open_world=True,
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
        destructive=True,
    ),
    Tool(
        name="start_group_trip",
        title="Turn a trip into a group trip",
        description=(
            "Make one of the user's own trips (trip_id from list_trips; make one with "
            "save_trip first) a group trip they organise. With copy_stays their stays in "
            "it become the first stops: place and dates only. Members will see the route, "
            "tasks, ideas and feed, never the user's notes, costs or other plans. Nobody "
            "is told until they are invited. Starting one needs the Plus plan."
        ),
        input_schema=_schema(
            {
                "trip_id": {"type": "integer"},
                "copy_stays": {"type": "boolean", "default": True},
                "dry_run": DRY_RUN,
            },
            ("trip_id",),
        ),
        scope="write",
        read_only=False,
        run=_start,
    ),
    Tool(
        name="change_group_stop",
        title="Change, move or remove a stop on a group trip",
        description=(
            "Change a stop's place, dates or notes (action change, the default; empty "
            "dates mean not known yet), move it one place up or down the route "
            "(organisers), or take it off the route (delete). Changing or removing is for "
            "an organiser, a co-organiser or whoever added the stop. Other "
            "members see it straight away."
        ),
        input_schema=_schema(
            {
                "code": TRIP,
                "stop_id": {"type": "integer"},
                "action": {
                    "type": "string",
                    "enum": ["change", "move_up", "move_down", "delete"],
                    "default": "change",
                },
                "place": {"type": "string"},
                **PLACE_HINTS,
                "start_date": DAY,
                "end_date": DAY,
                "notes": {"type": "string"},
                "dry_run": DRY_RUN,
            },
            ("code", "stop_id"),
        ),
        scope="write",
        read_only=False,
        destructive=True,
        run=_change_stop,
    ),
    Tool(
        name="manage_group_member",
        title="Manage who is on a group trip",
        description=(
            "As the trip's organiser or a co-organiser: remove someone, make them a member or "
            "view-only, "
            "cancel an invitation not yet accepted (invitation_id from get_group_trip, or "
            "their username). Only the organiser, whose trip it is: make someone a "
            "co-organiser, who then runs it too (several are allowed; make_member takes it "
            "back; they are told by email), remove a co-organiser, or hand the whole trip "
            "over to another member, who becomes its organiser and owner. Removing and "
            "handing over can't be undone from here, so preview with dry_run, and only "
            "when the user asks for exactly that."
        ),
        input_schema=_schema(
            {
                "code": TRIP,
                "username": {"type": "string"},
                "invitation_id": {"type": "integer"},
                "action": {
                    "type": "string",
                    "enum": [
                        "remove",
                        "make_member",
                        "make_co_organiser",
                        "make_viewer",
                        "cancel_invitation",
                        "hand_over",
                    ],
                },
                "dry_run": DRY_RUN,
            },
            ("code", "action"),
        ),
        scope="write",
        read_only=False,
        destructive=True,
        run=_manage_member,
    ),
    Tool(
        name="leave_group_trip",
        title="Leave or end a group trip",
        description=(
            "Take the user off a group trip they joined; their own stays and bookings "
            "stay theirs. The organiser can't leave: they hand the trip over first "
            "(manage_group_member) or, with end_for_everyone, make it private again, "
            "which removes every member's access at once. Only when the user asks."
        ),
        input_schema=_schema(
            {
                "code": TRIP,
                "end_for_everyone": {"type": "boolean", "default": False},
                "dry_run": DRY_RUN,
            },
            ("code",),
        ),
        scope="write",
        read_only=False,
        destructive=True,
        run=_leave,
    ),
    Tool(
        name="share_group_booking",
        title="Show a booking to a group trip",
        description=(
            "Show one of the user's own bookings (booking_id from list_bookings) to a "
            "group trip, optionally saying who it is for (for_usernames; nobody named "
            "means everyone). Members see when, where and the reference, never the cost, notes "
            "or documents. share false hides it again."
        ),
        input_schema=_schema(
            {
                "code": TRIP,
                "booking_id": {"type": "integer"},
                "share": {"type": "boolean", "default": True},
                "for_usernames": {"type": "array", "items": {"type": "string"}},
                "dry_run": DRY_RUN,
            },
            ("code", "booking_id"),
        ),
        scope="budget",
        read_only=False,
        run=_share_booking,
        destructive=True,
    ),
    Tool(
        name="answer_group_proposal",
        title="Approve or decline a proposed change to a group trip",
        description=(
            "The trip's built-in assistant proposes changes to the route for a member to "
            "approve (proposals_waiting in get_group_trip). Approving makes the change in "
            "the user's name, at their role; declining leaves the trip as it is. Only on "
            "the user's say-so."
        ),
        input_schema=_schema(
            {
                "code": TRIP,
                "proposal_id": {"type": "integer"},
                "approve": {"type": "boolean"},
                "dry_run": DRY_RUN,
            },
            ("code", "proposal_id", "approve"),
        ),
        scope="write",
        read_only=False,
        run=_proposal,
        destructive=True,
    ),
    Tool(
        name="delete_group_message",
        title="Delete a message from a group trip's feed",
        description=(
            "Delete one of the user's own messages from a group trip's feed (message_id "
            "from get_group_trip); an organiser can delete anyone's."
        ),
        input_schema=_schema(
            {"code": TRIP, "message_id": {"type": "integer"}, "dry_run": DRY_RUN},
            ("code", "message_id"),
        ),
        scope="write",
        read_only=False,
        destructive=True,
        run=_delete_message,
    ),
]

"""Connector tools for the bucket list: adventures for someday, who would
join, and turning one into a trip.

An invitation and an offer to join are read by another person, in the
user's name, and opening an adventure shows it to the user's followers:
each of those tools has a dry run, and the server's instructions ask the
assistant to confirm first.
"""

from django.contrib.auth import get_user_model
from django.utils import timezone

from . import bucket, bucket_research, notify, services
from .forms_bucket import AdventureForm
from .mcp import DRY_RUN, INVALID_PARAMS, RpcError, Tool, _date, _int, _schema, _text
from .models_bucket import Adventure, AdventureResearch
from .pages import url
from .services import ServiceError, preview

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def _checked(fn):
    """Run a change, turning the service's own errors into the connector's."""
    try:
        return fn()
    except (bucket.BucketError, bucket.group.GroupError) as exc:
        raise ServiceError(str(exc), {"__all__": [str(exc)]}) from exc


def _run(arguments: dict, change, after=None) -> dict:
    """`change` writes and returns (answer, made). In a dry run it is rolled
    back; otherwise `after` (an email) follows it."""
    if arguments.get("dry_run"):
        return {"dry_run": True, **preview(lambda: _checked(change)[0])}
    out, made = _checked(change)
    if after is not None and made is not None:
        after(made)
    return {"dry_run": False, **out}


def _row(a: Adventure, user) -> dict:
    own = a.owner_id == user.pk
    row = {
        "id": a.code,
        "title": a.title,
        "notes": a.notes,
        "link": a.link,
        "place": str(a.place) if a.place_id else "",
        "best_months": [MONTHS[m - 1] for m in a.month_list],
        "days": a.days,
        "year": a.year,
        "status": a.status,
        "open_to_friends": a.openness == Adventure.Openness.FRIENDS,
        "people": [
            {
                "name": i.user.person.name,
                "username": i.user.username,
                "status": i.status,
                "note": i.note,
            }
            for i in bucket.people(a, user)
        ],
        "url": url("adventure_detail", a.code),
    }
    research = bucket_research.for_page(a, user)
    if research:
        row["research"] = {
            **(research["data"] or {}),
            "researched_on": research["when"],
            "waiting": research["pending"],
        }
    if own:
        if a.trip_id:
            row["trip"] = {"id": a.trip.code, "title": a.trip.title, "group": a.trip.shared}
    else:
        row["by"] = {"name": a.owner.person.name, "username": a.owner.username}
        row["your_answer"] = bucket.my_answer(a, user) or "none"
    if a.status != Adventure.Status.DONE:
        row["fits_your_plans"] = [
            {
                "start": f["start"].isoformat(),
                "end": f["end"].isoformat(),
                "days": f["days"],
                "after": f["after"],
                "before": f["before"],
            }
            for f in bucket.fits(user, a)
        ]
    return row


def _get(user, arguments, mine=False) -> Adventure:
    code = _text(arguments, "id")
    if not code:
        raise RpcError(INVALID_PARAMS, "id is required")
    try:
        return (bucket.get_mine if mine else bucket.get)(user, code)
    except services.NotFound as exc:
        raise ServiceError(str(exc), {"id": [str(exc)]}) from exc


def _fresh(user, a: Adventure) -> Adventure:
    return bucket.mine(user).get(pk=a.pk)


def _list(user, arguments: dict, channel: str = "mcp") -> dict:
    return {
        "yours": [_row(a, user) for a in bucket.mine(user)],
        "from_friends": [_row(a, user) for a in bucket.from_friends(user)],
        "seen_by_when_open": bucket.audience(user),
        "url": url("bucket"),
        "hint": (
            "Adventures have no dates: fits_your_plans lists open stretches in the "
            "user's own plans that are long enough and in a month that suits. "
            "your_answer invited means the owner asked the user along and is "
            "waiting. plan_adventure turns one of the user's own into a trip."
        ),
    }


def _months(arguments: dict) -> list[str] | None:
    value = arguments.get("best_months")
    if value is None:
        return None
    if not isinstance(value, list):
        raise RpcError(INVALID_PARAMS, "best_months is a list like ['oct', 'nov']")
    out = []
    for m in value:
        key = str(m).strip().lower()[:3]
        if key in MONTHS:
            out.append(str(MONTHS.index(key) + 1))
        elif key.isdigit() and 1 <= int(key) <= 12:
            out.append(str(int(key)))
        else:
            raise RpcError(INVALID_PARAMS, f"Don't know the month {m!r}")
    return out


def _save(user, arguments: dict, channel: str = "mcp") -> dict:
    instance = _get(user, arguments, mine=True) if arguments.get("id") else None
    if instance is None and not _text(arguments, "title"):
        raise RpcError(INVALID_PARAMS, "title is required for a new adventure")
    form = AdventureForm(instance=instance)
    data = {k: v for k, v in form.initial.items() if v is not None}
    if instance is not None:
        for name in ("title", "notes", "link", "days", "year", "openness"):
            value = getattr(instance, name)
            if value not in (None, ""):
                data[name] = value
    else:
        data["openness"] = Adventure.Openness.PRIVATE
    for name in ("title", "notes", "link"):
        if name in arguments:
            data[name] = _text(arguments, name)
    for name in ("days", "year"):
        if name in arguments:
            data[name] = _int(arguments, name) or ""
    months = _months(arguments)
    if months is not None:
        data["months"] = months
    if isinstance(arguments.get("open_to_friends"), bool):
        data["openness"] = (
            Adventure.Openness.FRIENDS
            if arguments["open_to_friends"]
            else Adventure.Openness.PRIVATE
        )
    if "place" in arguments:
        for key in [k for k in data if k.startswith("place_")]:
            del data[key]
        place = _text(arguments, "place")
        if place:
            fields, _label = services.place_fields(place)
            data.update(fields)
    done = arguments.get("done")

    def change():
        bound = AdventureForm(data, instance=instance)
        if not bound.is_valid():
            raise ServiceError("Please fix the fields.", services._errors(bound))
        saved = bucket.save(user, bound)
        if isinstance(done, bool):
            bucket.set_done(user, saved, done)
        return {"adventure": _row(_fresh(user, saved), user)}, None

    return _run(arguments, change)


def _delete(user, arguments: dict, channel: str = "mcp") -> dict:
    a = _get(user, arguments, mine=True)
    if arguments.get("dry_run"):
        return {"dry_run": True, "would_delete": a.title}
    title = a.title
    a.delete()
    return {"dry_run": False, "deleted": title}


def _research(user, arguments: dict, channel: str = "mcp") -> dict:
    """Ask Vagemo's own research agent, or store what the assistant found."""
    a = _get(user, arguments, mine=True)
    found = arguments.get("research")
    try:
        if not isinstance(found, dict):
            bucket_research.request(user, a)
            return {"asked": True, "note": "Runs within the hour; list_bucket_list has it then."}
        data = bucket_research.clean(found)
    except bucket_research.ResearchError as exc:
        raise ServiceError(str(exc)) from exc
    row, _made = AdventureResearch.objects.get_or_create(adventure=a)
    row.data, row.researched_at, row.requested_at, row.error = data, timezone.now(), None, ""
    row.save()
    return {"saved": True, "adventure": _row(_fresh(user, a), user)}


def _invite(user, arguments: dict, channel: str = "mcp") -> dict:
    a = _get(user, arguments, mine=True)
    name = _text(arguments, "username").lstrip("@")
    remove = bool(arguments.get("remove"))
    target = get_user_model().objects.filter(username__iexact=name).first() if name else None

    def change():
        if target is None:
            raise bucket.BucketError("You can't invite that person.")
        if remove:
            bucket.remove_person(user, a, target.pk)
            return {"adventure": _row(_fresh(user, a), user)}, None
        row = bucket.invite(user, a, target)
        return {"adventure": _row(_fresh(user, a), user)}, row

    return _run(arguments, change, notify.adventure_invited)


def _answer(user, arguments: dict, channel: str = "mcp") -> dict:
    a = _get(user, arguments)
    joining = arguments.get("join")
    if not isinstance(joining, bool):
        raise RpcError(INVALID_PARAMS, "join is true or false")

    def change():
        row, tell = bucket.answer(user, a, joining, _text(arguments, "note"))
        return {"your_answer": row.status if row else "none", "title": a.title}, (
            row if tell else None
        )

    return _run(arguments, change, notify.adventure_joined)


def _plan(user, arguments: dict, channel: str = "mcp") -> dict:
    a = _get(user, arguments, mine=True)
    start, end = _date(arguments, "start"), _date(arguments, "end")
    together = bool(arguments.get("group_trip"))

    def change():
        trip, invited = bucket.plan(user, a, start, end, together, channel)
        return {
            "trip": {
                "id": trip.code,
                "title": trip.title,
                "group": trip.shared,
                "url": url("group_trip" if trip.shared else "trip_detail", trip.code),
            },
            "invited": [u.username for u in invited],
            "adventure": _row(_fresh(user, a), user),
        }, None

    if arguments.get("dry_run") and together:
        # A real run emails each person invited; a rolled-back one must not.
        return {
            "dry_run": True,
            "would_make": {"title": a.title, "group": True},
            "would_invite": [i.user.username for i in bucket.joiners(_fresh(user, a))],
        }
    return _run(arguments, change)


TEXT = {"type": "string"}
ID = {"type": "string", "description": "The adventure's id, from list_bucket_list"}

TOOLS = [
    Tool(
        name="list_bucket_list",
        title="The bucket list: adventures for someday",
        description=(
            "Trips the user would like to make one day, with no dates yet, and who "
            "would join; friends' open adventures and invitations waiting for the "
            "user; and, for each, open stretches in the user's plans where it could "
            "fit. Private unless the user opened one to friends."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_list,
    ),
    Tool(
        name="save_adventure",
        title="Add or change an adventure on the bucket list",
        description=(
            "With id it changes one of the user's adventures, giving only what "
            "changes; without, it adds one (title needed). place is a name to look "
            "up (a country or region is fine; empty clears it). best_months are the "
            "months it suits, days about how long, year the year aimed for. "
            "open_to_friends shows it to the people the user lets follow them at "
            "Location level or above, who can then say they'd join: set it only "
            "when the user asks. done marks it done."
        ),
        input_schema=_schema(
            {
                "id": ID,
                "title": {"type": "string", "maxLength": 200},
                "notes": TEXT,
                "place": TEXT,
                "link": TEXT,
                "best_months": {"type": "array", "items": {"type": "string", "enum": MONTHS}},
                "days": {"type": "integer", "minimum": 1},
                "year": {"type": "integer"},
                "open_to_friends": {"type": "boolean"},
                "done": {"type": "boolean"},
                "dry_run": DRY_RUN,
            }
        ),
        scope="write",
        read_only=False,
        idempotent=True,
        run=_save,
    ),
    Tool(
        name="delete_adventure",
        title="Delete an adventure from the bucket list",
        description=(
            "Remove one of the user's adventures for good, with who would join. A "
            "trip already made from it stays. Confirm with the user first."
        ),
        input_schema=_schema({"id": ID, "dry_run": DRY_RUN}, ("id",)),
        scope="write",
        read_only=False,
        destructive=True,
        run=_delete,
    ),
    Tool(
        name="research_adventure",
        title="Research an adventure on the bucket list",
        description=(
            "Research on one of the user's adventures: when to go, what it costs, "
            "who to contact, paperwork and risks, with sources. Without research it "
            "asks Vagemo's own research agent (paid plans, within the hour, counted "
            "against the user's monthly research). With research it stores what you "
            "found yourself, which costs the user nothing: write in your own words, "
            "give the sources you read, and only contacts whose website you opened."
        ),
        input_schema=_schema(
            {"id": ID, "research": bucket_research.RESEARCH_TOOL["input_schema"]}, ("id",)
        ),
        scope="write",
        read_only=False,
        idempotent=True,
        run=_research,
    ),
    Tool(
        name="invite_to_adventure",
        title="Ask a friend along on an adventure",
        description=(
            "Ask someone the user follows, or who follows them, whether they'd join "
            "one of the user's adventures. They get an email in the user's name and "
            "see the adventure, private or not: confirm with the user first. With "
            "remove it takes that person off instead."
        ),
        input_schema=_schema(
            {"id": ID, "username": TEXT, "remove": {"type": "boolean"}, "dry_run": DRY_RUN},
            ("id", "username"),
        ),
        scope="write",
        read_only=False,
        run=_invite,
    ),
    Tool(
        name="answer_adventure",
        title="Say whether the user would join a friend's adventure",
        description=(
            "join true tells the owner, by email, that the user would join, with an "
            "optional short note (“only after June”); false takes the user off it or "
            "turns an invitation down. Only when the user says so."
        ),
        input_schema=_schema(
            {
                "id": ID,
                "join": {"type": "boolean"},
                "note": {"type": "string", "maxLength": 200},
                "dry_run": DRY_RUN,
            },
            ("id", "join"),
        ),
        scope="write",
        read_only=False,
        idempotent=True,
        run=_answer,
    ),
    Tool(
        name="plan_adventure",
        title="Turn an adventure into a trip",
        description=(
            "Make a trip from one of the user's adventures once it firms up. With "
            "start and end (and a place on the adventure) the trip gets a first, "
            "tentative stay on those dates: fits_your_plans in list_bucket_list has "
            "stretches that suit. With group_trip it becomes a group trip and "
            "everyone who said they'd join is invited by email: confirm first."
        ),
        input_schema=_schema(
            {
                "id": ID,
                "start": {"type": "string", "format": "date"},
                "end": {"type": "string", "format": "date"},
                "group_trip": {"type": "boolean"},
                "dry_run": DRY_RUN,
            },
            ("id",),
        ),
        scope="write",
        read_only=False,
        run=_plan,
    ),
]

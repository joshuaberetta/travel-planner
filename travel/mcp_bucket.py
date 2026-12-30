"""Connector tools for the bucket list: adventures for someday, who would
join, and turning one into a trip.

An invitation and an offer to join are read by another person, in the
user's name, and opening an adventure shows it to the user's followers:
each of those tools has a dry run, and the server's instructions ask the
assistant to confirm first.
"""

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from . import bucket, bucket_research, countries, geocoding, notify, services
from .forms_bucket import AdventureForm
from .mcp import DRY_RUN, INVALID_PARAMS, RpcError, Tool, _date, _int, _schema, _text
from .mcp import _checked as _place_checked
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
        "places": [str(p) for p in a.places],
        "region": a.region,
        "best_months": [MONTHS[m - 1] for m in a.month_list],
        "season": a.season,
        "days": a.days,
        "days_max": a.days_max,
        "groups": a.tag_list if own else [],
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
            row["trip"] = {
                "id": a.trip.pk,
                "code": a.trip.code,
                "title": a.trip.title,
                "group": a.trip.shared,
            }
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
        if not a.days:
            row["fits_note"] = (
                "No length is given, so no dates are suggested. Ask how long it would "
                "take and save days (and days_max for a range)."
            )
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
    group = " ".join(_text(arguments, "group").split()).casefold()
    yours = [
        a for a in bucket.mine(user) if not group or group in [t.casefold() for t in a.tag_list]
    ]
    return {
        "yours": [_row(a, user) for a in yours],
        "groups": bucket.tags_of(user),
        "from_friends": [_row(a, user) for a in bucket.from_friends(user)],
        "seen_by_when_open": bucket.audience(user),
        "url": url("bucket"),
        "hint": (
            "Adventures have no dates: fits_your_plans lists open stretches in the "
            "user's own plans that are long enough and in a month that suits; an "
            "adventure with no length gets none. groups are the user's own sections. "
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


SEASONS = [c for c, _label in Adventure.Season.choices]
MAX_BULK = 50


def _names(arguments: dict, key: str, most: int) -> list[str] | None:
    value = arguments.get(key)
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise RpcError(INVALID_PARAMS, f"{key} is a list of names")
    out = [" ".join(v.split()) for v in value if v.strip()]
    if len(out) > most:
        raise RpcError(INVALID_PARAMS, f"{key} takes {most} at most")
    return out


TOWNS = {"city", "town", "village", "municipality", "saved", "island", "country", "state"}


def _country(arguments: dict) -> str:
    given = _text(arguments, "country")
    code = countries.find(given) if given else ""
    if code is None:
        raise RpcError(INVALID_PARAMS, f"Don't know the country {given!r}")
    return code


def _look_up(name: str, country: str = ""):
    """The saved place for a name, or None when the name is a region: a
    mountain range or a desert has no one spot, and "the Alps" looked up as a
    place lands on whatever shares the name. With a country only a place there
    will do; without one there, None: it is kept as the region too."""
    found = services.find_place(name, country)
    if country:
        want = geocoding.squash(name.split(",")[0])
        other = found and want not in geocoding.squash(found.place.name)
        if found is None or (other and found.place.kind == "venue"):
            land = countries.name(country)
            _place_checked(
                name,
                {
                    "found": "",
                    "saved_as": "region",
                    "why": [
                        f"No place called “{name}” was found in {land}, so it is kept with "
                        "its name and country and no pin on the map. Tell the user."
                    ],
                    "others": [],
                },
            )
            return None
    the = name.lower().startswith("the ")
    wide = found is not None and found.place.kind in geocoding.WIDE
    if wide or (the and (found is None or found.place.kind not in TOWNS)):
        _place_checked(
            name,
            {
                "found": "",
                "saved_as": "region",
                "why": [
                    f"“{name}” is an area, not one spot, so it is kept as the region with "
                    "no pin. Add places in it with places if the user names some."
                ],
                "others": [],
            },
        )
        return None
    place, check = services.place_object(name, country)
    _place_checked(name, check)
    return place


def _prepared(user, arguments: dict, instance=None):
    """The form data for an adventure given as a tool's arguments, the places
    after the first (None: leave them), and whether to mark it done."""
    if instance is None and not _text(arguments, "title"):
        raise RpcError(INVALID_PARAMS, "title is required for a new adventure")
    form = AdventureForm(instance=instance)
    data = {k: v for k, v in form.initial.items() if v is not None}
    if instance is not None:
        for name in ("title", "notes", "link", "region", "season", "tags", "openness"):
            value = getattr(instance, name)
            if value not in (None, ""):
                data[name] = value
        for name in ("days", "days_max", "year"):
            if getattr(instance, name):
                data[name] = getattr(instance, name)
    else:
        data["openness"] = Adventure.Openness.PRIVATE
    for name in ("title", "notes", "link", "region"):
        if name in arguments:
            data[name] = _text(arguments, name)
    for name in ("days", "days_max", "year"):
        if name in arguments:
            data[name] = _int(arguments, name) or ""
    if "days" in arguments and "days_max" not in arguments:
        data["days_max"] = ""  # a new single length replaces an old range
    if arguments.get("length_unknown") is True:
        data["days"] = data["days_max"] = ""
    months = _months(arguments)
    if months is not None:
        data["months"] = months
    if "season" in arguments:
        season = _text(arguments, "season").lower()
        if season and season not in SEASONS:
            raise RpcError(INVALID_PARAMS, f"season is one of {', '.join(SEASONS)}")
        data["season"] = season
    if arguments.get("when_unknown") is True:
        data["months"], data["season"] = [], ""
    groups = _names(arguments, "groups", AdventureForm.MAX_TAGS)
    if groups is not None:
        if any("," in g for g in groups):
            raise RpcError(INVALID_PARAMS, "A group's name has no comma in it")
        data["tags"] = ", ".join(groups)
    if isinstance(arguments.get("open_to_friends"), bool):
        data["openness"] = (
            Adventure.Openness.FRIENDS
            if arguments["open_to_friends"]
            else Adventure.Openness.PRIVATE
        )
    names = _names(arguments, "places", AdventureForm.MAX_PLACES)
    if names is not None and "place" in arguments:
        raise RpcError(INVALID_PARAMS, "Give place or places, not both")
    if names is None and "place" in arguments:
        names = [_text(arguments, "place")] if _text(arguments, "place") else []
        keep_more = True  # `place` alone changes the first place only
    else:
        keep_more = names is None
    more = None
    country = _country(arguments)
    if country and names is None and instance is None and not data.get("region"):
        data["region"] = countries.name(country)
    if names is not None:
        for key in [k for k in data if k.startswith("place_")]:
            del data[key]
        looked = [(name, _look_up(name, country)) for name in names]
        found = [place for _name, place in looked if place is not None]
        areas = [name for name, place in looked if place is None]
        if areas and not data.get("region"):
            data["region"] = bucket.named(", ".join(areas), country)
        if found:
            data["place_id"] = found[0].pk
        if not keep_more or not found:
            more = found[1:]
    data.pop("more_places", None)
    done = arguments.get("done")
    return data, more, done if isinstance(done, bool) else None


def _store(user, instance, data, more, done) -> Adventure:
    bound = AdventureForm(data, instance=instance)
    # The places were looked up here, with their checks; None keeps the ones saved.
    bound.extra_places = more if more is not None else (instance.places[1:] if instance else [])
    if not bound.is_valid():
        raise ServiceError("Please fix the fields.", services._errors(bound))
    saved = bucket.save(user, bound)
    if done is not None:
        bucket.set_done(user, saved, done)
    return saved


def _save(user, arguments: dict, channel: str = "mcp") -> dict:
    instance = _get(user, arguments, mine=True) if arguments.get("id") else None
    data, more, done = _prepared(user, arguments, instance)

    title = str(data.get("title") or "")
    twin = (
        instance is None
        and Adventure.objects.filter(owner=user, title__iexact=title)
        .values_list("code", flat=True)
        .first()
    )

    def change():
        saved = _store(user, instance, data, more, done)
        out = {"adventure": _row(_fresh(user, saved), user)}
        if twin:
            out["warnings"] = [
                f"Another adventure is already called {title!r} (id {twin}). If this is "
                "the same one, delete this and change that one instead."
            ]
        return out, None

    return _run(arguments, change)


def _save_many(user, arguments: dict, channel: str = "mcp") -> dict:
    """Add several adventures in one call. Each stands alone: one that can't
    be saved is reported and the rest go in. A title already on the list is
    left as it is."""
    items = arguments.get("adventures")
    if not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items):
        raise RpcError(INVALID_PARAMS, "adventures is a list of adventures to add")
    if len(items) > MAX_BULK:
        raise RpcError(INVALID_PARAMS, f"Add {MAX_BULK} at most in one call")
    have = {a.title.casefold() for a in Adventure.objects.filter(owner=user).only("title")}

    def change():
        added, skipped, failed = [], [], []
        for n, item in enumerate(items, start=1):
            title = _text(item, "title")
            if title and title.casefold() in have:
                skipped.append({"item": n, "title": title, "why": "Already on the list."})
                continue
            try:
                if item.get("id"):
                    raise RpcError(INVALID_PARAMS, "id is not taken here: use save_adventure")
                with transaction.atomic():
                    saved = _store(user, None, *_prepared(user, item))
            except (RpcError, ServiceError, bucket.BucketError) as exc:
                fields = getattr(exc, "errors", None) or {}
                why = "; ".join(str(m) for msgs in fields.values() for m in msgs) or str(
                    getattr(exc, "message", exc)
                )
                failed.append({"item": n, "title": title, "why": why})
                continue
            have.add(saved.title.casefold())
            a = _fresh(user, saved)
            added.append(
                {
                    "item": n,
                    "id": a.code,
                    "title": a.title,
                    "places": [str(p) for p in a.places],
                    "region": a.region,
                    "best_months": [MONTHS[m - 1] for m in a.month_list],
                    "season": a.season,
                    "days": a.days,
                    "days_max": a.days_max,
                    "groups": a.tag_list,
                    "url": url("adventure_detail", a.code),
                }
            )
        return {
            "added": added,
            "already_there": skipped,
            "not_added": failed,
            "counts": {"added": len(added), "already_there": len(skipped), "failed": len(failed)},
        }, None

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
            return {
                "asked": True,
                "note": "Started; it takes a few minutes. list_bucket_list has it then.",
            }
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
                "id": trip.pk,
                "code": trip.code,
                "title": trip.title,
                "group": trip.shared,
                "url": url("group_trip" if trip.shared else "trip_detail", trip.code),
            },
            "stays": [
                {
                    "id": getattr(s, "pk", None),
                    "place": str(s.place),
                    "start": s.start_date.isoformat(),
                    "end": s.end_date.isoformat(),
                    "nights": (s.end_date - s.start_date).days,
                }
                for s in trip.planned_stays
            ],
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
NAMES = {"type": "array", "items": {"type": "string"}}
FIELDS = {
    "title": {"type": "string", "maxLength": 200},
    "notes": TEXT,
    "place": TEXT,
    "places": {**NAMES, "maxItems": AdventureForm.MAX_PLACES},
    "country": {
        "type": "string",
        "description": "The country of place or places, two letters, when all are in one",
    },
    "region": {"type": "string", "maxLength": 120},
    "link": TEXT,
    "best_months": {"type": "array", "items": {"type": "string", "enum": MONTHS}},
    "season": {"type": "string", "enum": [*SEASONS, ""]},
    "when_unknown": {"type": "boolean"},
    "days": {"type": "integer", "minimum": 1},
    "days_max": {"type": "integer", "minimum": 1},
    "length_unknown": {"type": "boolean"},
    "groups": {**NAMES, "maxItems": AdventureForm.MAX_TAGS},
    "year": {"type": "integer"},
    "open_to_friends": {"type": "boolean"},
}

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
        input_schema=_schema(
            {"group": {"type": "string", "description": "Only the user's own in this group"}}
        ),
        scope="read",
        run=_list,
        read_only=True,
    ),
    Tool(
        name="save_adventure",
        title="Add or change an adventure on the bucket list",
        description=(
            "With id it changes one of the user's adventures, giving only what "
            "changes; without, it adds one (title needed). places are names to look "
            "up, in order, for a trip across several (place takes one and leaves the "
            "others; an empty one clears them). Give country whenever you know it, such as "
            "from an idea you were given: only a place there is then taken, and without one "
            "the name and country are kept with no pin. A mountain range, a desert or a coast "
            "has no single pin: give it as region, with or without places in it; a "
            "place that looks like one comes back under place_check. best_months are "
            "the months it suits, or season when only that is known; when_unknown "
            "clears both. days is about how long, with days_max for a range (14 to 21); "
            "length_unknown clears them, and no dates are suggested without a length. "
            'groups are the user\'s own sections ("Hikes", "Europe"). year is the '
            "year aimed for. "
            "open_to_friends shows it to the people the user lets follow them at "
            "Location level or above, who can then say they'd join: set it only "
            "when the user asks. done marks it done."
        ),
        input_schema=_schema(
            {
                "id": ID,
                **FIELDS,
                "done": {"type": "boolean"},
                "dry_run": DRY_RUN,
            }
        ),
        scope="write",
        read_only=False,
        idempotent=True,
        run=_save,
        destructive=True,
    ),
    Tool(
        name="save_adventures",
        title="Add several adventures to the bucket list",
        description=(
            "Add up to 50 adventures in one call, each with the fields save_adventure "
            "takes (no id). Run it with dry_run first and show the user what would be "
            "added: every place found, anything under place_check, and what could "
            "not be added and why. One that fails does not stop the rest, and a title "
            "already on the list is left alone."
        ),
        input_schema=_schema(
            {
                "adventures": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": MAX_BULK,
                    "items": {"type": "object", "properties": FIELDS, "required": ["title"]},
                },
                "dry_run": DRY_RUN,
            },
            ("adventures",),
        ),
        scope="write",
        read_only=False,
        run=_save_many,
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
            "asks Vagemo's own research agent (paid plans, done in a few minutes, counted "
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
        destructive=True,
        open_world=True,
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
        destructive=True,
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
        destructive=True,
    ),
    Tool(
        name="plan_adventure",
        title="Turn an adventure into a trip",
        description=(
            "Make a trip from one of the user's adventures once it firms up. With "
            "start and end the trip gets a tentative stay for each of the adventure's "
            "places, in order, with the nights shared out evenly (stays, with their "
            "ids, come back; change them with update_item). An adventure with only a "
            "region needs a place first. fits_your_plans in list_bucket_list has "
            "stretches that suit. trip.id works in get_trip and delete_trip. With "
            "group_trip it becomes a group trip and "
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
        destructive=True,
    ),
]

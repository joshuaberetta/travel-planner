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
        "tags": bucket.shown_tags(user, a) if own else [],
        "kind": a.size if own else "",
        "groups": bucket.shown_tags(user, a) if own else [],
        # The user's own starred places linked to it (list_starred_places has
        # each one's details). Theirs alone: nobody who sees the adventure gets them.
        "starred_places": [
            {"place_id": t.pk, "title": t.title, "city": t.city, "country": t.country}
            for t in bucket.starred_of(user, a)
        ],  # what tags were called: the same list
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
    tags = [*(_names(arguments, "tags", 20) or []), _text(arguments, "group")]
    tags, kind = bucket.tidy_tags_loose(tags), _kind(arguments) or ""
    yours = [a for a in bucket.mine(user) if bucket.has_tags(a, tags, kind)]
    return {
        "yours": [_row(a, user) for a in yours],
        "tags": bucket.tag_counts(user),
        "kinds": bucket.size_counts(user),
        "groups": bucket.tags_of(user),
        "from_friends": [_row(a, user) for a in bucket.from_friends(user)],
        "seen_by_when_open": bucket.audience(user),
        "url": url("bucket"),
        "hint": (
            "Adventures have no dates: fits_your_plans lists open stretches in the "
            "user's own plans that are long enough and in a month that suits; an "
            "adventure with no length gets none. tags are the user's own and only they "
            "see them; kind is micro (a night or two or none, cheap, little planning), "
            "grand (the big ones) or empty. groups repeats tags for older assistants. "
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


KINDS = [*bucket.SIZES, ""]


def _kind(arguments: dict) -> str | None:
    """micro, grand, or "" for neither; None when it wasn't given."""
    if "kind" not in arguments:
        return None
    kind = _text(arguments, "kind").lower()
    if kind == "none":
        kind = ""
    if kind not in KINDS:
        raise RpcError(INVALID_PARAMS, 'kind is "micro", "grand" or "" for neither')
    return kind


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
    if "tags" in arguments and "groups" in arguments:
        raise RpcError(INVALID_PARAMS, "Give tags, not groups as well: they are the same list")
    tags = _names(arguments, "tags" if "tags" in arguments else "groups", AdventureForm.MAX_TAGS)
    if tags is not None:
        if any("," in g for g in tags):
            raise RpcError(INVALID_PARAMS, "A tag's name has no comma in it")
        data["tags"] = ", ".join(tags)
    kind = _kind(arguments)
    if kind is not None:
        data["size"] = kind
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
                    "tags": a.tag_list,
                    "kind": a.size,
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


def _link_places(user, arguments: dict, channel: str = "mcp") -> dict:
    """Link the user's own starred places to one of their adventures, or unlink them."""
    adventure = _get(user, arguments, mine=True)
    add, remove = _place_ids(arguments, "add"), _place_ids(arguments, "remove")
    if not add and not remove:
        raise RpcError(INVALID_PARAMS, "Give add or remove: lists of place_id")

    def change():
        new, gone = bucket.link_starred(user, adventure, add, remove)
        return {
            "adventure": _row(_fresh(user, adventure), user),
            "linked": [{"place_id": t.pk, "title": t.title} for t in new],
            "unlinked": [{"place_id": t.pk, "title": t.title} for t in gone],
            "url": url("adventure_detail", adventure.code),
        }, None

    return _run(arguments, change)


def _place_ids(arguments: dict, key: str) -> list[int]:
    value = arguments.get(key) or []
    if not isinstance(value, list) or not all(type(v) is int for v in value):
        raise RpcError(INVALID_PARAMS, f"{key} is a list of place_id numbers")
    if len(value) > bucket.MAX_STARRED:
        raise RpcError(INVALID_PARAMS, f"{key} takes {bucket.MAX_STARRED} at most")
    return value


MAX_TAGGED = 100


def _tag_many(user, arguments: dict, channel: str = "mcp") -> dict:
    """Put tags on many of the user's adventures at once, or take them off.
    One that can't take the change is reported and the rest go on."""
    ids = _names(arguments, "ids", MAX_TAGGED)
    if not ids:
        raise RpcError(INVALID_PARAMS, "ids is the list of adventures to change")
    add = bucket.tidy_tags_loose(_names(arguments, "add", 20) or [])
    remove = bucket.tidy_tags_loose(_names(arguments, "remove", 20) or [])
    kind = _kind(arguments)
    if not add and not remove and kind is None:
        raise RpcError(INVALID_PARAMS, "Give add, remove or kind")
    own = {a.code: a for a in Adventure.objects.filter(owner=user, code__in=ids)}

    def change():
        changed, same, failed = [], [], []
        for code in dict.fromkeys(ids):
            a = own.get(code)
            if a is None:
                failed.append({"id": code, "why": "No adventure of the user's has this id."})
                continue
            was = {"tags": a.tag_list, "kind": a.size}
            try:
                moved = bucket.retag(user, a, add, remove, kind)
            except bucket.BucketError as exc:
                failed.append({"id": code, "title": a.title, "why": str(exc)})
                continue
            now = {"id": code, "title": a.title, "tags": a.tag_list, "kind": a.size}
            if moved:
                changed.append({**now, "was": was})
            else:
                same.append(now)
        return {
            "changed": changed,
            "already_so": same,
            "not_changed": failed,
            "counts": {"changed": len(changed), "already_so": len(same), "failed": len(failed)},
            "tags": bucket.tag_counts(user),
            "url": url("bucket"),
        }, None

    return _run(arguments, change)


def _rename_tag(user, arguments: dict, channel: str = "mcp") -> dict:
    tag, new = _text(arguments, "tag"), _text(arguments, "new_name")
    if not tag:
        raise RpcError(INVALID_PARAMS, "tag is required")
    if not new and arguments.get("delete") is not True:
        raise RpcError(INVALID_PARAMS, "Give new_name, or delete true to take the tag off")
    if new and arguments.get("delete") is True:
        raise RpcError(INVALID_PARAMS, "Give new_name or delete, not both")

    def change():
        n = bucket.rename_tag(user, tag, new)
        return {
            "adventures_changed": n,
            "tag": tag,
            "now": new or None,
            "tags": bucket.tag_counts(user),
            "note": "No adventure was deleted." if not new else "",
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
    "tags": {**NAMES, "maxItems": AdventureForm.MAX_TAGS},
    "kind": {"type": "string", "enum": KINDS},
    "groups": {
        **NAMES,
        "maxItems": AdventureForm.MAX_TAGS,
        "description": "The older name for tags. Use tags.",
    },
    "year": {"type": "integer"},
    "open_to_friends": {"type": "boolean"},
}

TOOLS = [
    Tool(
        name="list_bucket_list",
        title="Adventures: the trips for someday",
        description=(
            "Trips the user would like to make one day, with no dates yet, and who "
            "would join; friends' open adventures and invitations waiting for the "
            "user; and, for each, open stretches in the user's plans where it could "
            "fit. Private unless the user opened one to friends. The page is called "
            "Adventures (once Bucket list). tags and kind narrow the user's own: with "
            "several tags, only those that carry them all."
        ),
        input_schema=_schema(
            {
                "tags": {
                    **NAMES,
                    "maxItems": 20,
                    "description": "Only the user's own that carry every one of these tags",
                },
                "kind": {"type": "string", "enum": bucket.SIZES},
                "group": {"type": "string", "description": "The older name for one tag"},
            }
        ),
        scope="read",
        run=_list,
        read_only=True,
    ),
    Tool(
        name="save_adventure",
        title="Add or change an adventure",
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
            'tags are the user\'s own words for sorting them ("Hikes", "Europe"), seen '
            "only by the user; they replace the ones there, so send the whole list. "
            "kind is micro (a night or two or not even one, not expensive, alone or a "
            "few people, can be last minute, a bit wild), grand (the big ones that take "
            'planning) or "" for neither. year is the year aimed for. '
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
        title="Add several adventures",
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
        name="tag_adventures",
        title="Tag many adventures at once",
        description=(
            "Add tags to up to 100 of the user's adventures in one call, take tags off "
            'them, or set their kind (micro, grand, or "" for neither): for sorting a '
            "long list without one call for each. Tags not named stay as they are. An "
            "adventure takes 8 tags at most; one that would go over is reported and the "
            "rest are changed. Look at the tags in list_bucket_list first and reuse a name "
            "that is there over a near copy. Only the user sees tags. Run it with dry_run "
            "first and show the user what would change."
        ),
        input_schema=_schema(
            {
                "ids": {**NAMES, "minItems": 1, "maxItems": MAX_TAGGED},
                "add": {**NAMES, "maxItems": 20},
                "remove": {**NAMES, "maxItems": 20},
                "kind": {"type": "string", "enum": KINDS},
                "dry_run": DRY_RUN,
            },
            ("ids",),
        ),
        scope="write",
        read_only=False,
        idempotent=True,
        run=_tag_many,
    ),
    Tool(
        name="link_adventure_places",
        title="Link starred places to an adventure",
        description=(
            "Link the user's own starred places to one of their own adventures, or unlink "
            "them: the spots to use once they are there, such as where to eat or the "
            "trailhead. add and remove take place_id numbers from list_starred_places; the "
            "adventure's id is from list_bucket_list, which also gives each adventure's "
            "starred_places. A link moves and copies nothing: the place stays a starred "
            "place, the adventure stays an adventure, and deleting either only takes the "
            "link away. Links are private to the user: friends who see the adventure, a "
            "shared adventure list or a shared list of places never see them. An adventure "
            "takes 40 linked places at most. An adventure is something to make time for; a "
            "starred place is a spot, so don't save a spot as an adventure to link it."
        ),
        input_schema=_schema(
            {
                "id": ID,
                "add": {"type": "array", "items": {"type": "integer"}, "maxItems": 40},
                "remove": {"type": "array", "items": {"type": "integer"}, "maxItems": 40},
                "dry_run": DRY_RUN,
            },
            ("id",),
        ),
        scope="write",
        read_only=False,
        idempotent=True,
        run=_link_places,
    ),
    Tool(
        name="rename_adventure_tag",
        title="Rename or delete a tag on every adventure",
        description=(
            "Give one of the user's tags another name on every adventure that has it "
            "(into a name that is already there, the two become one), or with delete "
            "true take it off them all. No adventure is deleted. Confirm with the user "
            "first; dry_run says how many adventures would change."
        ),
        input_schema=_schema(
            {
                "tag": TEXT,
                "new_name": {"type": "string", "maxLength": bucket.TAG_LENGTH},
                "delete": {"type": "boolean"},
                "dry_run": DRY_RUN,
            },
            ("tag",),
        ),
        scope="write",
        read_only=False,
        destructive=True,
        run=_rename_tag,
    ),
    Tool(
        name="delete_adventure",
        title="Delete an adventure",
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
        title="Research an adventure",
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

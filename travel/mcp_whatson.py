"""Connector tools for What's on: events and meetups where the user will be.

An assistant reads what the user would see on the What's on page (found
events, other travellers' entries and meetups open to them), adds an event
the user knows of or a meetup they host, and says whether they are in for
someone else's meetup. Every rule is travel.whatson's own.
"""

from django.utils import timezone

from . import services, whatson
from .geocoding import get_or_create_place
from .mcp import (
    DATE,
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
from .models import Stay
from .models_whatson import Happening
from .pages import url

Kind = Happening.Kind


def _row(user, h: Happening) -> dict:
    mine = h.added_by_id == user.pk
    row = {
        "id": h.pk,
        "title": h.title,
        "kind": h.kind,
        "summary": h.summary,
        "venue": h.venue,
        "where": whatson.where(h),
        "starts": h.starts.isoformat(),
        "ends": h.ends.isoformat(),
        "time": h.time,
        "price": h.price,
        "link": h.url,
        "yours": mine,
    }
    if h.is_meetup:
        names = whatson.who(user, h)
        row["host"] = h.added_by.person.name if h.added_by_id else ""
        row["friends_only"] = h.audience == Happening.Audience.FRIENDS
        row["people_in"] = h.going.count()
        row["you_are_in"] = bool(names) and not mine
        if names:
            row["who_is_in"] = names
    elif h.organiser:
        row["organiser"] = h.organiser
    return row


def _resolved(query: str):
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


def _list(user, arguments: dict, channel: str = "mcp") -> dict:
    liked = whatson.likes(user)
    query = _text(arguments, "place")
    start, end = _date(arguments, "start"), _date(arguments, "end")
    spots = []
    if arguments.get("stay_id"):
        stay = (
            Stay.objects.filter(person__user=user, pk=_int(arguments, "stay_id"))
            .select_related("place")
            .first()
        )
        if stay is None:
            raise RpcError(INVALID_PARAMS, "No stay of yours with that id")
        spots = [(stay.place, start or stay.start_date, end or stay.end_date)]
    elif query:
        if not start:
            start = timezone.localdate()
        spots = [(_place_or_error(query), start, end or start)]
    if spots:
        place, start, end = spots[0]
        if end < start:
            raise RpcError(INVALID_PARAMS, "end is before start")
        if not place.country:
            raise RpcError(INVALID_PARAMS, "That place has no country: name a city")
        found = whatson.order(whatson.near(user, place, start, end), liked)
        places = [
            {
                "place": whatson.city_of(place),
                "from": start.isoformat(),
                "to": end.isoformat(),
                "events": [_row(user, h) for h in found],
            }
        ]
    else:
        places = [
            {
                "place": spot.city,
                "from": spot.start.isoformat(),
                "to": spot.end.isoformat(),
                "stay_id": spot.stay.pk if spot.stay else None,
                "events": [_row(user, h) for h in rows],
            }
            for spot, rows in whatson.for_user(user)
        ]
    return {
        "places": places,
        "kinds_you_like": liked,
        "url": url("whats_on"),
        "note": (
            "Events were found by research or added by travellers: check the link "
            "before going. Meetups are hosted by other travellers; who is in is only "
            "shown to the host and to those who are in."
        ),
    }


def _add(user, arguments: dict, channel: str = "mcp") -> dict:
    kind = _text(arguments, "kind") or Kind.OTHER
    if kind not in Kind.values:
        raise RpcError(INVALID_PARAMS, f"kind must be one of {', '.join(Kind.values)}")
    query = _text(arguments, "place")
    if not query:
        raise RpcError(INVALID_PARAMS, "place is required: the city, or the venue and city")
    data = {
        "title": _text(arguments, "title"),
        "kind": kind,
        "summary": _text(arguments, "summary"),
        "venue": _text(arguments, "venue"),
        "starts": _date(arguments, "starts"),
        "ends": _date(arguments, "ends"),
        "time": _text(arguments, "time"),
        "price": _text(arguments, "price"),
        "url": _text(arguments, "link"),
        "organiser": _text(arguments, "organiser"),
        "audience": _text(arguments, "audience") or Happening.Audience.EVERYONE,
    }
    meetup = kind == Kind.MEETUP

    def run(dry):
        h = whatson.add(user, _resolved(query), data)
        return {"dry_run": dry, "action": "create", "event": _row(user, h), "url": url("whats_on")}

    if arguments.get("dry_run"):
        out = services.preview(lambda: run(True))
        out["would"] = (
            "Post a meetup in the user's name, shown to "
            + ("people they follow or who follow them" if data["audience"] == "friends" else
               "everyone on here who is in town")
            if meetup
            else "Add the event for everyone who will be in that city."
        )  # fmt: skip
        return out
    return run(False)


def _join(user, arguments: dict, channel: str = "mcp") -> dict:
    join = arguments.get("join", True) is not False
    h = whatson.join(user, _int(arguments, "id", required=True), join)
    return {"saved": "in" if join else "not in", "event": _row(user, h)}


def _remove(user, arguments: dict, channel: str = "mcp") -> dict:
    pk = _int(arguments, "id", required=True)
    mine = Happening.objects.filter(pk=pk, added_by=user).first()
    if mine is None:
        raise services.NotFound("Not an event or meetup the user added.")
    if arguments.get("dry_run"):
        return {"dry_run": True, "would": f"Take “{mine.title}” off What's on for everyone."}
    whatson.remove(user, pk)
    return {"action": "delete", "title": mine.title}


def _likes(user, arguments: dict, channel: str = "mcp") -> dict:
    kinds = arguments.get("kinds")
    if not isinstance(kinds, list):
        raise RpcError(INVALID_PARAMS, "kinds must be a list")
    return {"kinds_you_like": whatson.set_likes(user, [str(k) for k in kinds])}


KINDS = [k for k in Kind.values]

TOOLS = [
    Tool(
        name="whats_on",
        title="What's on where the user will be",
        description=(
            "Events and meetups around the user's upcoming stays, or with place (and "
            "optionally start and end) or stay_id around one place and time: concerts, "
            "festivals, markets, and meetups other travellers host. Each has a link to "
            "read more; ids go to join_meetup."
        ),
        input_schema=_schema(
            {
                "place": {"type": "string", "description": "A city"},
                **PLACE_HINTS,
                "stay_id": {"type": "integer"},
                "start": DATE,
                "end": DATE,
            }
        ),
        scope="read",
        run=_list,
        read_only=True,
    ),
    Tool(
        name="add_whats_on",
        title="Add an event or host a meetup",
        description=(
            "Add an event the user knows of (it needs a link where people can read about "
            "it), or with kind meetup post a meetup the user hosts. Other people on "
            "Vagemo who will be in that city see it, with the user's name on a meetup, "
            "so agree the wording first. audience friends keeps a meetup to people the "
            "user follows or who follow them. Days from today on, within a year."
        ),
        input_schema=_schema(
            {
                "title": {"type": "string"},
                "kind": {"type": "string", "enum": KINDS},
                "place": {"type": "string", "description": "The city, or venue and city"},
                **PLACE_HINTS,
                "starts": DATE,
                "ends": DATE,
                "time": {"type": "string", "description": "Like 19:30"},
                "venue": {"type": "string"},
                "summary": {"type": "string"},
                "price": {"type": "string"},
                "link": {"type": "string"},
                "organiser": {"type": "string"},
                "audience": {"type": "string", "enum": ["everyone", "friends"]},
                "dry_run": DRY_RUN,
            },
            ("title", "kind", "place", "starts"),
        ),
        scope="write",
        read_only=False,
        run=_add,
    ),
    Tool(
        name="join_meetup",
        title="Say the user is in for a meetup",
        description=(
            "Say the user is in for another traveller's meetup (id from whats_on), or with "
            "join false that they aren't after all. The host and the others who are in "
            "see the user's name, so only when the user says so."
        ),
        input_schema=_schema(
            {"id": {"type": "integer"}, "join": {"type": "boolean", "default": True}},
            ("id",),
        ),
        scope="write",
        read_only=False,
        idempotent=True,
        run=_join,
        destructive=True,
    ),
    Tool(
        name="remove_whats_on",
        title="Take down an event or meetup the user added",
        description="Take one of the user's own events or meetups off What's on, for everyone.",
        input_schema=_schema({"id": {"type": "integer"}, "dry_run": DRY_RUN}, ("id",)),
        scope="write",
        read_only=False,
        destructive=True,
        run=_remove,
    ),
    Tool(
        name="set_event_kinds",
        title="Choose the kinds of events shown first",
        description=(
            "Set which kinds of events the user likes (music, festival, food, arts, sport, "
            "market, outdoors, nightlife, talks, family, other); those come first in "
            "whats_on. The list replaces the one before."
        ),
        input_schema=_schema(
            {"kinds": {"type": "array", "items": {"type": "string", "enum": KINDS}}},
            ("kinds",),
        ),
        scope="write",
        read_only=False,
        idempotent=True,
        run=_likes,
        destructive=True,
    ),
]

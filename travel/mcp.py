"""A small MCP server: JSON-RPC over Streamable HTTP, answered as plain JSON.

Only what an assistant needs to call tools: initialize, ping, tools/list and
tools/call. There are no server-sent events, sessions, prompts or resources;
each POST stands alone, so it runs under the ordinary WSGI server. Tools call
`travel.services`, so they see exactly what the signed-in user may see.
"""

import json
from dataclasses import dataclass
from datetime import date, timedelta

from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone

from . import access, present, services
from .models import Person

# Newest first. 2026-07-28 drops the initialize handshake; a client that
# speaks only that version gets a 400 naming these and can fall back.
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
SERVER_INFO = {"name": "travel-planner", "title": "Travel planner", "version": "0.1"}
INSTRUCTIONS = (
    "Trips for the signed-in user and the people they follow. Each person "
    "chooses how much others see: busy only, location, or full details. "
    "Never guess what is hidden."
)

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602


class RpcError(Exception):
    def __init__(self, code: int, message: str, data=None):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data


@dataclass
class Tool:
    name: str
    title: str
    description: str
    input_schema: dict
    scope: str
    run: object  # callable(user, arguments) -> dict
    read_only: bool = True

    def describe(self) -> dict:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": {"readOnlyHint": self.read_only, "openWorldHint": False},
        }


def _date(arguments: dict, key: str) -> date | None:
    value = arguments.get(key)
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise RpcError(INVALID_PARAMS, f"{key} must be a date like 2027-03-01") from None


def _get_overview(user, arguments: dict) -> dict:
    start, end = _window(arguments)
    return services.overview(user, start, end)


def _window(arguments, default_days: int | None = None):
    start, end = _date(arguments, "start"), _date(arguments, "end")
    if default_days is not None:
        start = start or timezone.localdate()
        end = end or start + timedelta(days=default_days)
    if start and end and end < start:
        raise RpcError(INVALID_PARAMS, "end is before start")
    return start, end


def _int(arguments: dict, key: str, required: bool = False) -> int | None:
    value = arguments.get(key)
    if value is None:
        if required:
            raise RpcError(INVALID_PARAMS, f"{key} is required")
        return None
    if isinstance(value, bool) or not isinstance(value, int | str):
        raise RpcError(INVALID_PARAMS, f"{key} must be a whole number")
    try:
        return int(value)
    except ValueError:
        raise RpcError(INVALID_PARAMS, f"{key} must be a whole number") from None


def _text(arguments: dict, key: str) -> str:
    value = arguments.get(key) or ""
    if not isinstance(value, str):
        raise RpcError(INVALID_PARAMS, f"{key} must be text")
    return value.strip()


def _with_names(rows: list[dict]) -> list[dict]:
    """Stay rows carry a person id; add the name so the assistant can say it."""
    ids = {r["person"] for r in rows if isinstance(r.get("person"), int)}
    names = dict(Person.objects.filter(pk__in=ids).values_list("pk", "name"))
    return [
        {**r, "person": {"id": r["person"], "name": names.get(r["person"], "")}}
        if isinstance(r.get("person"), int)
        else r
        for r in rows
    ]


def _place_or_error(query: str):
    place = services.resolve_place(query)
    if place is None:
        raise services.ServiceError(
            "Place not found", {"place": [f"Couldn't find a place called {query!r}."]}
        )
    return place


def _search(user, arguments: dict) -> dict:
    query = _text(arguments, "query")
    if not query:
        raise RpcError(INVALID_PARAMS, "query is required")
    start, end = _window(arguments)
    return {"results": _with_names(services.search(user, query, start, end))}


def _get_item(user, arguments: dict) -> dict:
    kind, pk = _text(arguments, "kind") or "stay", _int(arguments, "id", required=True)
    try:
        if kind == "stay":
            return services.stay_detail(user, pk)
        if kind == "event":
            return services.event_detail(user, pk)
    except services.NotFound:
        raise RpcError(INVALID_PARAMS, f"No {kind} with id {pk} that you can see") from None
    raise RpcError(INVALID_PARAMS, "kind must be 'stay' or 'event'")


def _where_is(user, arguments: dict) -> dict:
    on = _date(arguments, "date") or timezone.localdate()
    person_id, name = _int(arguments, "person_id"), _text(arguments, "person")
    if person_id is not None:
        people = list(access.visible_people(user).filter(pk=person_id))
    elif name:
        people = list(services.find_people(user, name))
    else:
        raise RpcError(INVALID_PARAMS, "Give person (a name) or person_id")
    if not people:
        return {"date": on.isoformat(), "found": False, "people": []}
    if len(people) > 1:
        return {
            "date": on.isoformat(),
            "found": False,
            "ambiguous": True,
            "people": [{"id": p.pk, "name": p.name} for p in people],
            "hint": "Several people match; call again with person_id.",
        }
    found = services.where_is(user, people[0], on)
    return {
        "date": on.isoformat(),
        "found": True,
        "person": {"id": found.person.pk, "name": found.person.name},
        "stays": found.stays,
        "note": "" if found.stays else "No stay you can see on this date.",
    }


def _who_is_near(user, arguments: dict) -> dict:
    stay_id, query = _int(arguments, "stay_id"), _text(arguments, "place")
    radius = _int(arguments, "radius_km")
    if radius is None:
        radius = user.profile.overlap_radius_km
    if not 1 <= radius <= 2000:
        raise RpcError(INVALID_PARAMS, "radius_km must be between 1 and 2000")
    if stay_id is not None:
        try:
            stay = services.get_stay(user, stay_id)
        except services.NotFound:
            raise RpcError(INVALID_PARAMS, f"No stay with id {stay_id} that you can see") from None
        centre = present.place_dict(stay.place, coarse=stay.level < access.Level.DETAILS)
        start = _date(arguments, "start") or stay.start_date
        end = _date(arguments, "end") or stay.end_date
        where = present.place_label(stay.place)
    elif query:
        place = _place_or_error(query)
        centre = {"lat": place.lat, "lng": place.lng}
        start, end = _window(arguments, default_days=30)
        where = ", ".join(b for b in [place.name, place.country] if b)
    else:
        raise RpcError(INVALID_PARAMS, "Give place (a name) or stay_id")
    if end < start:
        raise RpcError(INVALID_PARAMS, "end is before start")
    people = services.who_is_near(user, centre["lat"], centre["lng"], start, end, radius)
    return {
        "near": where,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "radius_km": radius,
        "people": people,
    }


def _list_overlaps(user, arguments: dict) -> dict:
    return {"overlaps": services.list_overlaps(user, bool(arguments.get("include_past")))}


def _who_do_i_know(user, arguments: dict) -> dict:
    query, country = _text(arguments, "place"), _text(arguments, "country")
    if not query and not country:
        raise RpcError(INVALID_PARAMS, "Give place (a name) or country (two letters)")
    if country and len(country) != 2:
        raise RpcError(INVALID_PARAMS, "country must be a two-letter code like KE")
    place = _place_or_error(query) if query else None
    label = ", ".join(b for b in [place.name, place.country] if b) if place else country.upper()
    return {"where": label, "people": services.who_do_i_know(user, place, country)}


DATE = {"type": "string", "format": "date"}
WINDOW = {
    "start": {**DATE, "description": "First day, inclusive (YYYY-MM-DD)"},
    "end": {**DATE, "description": "Last day, inclusive (YYYY-MM-DD)"},
}
LEVELS = (
    "Each stay has a level: 'busy' (away, place hidden), 'location' (city "
    "only), 'details' or 'owner'. Never guess what a level hides."
)


def _schema(properties: dict, required: tuple = ()) -> dict:
    schema = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = list(required)
    return schema


TOOLS = {
    t.name: t
    for t in [
        Tool(
            name="get_overview",
            title="Who is where",
            description=(
                "Trips (stays) and events for you and the people you follow, "
                "between two optional dates. " + LEVELS + " Start here."
            ),
            input_schema=_schema(WINDOW),
            scope="read",
            run=_get_overview,
        ),
        Tool(
            name="search",
            title="Search trips",
            description=(
                "Find stays by city, country, person, or (where you may see them) "
                "title, venue and your own notes. Optional date window."
            ),
            input_schema=_schema(
                {"query": {"type": "string", "description": "Words to look for"}, **WINDOW},
                ("query",),
            ),
            scope="read",
            run=_search,
        ),
        Tool(
            name="get_item",
            title="Stay or event details",
            description=(
                "One stay or event by id (ids come from the other tools). Companions "
                "and events from Details level; notes only on your own. " + LEVELS
            ),
            input_schema=_schema(
                {
                    "kind": {"type": "string", "enum": ["stay", "event"], "default": "stay"},
                    "id": {"type": "integer"},
                },
                ("id",),
            ),
            scope="read",
            run=_get_item,
        ),
        Tool(
            name="where_is",
            title="Where is someone",
            description=(
                "Where a person is on a date (default today): you, your contacts, "
                "or someone you follow. If several people match the name, the "
                "answer lists them; call again with person_id."
            ),
            input_schema=_schema(
                {
                    "person": {"type": "string", "description": "Name or username"},
                    "person_id": {"type": "integer"},
                    "date": {**DATE, "description": "Day to check (default today)"},
                }
            ),
            scope="read",
            run=_where_is,
        ),
        Tool(
            name="who_is_near",
            title="Who is near a place",
            description=(
                "People you follow with a stay near a place (by name) or near one "
                "of the stays you can see (stay_id), overlapping the dates. With "
                "stay_id the dates default to that stay's; with a place, the next "
                "30 days. Radius defaults to your overlap radius. Distances to "
                "people shared at Location level are rounded to 10 km."
            ),
            input_schema=_schema(
                {
                    "place": {"type": "string", "description": "A city or venue"},
                    "stay_id": {"type": "integer"},
                    "radius_km": {"type": "integer", "minimum": 1, "maximum": 2000},
                    **WINDOW,
                }
            ),
            scope="read",
            run=_who_is_near,
        ),
        Tool(
            name="list_overlaps",
            title="Overlaps with friends",
            description=(
                "Where your stays cross with people you follow: same place and "
                "time, a few days apart, or nearby. 'together' means you are "
                "already listed as travelling together; 'possible' means one "
                "side is tentative or has rough dates. Upcoming only unless "
                "include_past."
            ),
            input_schema=_schema({"include_past": {"type": "boolean", "default": False}}),
            scope="read",
            run=_list_overlaps,
        ),
        Tool(
            name="who_do_i_know",
            title="People I know in a place",
            description=(
                "Your private list of people you know by place (not people who "
                "follow you): who you know in or near a place, or in a country. "
                "'here' is within your overlap radius, 'nearby' within 300 km."
            ),
            input_schema=_schema(
                {
                    "place": {"type": "string", "description": "A city or region"},
                    "country": {"type": "string", "description": "Two-letter code, e.g. KE"},
                }
            ),
            scope="read",
            run=_who_do_i_know,
        ),
    ]
}


def negotiate(requested) -> str:
    return requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]


def _initialize(user, scopes, params) -> dict:
    return {
        "protocolVersion": negotiate(params.get("protocolVersion")),
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": SERVER_INFO,
        "instructions": INSTRUCTIONS,
    }


def _tools_list(user, scopes, params) -> dict:
    return {"tools": [t.describe() for t in TOOLS.values() if t.scope in scopes]}


def _tools_call(user, scopes, params) -> dict:
    tool = TOOLS.get(params.get("name"))
    if tool is None or tool.scope not in scopes:
        raise RpcError(INVALID_PARAMS, f"Unknown tool: {params.get('name')}")
    arguments = params.get("arguments") or {}
    if not isinstance(arguments, dict):
        raise RpcError(INVALID_PARAMS, "arguments must be an object")
    try:
        data = tool.run(user, arguments)
    except services.ServiceError as e:
        # A problem the assistant can fix and retry: a tool result, not a protocol error.
        return {"content": [{"type": "text", "text": json.dumps(e.errors)}], "isError": True}
    # Round-trip through JSON so dates and other values come out as plain JSON.
    structured = json.loads(json.dumps(data, cls=DjangoJSONEncoder))
    return {
        "content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}],
        "structuredContent": structured,
    }


METHODS = {
    "initialize": _initialize,
    "ping": lambda user, scopes, params: {},
    "tools/list": _tools_list,
    "tools/call": _tools_call,
}


def _error(id_, code, message, data=None) -> dict:
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": id_, "error": error}


def handle(message, user, scopes) -> dict | None:
    """Answer one JSON-RPC message. Returns None for notifications and
    responses, which get no reply."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(None, INVALID_REQUEST, "Not a JSON-RPC 2.0 message")
    if "method" not in message:
        return None  # a response to something we never asked; ignore
    is_notification = "id" not in message
    id_ = message.get("id")
    method, params = message["method"], message.get("params") or {}
    if is_notification:
        return None
    if not isinstance(params, dict):
        return _error(id_, INVALID_PARAMS, "params must be an object")
    handler = METHODS.get(method)
    if handler is None:
        return _error(id_, METHOD_NOT_FOUND, f"Method not found: {method}")
    try:
        result = handler(user, scopes, params)
    except RpcError as e:
        return _error(id_, e.code, e.message, e.data)
    return {"jsonrpc": "2.0", "id": id_, "result": result}

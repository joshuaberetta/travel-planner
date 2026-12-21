"""A small MCP server: JSON-RPC over Streamable HTTP, answered as plain JSON.

Only what an assistant needs to call tools: initialize, ping, tools/list and
tools/call. There are no server-sent events, sessions, prompts or resources;
each POST stands alone, so it runs under the ordinary WSGI server. Tools call
`travel.services`, so they see exactly what the signed-in user may see.
"""

import json
from dataclasses import dataclass
from datetime import date

from django.core.serializers.json import DjangoJSONEncoder

from . import services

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
    start, end = _date(arguments, "start"), _date(arguments, "end")
    if start and end and end < start:
        raise RpcError(INVALID_PARAMS, "end is before start")
    return services.overview(user, start, end)


DATE = {"type": "string", "format": "date"}
TOOLS = {
    t.name: t
    for t in [
        Tool(
            name="get_overview",
            title="Who is where",
            description=(
                "Trips (stays) and events for you and the people you follow, "
                "between two optional dates (YYYY-MM-DD). Each stay has a level: "
                "'busy' (away, place hidden), 'location' (city only) or "
                "'details'/'owner'. Start here."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "start": {**DATE, "description": "First day, inclusive"},
                    "end": {**DATE, "description": "Last day, inclusive"},
                },
                "additionalProperties": False,
            },
            scope="read",
            run=_get_overview,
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

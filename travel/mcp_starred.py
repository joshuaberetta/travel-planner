"""Connector tools for starred places and the lists they are shared in."""

from django.conf import settings

from . import starred
from .mcp import DRY_RUN, Tool, _int, _schema, _text
from .mcp_social import ID, TEXT, _checked, _code, _run
from .models_social import Tip
from .pages import url


def _row(tip: Tip, also=()) -> dict:
    d = starred.place_dict(tip, also)
    return {
        # Friends whose tip on this same place the user may read. Nobody is
        # told that the user has it.
        "also_recommended_by": d["also"],
        "place_id": d["id"],
        "title": d["title"],
        "city": d["city"],
        "country": d["country_name"],
        "kind": d["kind"],
        "note_for_friends": d["note"],
        "link": d["link"],
        "lat": d["lat"],
        "lng": d["lng"],
        "google_place_id": d["google_place_id"],
        # Where "Open in maps" goes.
        "map_link": d["map_link"],
        "been": d["been"],
        # The user's own, never on a shared list.
        "recommended_by": d["recommended_by"],
        "private_note": d["private_note"],
        "list_ids": d["lists"],
        # The user's own adventures it is linked to (link_adventure_places).
        "adventures": [{"id": a["id"], "title": a["title"]} for a in d["adventures"]],
    }


def _list_row(found) -> dict:
    d = starred.list_dict(found)
    link = settings.SITE_URL + d["link"] if d["link"] else None
    return {
        "list_id": d["id"],
        "name": d["name"],
        "intro": d["intro"],
        "places": d["count"],
        "shared": d["shared"],
        "public_link": link,
    }


def _list_places(user, arguments: dict, channel: str = "mcp") -> dict:
    rows = starred.places(user)
    list_id = _int(arguments, "list_id")
    if list_id is not None:
        rows = rows.filter(lists=_checked(lambda: starred.get_list(user, list_id)))
    if _text(arguments, "country"):
        rows = rows.filter(country=_code(_text(arguments, "country")))
    if _text(arguments, "kind"):
        rows = rows.filter(kind=_text(arguments, "kind"))
    if isinstance(arguments.get("been"), bool):
        rows = rows.filter(been=arguments["been"])
    rows = list(rows[:500])
    also = starred.also(user, rows)
    return {
        "places": [_row(t, also.get(t.pk, ())) for t in rows],
        "lists": [_list_row(x) for x in starred.lists(user)],
        "url": url("starred"),
    }


def _save_place(user, arguments: dict, channel: str = "mcp") -> dict:
    place_id = _int(arguments, "place_id")
    names = {"note_for_friends": "body"}
    data = {
        names.get(k, k): arguments[k]
        for k in (
            "title", "city", "kind", "note_for_friends", "link", "lat", "lng", "been",
            "recommended_by", "private_note", "google_place_id",
        )
        if k in arguments
    }  # fmt: skip
    if _text(arguments, "country"):
        data["country"] = _code(_text(arguments, "country"))
    if isinstance(arguments.get("list_ids"), list):
        data["lists"] = [int(x) for x in arguments["list_ids"]]

    copy_of = _int(arguments, "copy_of")

    def change():
        for pk in data.get("lists", []):
            starred.get_list(user, pk)
        if copy_of is not None:
            if place_id is not None:
                raise starred.TipError("Give copy_of or place_id, not both.")
            # Their place, the user's own star: only what the user said goes on top.
            made, new = starred.save_from(user, starred.from_friend(user, copy_of))
            own = {k: v for k, v in data.items() if k in COPY_KEEPS}
            tip = starred.save(user, own, made.pk) if own else made
            tip = starred.places(user).get(pk=tip.pk)
            return {"place": _row(tip), "already_starred": not new, "url": url("starred")}, None
        if place_id is None and "country" not in data:
            raise starred.TipError("Say which country the place is in.")
        tip = starred.save(user, data, place_id)
        tip = starred.places(user).get(pk=tip.pk)
        return {"place": _row(tip), "url": url("starred")}, None

    return _run(arguments, change)


def _save_list(user, arguments: dict, channel: str = "mcp") -> dict:
    list_id = _int(arguments, "list_id")

    def change():
        found = starred.save_list(
            user,
            arguments.get("name"),
            arguments.get("intro"),
            list_id,
        )
        add, remove = arguments.get("add_place_ids") or [], arguments.get("remove_place_ids") or []
        if add or remove:
            starred.change_places(user, found.pk, add, remove)
        found = starred.lists(user).get(pk=found.pk)
        return {"list": _list_row(found), "url": url("starred")}, None

    return _run(arguments, change)


def _remove_list(user, arguments: dict, channel: str = "mcp") -> dict:
    list_id = _int(arguments, "list_id", required=True)

    def change():
        return {"removed": starred.delete_list(user, list_id)}, None

    return _run(arguments, change)


def _share_list(user, arguments: dict, channel: str = "mcp") -> dict:
    list_id = _int(arguments, "list_id", required=True)
    action = _text(arguments, "action") or "make"

    def change():
        if action not in ("make", "replace", "stop"):
            raise starred.TipError("action is make, replace or stop.")
        found = starred.get_list(user, list_id)
        if action == "stop":
            found = starred.unshare(user, list_id)
        elif action == "replace" or not found.token:
            found = starred.share(user, list_id)
        found = starred.lists(user).get(pk=found.pk)
        return {"list": _list_row(found)}, None

    return _run(arguments, change)


# What the user may add to a place saved from a friend's tip, in the same call.
COPY_KEEPS = ("body", "been", "private_note", "recommended_by", "lists", "kind")

PLACE_PROPS = {
    "copy_of": {
        "type": "integer",
        "description": "A friend's tip_id from get_tips: star that same place for the user",
    },
    "title": {"type": "string", "maxLength": 120, "description": "The place's name"},
    "country": TEXT,
    "city": TEXT,
    "kind": {"type": "string", "enum": list(Tip.Kind.values)},
    "note_for_friends": {
        "type": "string",
        "maxLength": 1000,
        "description": "Why it's worth it. Read by friends and on shared lists",
    },
    "link": {"type": "string", "description": "A map link or the place's own page"},
    "lat": {"type": "number"},
    "lng": {"type": "number"},
    "google_place_id": {
        "type": "string",
        "maxLength": 255,
        "description": (
            "Google's id for the place (such as ChIJ...), so that its map link opens exactly "
            "that place and not a list of branches. If you can look places up, do so and "
            "always send it, above all for a chain. Only one you looked up, never a guess; "
            "empty text removes it. A full Google Maps link in link that carries it sets it too"
        ),
    },
    "been": {
        "type": "boolean",
        "description": "false for somewhere the user was told about and hasn't been. Default true",
    },
    "recommended_by": {"type": "string", "description": "Who told the user. Never shared"},
    "private_note": {"type": "string", "maxLength": 1000, "description": "Never shared"},
    "list_ids": {
        "type": "array",
        "items": ID,
        "description": "Every list it should be on (replaces the ones it is on)",
    },
}

TOOLS = [
    Tool(
        name="list_starred_places",
        title="Starred places and lists",
        description=(
            "The user's starred places (somewhere they recommend, or were told about and want "
            "to go) and the named lists they are grouped in. Filter by list_id, country, kind "
            "or been. A list's public_link, when it has one, opens it for anyone without an "
            "account."
        ),
        input_schema=_schema(
            {
                "list_id": ID,
                "country": TEXT,
                "kind": {"type": "string", "enum": list(Tip.Kind.values)},
                "been": {"type": "boolean"},
            }
        ),
        scope="read",
        run=_list_places,
        read_only=True,
    ),
    Tool(
        name="save_starred_place",
        title="Star a place, or change one",
        description=(
            "Save a place the user recommends or wants to go to, with place_id to change one. "
            "A starred place is also a tip: one the user has been to is read by friends who "
            "may see their travel history, and note_for_friends shows on any shared list it "
            "is on, so write only what the user said. recommended_by and private_note stay "
            "with the user. Give lat and lng when you know the spot; a map link that carries "
            "coordinates fills them in; without them the place is listed but not pinned. "
            "With copy_of (a friend's tip_id from get_tips) it stars that same place for "
            "the user: only the place's name, where it is, kind and link come across, "
            "never the friend's words, and the friend isn't told. "
            "remove_tip with the same id removes it."
        ),
        input_schema=_schema({"place_id": ID, **PLACE_PROPS, "dry_run": DRY_RUN}),
        scope="write",
        read_only=False,
        run=_save_place,
        destructive=True,
    ),
    Tool(
        name="save_place_list",
        title="Make or change a list of starred places",
        description=(
            "A named list such as 'Cape Town' (list_id to change one): its name, a line of "
            "intro shown at the top, and places to add or take off. A place can be on several "
            "lists. This never makes a list public: that is share_place_list."
        ),
        input_schema=_schema(
            {
                "list_id": ID,
                "name": {"type": "string", "maxLength": 80},
                "intro": {"type": "string", "maxLength": 300},
                "add_place_ids": {"type": "array", "items": ID},
                "remove_place_ids": {"type": "array", "items": ID},
                "dry_run": DRY_RUN,
            }
        ),
        scope="write",
        read_only=False,
        run=_save_list,
        destructive=True,
    ),
    Tool(
        name="remove_place_list",
        title="Remove a list of starred places",
        description="Delete a list; its link stops working. The places stay starred.",
        input_schema=_schema({"list_id": ID, "dry_run": DRY_RUN}, ("list_id",)),
        scope="write",
        read_only=False,
        destructive=True,
        run=_remove_list,
    ),
    Tool(
        name="share_place_list",
        title="Make, replace or switch off a list's public link",
        description=(
            "Only when the user asks. make gives the list a link that anyone can open without "
            "an account (it returns the existing one if there is one); replace makes a new "
            "link and the old one stops working; stop switches it off. The page shows each "
            "place, its note for friends and its links: never the private note, who "
            "recommended it, or the user's trips."
        ),
        input_schema=_schema(
            {
                "list_id": ID,
                "action": {"type": "string", "enum": ["make", "replace", "stop"]},
                "dry_run": DRY_RUN,
            },
            ("list_id",),
        ),
        scope="write",
        read_only=False,
        run=_share_list,
        destructive=True,
        open_world=True,
    ),
]

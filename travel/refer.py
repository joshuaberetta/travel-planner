"""How to speak of the people in what a tool returned.

The assistant is told never to guess a person's gender, and still wrote "her"
now and then. So the rule also stands beside the name: the first time another
person comes up in a result, "refer_to_them_as": "Ana or they".
"""

import json

from django.db.models import Q

from . import access, group
from .models import Follow, Person

FIELD = "refer_to_them_as"
KEYS = (
    "person", "name", "who", "with", "by", "owner", "author", "assignee", "people",
    "companions", "travellers", "members", "going",
)  # fmt: skip
# A row with one of these is a place, a file or a sum, whatever its name.
NOT_A_PERSON = {"country", "lat", "size", "currency", "place_id"}


def mark(user, text: str) -> str:
    """A tool's JSON answer with the field put in. Anything else as it is."""
    try:
        data = json.loads(text)
    except ValueError:
        return text
    found: list[tuple[dict, list[str]]] = []
    _collect(data, found)
    known = _known(user, {name for _row, names in found for name in names})
    if not known:
        return text
    for row, names in found:
        new = [n for n in dict.fromkeys(names) if n in known]
        if new:
            known -= set(new)
            row[FIELD] = f"{', '.join(new)} or they"
    return json.dumps(data, ensure_ascii=False)


def _collect(node, found) -> None:
    if isinstance(node, list):
        for one in node:
            _collect(one, found)
    elif isinstance(node, dict):
        names = []
        for key, value in node.items():
            if key in KEYS and not (key == "name" and NOT_A_PERSON & node.keys()):
                values = value if isinstance(value, list) else [value]
                names += [v for v in values if isinstance(v, str) and 0 < len(v) <= 120]
        if names:
            found.append((node, names))
        for value in list(node.values()):
            _collect(value, found)


def _known(user, names) -> set[str]:
    """Which of these are the names of people this person deals with."""
    if not names:
        return set()
    follows = Follow.objects.filter(followed=user).values("follower_id")
    others = Person.objects.filter(name__in=names).filter(
        Q(pk__in=access.visible_people(user).values("pk"))
        | Q(user_id__in=follows)
        | Q(user_id__in=group.together_ids(user))
    )
    return set(others.exclude(user=user).values_list("name", flat=True))

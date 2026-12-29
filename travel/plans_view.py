"""What the timeline, lines, map and list show when they open.

The standard view is only the user, with ideas and what is over left out. A
user can keep another as their own default: which people, ideas, the past,
and the kinds of stay. It is only about what is drawn: overlaps, emails and
what a connected assistant is told always work on everything. Nobody else
can see it, or notice it. The browser applies it (components/filters.tsx).
"""

from . import access
from .models import Category, Status

ME, NEAR, EVERYONE = "me", "near", "everyone"
GROUPS = (ME, NEAR, EVERYONE)
STANDARD = {"people": ME, "ideas": False, "past": False, "category": [], "status": []}
MOST_PEOPLE = 200


class ViewError(ValueError):
    pass


def saved(user) -> dict | None:
    """The user's own default, or None while they have none. Someone who was
    deleted, or whose plans the user no longer sees, is dropped without a
    word; when nobody is left it is only the user."""
    kept = user.profile.plans_view
    if not kept:
        return None
    view = {**STANDARD, **{k: v for k, v in kept.items() if k in STANDARD}}
    if isinstance(view["people"], list):
        there = set(
            access.visible_people(user).filter(pk__in=view["people"]).values_list("pk", flat=True)
        )
        view["people"] = [pk for pk in view["people"] if pk in there] or ME
    return view


def _people(user, value):
    if value in GROUPS:
        return value
    if not isinstance(value, list) or not value or len(value) > MOST_PEOPLE:
        raise ViewError("people is me, near, everyone, or a list of person ids")
    if any(isinstance(pk, bool) or not isinstance(pk, int) for pk in value):
        raise ViewError("people is me, near, everyone, or a list of person ids")
    wanted = list(dict.fromkeys(value))
    there = set(access.visible_people(user).filter(pk__in=wanted).values_list("pk", flat=True))
    if missing := [str(pk) for pk in wanted if pk not in there]:
        raise ViewError(f"No person you can see with id {', '.join(missing)}")
    return wanted


def _some(value, choices) -> list:
    if not isinstance(value, list) or any(v not in choices for v in value):
        raise ViewError(f"a list of: {', '.join(choices)}")
    return [c for c in choices if c in value]


def change(user, given: dict) -> dict | None:
    """Keep `given` (some or all of STANDARD's keys) as the user's default,
    over what they had. Not saved: the caller saves the profile."""
    view = saved(user) or dict(STANDARD)
    if "people" in given:
        view["people"] = _people(user, given["people"])
    for key in ("ideas", "past"):
        if key in given:
            if not isinstance(given[key], bool):
                raise ViewError(f"{key} is true or false")
            view[key] = given[key]
    if "category" in given:
        view["category"] = _some(given["category"], Category.values)
    if "status" in given:
        view["status"] = _some(given["status"], Status.values)
    user.profile.plans_view = view
    return view


def forget(user) -> None:
    """Back to the standard view. Not saved, as above."""
    user.profile.plans_view = {}

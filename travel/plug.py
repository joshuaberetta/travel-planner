"""Parts of the app that live in a folder of their own, next to this one.

Such a part is a Django app that adds itself here when it starts. Everything
the rest of the app needs to know about it goes through its Part: who may open
it, its place in the menu, its pages, connector tools and permission, and what
goes into the account download. This package never names one, so taking a part
out is taking its folder out (and its line in INSTALLED_APPS).

A part is open only to the people invited to it (travel/switches.py), or, if it
says so, to everyone; and only while `ready` says that the server has what it
needs. For anyone else there is
no sign of it: its addresses, tools and permission are unknown ones, and its
code and words are not in the files that every page loads.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from django.urls import include, path, reverse


@dataclass(frozen=True)
class Part:
    key: str  # the invitation's name, on Profile.invited
    about: str  # its name in the back office, which is in English
    label: str  # its name in the menu
    ready: Callable[[], bool]
    # What of a person's goes into the download of their account. Asked for
    # everyone, invited or not: what is kept is theirs.
    export: Callable[[object], dict]
    scope: str  # the connector permission its tools need, never a default
    scope_label: str
    icon: str = ""
    # Its own pages. None of these for one whose pages are the app's (travel/urls.py).
    app: str = ""  # its url namespace
    home: str = ""  # the url name of its first page
    urls: str = ""  # its urlconf
    everyone: bool = False  # open without an invitation
    tools: Callable[[], list] = field(default=list)
    # What Vee is told, for someone who asks about it there. Vee gets no tool.
    vee: str = ""


_PARTS: dict[str, Part] = {}


def add(part: Part) -> None:
    _PARTS[part.key] = part


def parts() -> list[Part]:
    """Those the server is ready for."""
    return [p for p in _PARTS.values() if p.ready()]


def by_invitation() -> list[Part]:
    return [p for p in parts() if not p.everyone]


def keys() -> set[str]:
    return {p.key for p in by_invitation()}


def urlpatterns() -> list:
    return [path("", include(p.urls)) for p in _PARTS.values() if p.urls]


def open_to(user) -> list[Part]:
    """The parts this person may open."""
    if not getattr(user, "is_authenticated", False):
        return []
    held = user.profile.invited
    held = held if isinstance(held, list) else ()
    return [p for p in parts() if p.everyone or p.key in held]


def menu(user, app_name: str) -> list[dict]:
    """Their places in the menu, after everything else."""
    return [
        {
            "key": p.key,
            "label": p.label,
            "icon": p.icon,
            "url": reverse(f"{p.app}:{p.home}"),
            "active": app_name == p.app,
            "exact": app_name == p.app,
            "count": 0,
            "count_title": "",
            "starts": True,
        }
        for p in open_to(user)
        if p.home
    ]


def tools(user) -> dict:
    """The connector tools of the parts this person may open, by name."""
    return {t.name: t for p in open_to(user) for t in p.tools()}


def for_vee(user) -> str:
    return "".join(f"\n\n{p.vee}" for p in open_to(user) if p.vee)


def scopes(user) -> dict[str, str]:
    """The connector permissions this person can give, and what each says."""
    return {p.scope: p.scope_label for p in open_to(user)}


def all_scopes() -> dict[str, str]:
    return {p.scope: p.scope_label for p in _PARTS.values()}


def export_for(user) -> dict:
    out = {}
    for part in _PARTS.values():
        if found := part.export(user):
            out[part.key] = found
    return out

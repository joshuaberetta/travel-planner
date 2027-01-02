"""One switch per feature (Profile.menu and Profile.invited).

Two kinds. A "choice" feature is for everyone: its switch, in Profile, says
only whether it has a place in the menu, and for some (`home`) on Home. Its pages, connector
tools and links from other people work either way. Until someone chooses, it
shows once there is something in it. An "invited" feature is open only to the
people the site's owner invited: for anyone else its pages answer "not found",
its connector tools aren't there, and nothing in the app mentions it. Taking
an invitation away deletes nothing.

To add one: an entry in FEATURES, and its pages in travel/nav.py. An invited
one also needs @invited_only(key) on every page and its tools in tools()."""

import logging
from dataclasses import dataclass
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.db.models import Exists, Q
from django.http import Http404
from django.utils.translation import gettext_lazy as _l

from . import plug
from .models import (
    Adventure,
    Budget,
    Expense,
    Happening,
    HappeningGoing,
    Loan,
    Profile,
    Tip,
    TipRequest,
    TripMember,
    VisitedCity,
    VisitedCountry,
)
from .models_bucket import AdventureInterest
from .models_budget import Bucket
from .models_lists import AdventureList, ListMember
from .models_social import PlaceList
from .services import ServiceError

log = logging.getLogger(__name__)
CHOICE, INVITED = "choice", "invited"


@dataclass(frozen=True)
class Feature:
    key: str
    label: str
    about: str
    kind: str = CHOICE
    home: bool = False  # has a place on Home as well as in the menu


FEATURES = (
    Feature(
        "money", _l("Money"), _l("What you spend, budgets, shared pots and money lent."), home=True
    ),
    Feature("bucket", _l("Adventures"), _l("Adventures for someday, alone or with friends.")),
    Feature("starred", _l("Starred places"), _l("Places you recommend or want to go to.")),
    Feature("history", _l("Been there"), _l("The countries and cities you have been to.")),
    Feature("lines", _l("Lines"), _l("Your plans and friends' as routes side by side.")),
    Feature("where_next", _l("Where next"), _l("Ideas for a gap in your plans, by season.")),
    Feature("whats_on", _l("What's on"), _l("Events and meetups where you will be."), home=True),
    Feature("packing", _l("Packing lists"), _l("What to take along, ticked off as you pack.")),
    # Seen only in the back office, which is in English.
    Feature("claims", "Insurance claims", "Policies, claims and their documents.", INVITED),
    Feature("boards", "Handoff boards", "Boards for an outside agent, and open threads.", INVITED),
)
BY_KEY = {f.key: f for f in FEATURES}
CHOICES = tuple(f.key for f in FEATURES if f.kind == CHOICE)
INVITED_KEYS = tuple(f.key for f in FEATURES if f.kind == INVITED)


def _data(user) -> dict:
    """What says a feature is in use, for each choice that can hold something.
    Something waiting for an answer counts: it would go unseen otherwise."""
    waiting = (TripMember.Status.JOINED, TripMember.Status.INVITED)
    return {
        "money": (
            Expense.objects.filter(owner=user),
            Budget.objects.filter(owner=user),
            Bucket.objects.filter(owner=user),
            Loan.objects.filter(owner=user),
            TripMember.objects.filter(user=user, trip__pot=True, status__in=waiting),
        ),
        "bucket": (
            Adventure.objects.filter(owner=user),
            AdventureInterest.objects.filter(user=user),
            AdventureList.objects.filter(owner=user),
            ListMember.objects.filter(user=user).exclude(status=ListMember.Status.REMOVED),
        ),
        "starred": (Tip.objects.filter(author=user), PlaceList.objects.filter(owner=user)),
        "history": (
            VisitedCountry.objects.filter(user=user),
            VisitedCity.objects.filter(user=user),
            TipRequest.objects.filter(asked=user, status=TipRequest.Status.OPEN),
        ),
        "whats_on": (
            Happening.objects.filter(added_by=user),
            HappeningGoing.objects.filter(user=user),
        ),
    }


def choices(user) -> dict[str, bool]:
    """Each choice, on or off: what the person chose, else whether it holds
    something. One query at most, and none once everything has been chosen."""
    chosen = user.profile.menu if isinstance(user.profile.menu, dict) else {}
    out = {key: bool(chosen.get(key)) for key in CHOICES}
    unsaid = {k: found for k, found in _data(user).items() if k not in chosen}
    if unsaid:
        wanted = {}
        for key, querysets in unsaid.items():
            either = Q()
            for found in querysets:
                either |= Q(Exists(found))
            wanted[f"has_{key}"] = either
        row = Profile.objects.filter(pk=user.profile.pk).annotate(**wanted).values(*wanted).get()
        out |= {key: row[f"has_{key}"] for key in unsaid}
    return out


def invited(user) -> set[str]:
    held = user.profile.invited
    return set(held if isinstance(held, list) else ()) & {*INVITED_KEYS, *plug.keys()}


def shown(user) -> set[str]:
    """Every feature that has a place in this person's menu. Work it out once
    for a page (travel/pages.py keeps it on the request)."""
    return {key for key, yes in choices(user).items() if yes} | invited(user)


def on(user, key: str) -> bool:
    return key in invited(user) if BY_KEY[key].kind == INVITED else choices(user)[key]


def choose(user, given: dict[str, bool]) -> None:
    if unknown := set(given) - set(CHOICES):
        raise ServiceError(f"No such switch: {', '.join(sorted(unknown))}")
    held = user.profile.menu if isinstance(user.profile.menu, dict) else {}
    user.profile.menu = {**held, **{key: bool(yes) for key, yes in given.items()}}
    user.profile.save(update_fields=["menu"])


def invite(by, target, key: str, yes: bool) -> str:
    """Open an invited feature to an account, or close it again."""
    if not (by.is_superuser and by.is_active) or by.profile.is_test:
        raise ServiceError("Only the person who runs the site can do that.")
    labels = invitable()
    if key not in labels:
        raise ServiceError(f"Give one of: {', '.join(labels)}.")
    # As it is stored, so an invitation to something that is off for now stays.
    held = set(target.profile.invited if isinstance(target.profile.invited, list) else ())
    target.profile.invited = sorted(held | {key} if yes else held - {key})
    target.profile.save(update_fields=["invited"])
    log.info("account %s %s=%s by user=%s", target.pk, key, yes, by.pk)
    name, label = target.get_username(), labels[key]
    if yes:
        return f"{name} can now use {label}."
    return f"{name} can no longer open {label}. Nothing was deleted."


def invitable() -> dict[str, str]:
    """Every feature that is by invitation, with its name: for the back office."""
    return {key: BY_KEY[key].label for key in INVITED_KEYS} | {
        p.key: p.about for p in plug.by_invitation()
    }


def tools(key: str) -> frozenset:
    """The connector tools of an invited feature."""
    from . import mcp_board, mcp_claims

    return {"claims": mcp_claims.NAMES, "boards": mcp_board.NAMES}[key]


def invited_only(key: str):
    """For a page of an invited feature: signed in and invited, else 404."""

    def wrap(view):
        @wraps(view)
        def inner(request, *args, **kwargs):
            if key not in invited(request.user):
                raise Http404
            return view(request, *args, **kwargs)

        return login_required(inner)

    return wrap


def rows(user) -> list[dict]:
    """The switches in Profile. Never the invited ones."""
    from . import billing

    now = choices(user)
    return [
        {
            "key": f.key,
            "label": str(f.label),
            "about": str(f.about),
            "on": now[f.key],
            "home": f.home,
            "plus": f.key == "money" and not billing.has_feature(user, "money"),
        }
        for f in FEATURES
        if f.kind == CHOICE
    ]

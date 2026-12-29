"""Who may ask to follow whom, and what happens when they do: one set of
rules for every way in.

The People page, the connector, a follow link and an accepted invitation all
come here. They read the request, call one of these functions and word the
answer; what is allowed, what is saved and which email goes out is decided
in this file alone.

Asking never says whether an account exists or why a request went nowhere:
`ask` and `ask_account` return None for both, and the caller gives the same
answer as for a request that was sent.
"""

import re

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models import Q
from django.utils import timezone

from . import billing, invites, notify, wall
from .models import Follow, FollowLevel
from .models_group import Block
from .services import NotFound


class CantFollow(Exception):
    """Not possible, for a reason the person asking may know. `reason` is one
    of the constants below; the caller words it."""

    YOURSELF, LIMIT, NOT_A_NAME, NOT_A_LEVEL = "yourself", "limit", "not_a_name", "not_a_level"

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def find_user(who: str):
    """Exact username or email (primary or verified address). No search and
    no listing, so the app never reveals who has an account."""
    who = _name(who)
    users = get_user_model().objects
    user = users.filter(Q(username__iexact=who) | Q(email__iexact=who)).first()
    if user is None and "@" in who:
        address = EmailAddress.objects.filter(email__iexact=who).select_related("user").first()
        user = address.user if address else None
    return user if user and user.is_active else None


def _name(who) -> str:
    return str(who or "").strip().lstrip("@")


def refused(user, other) -> bool:
    """These two can't follow each other: one blocked the other, one account
    is closed, or one is a made-up test account and the other a real person
    (a visitor, None, is real)."""
    if not wall.same_side(user, other) or not other.is_active:
        return True
    if user is None:
        return False
    return (
        not user.is_active
        or Block.objects.filter(
            Q(blocker=user, blocked=other) | Q(blocker=other, blocked=user)
        ).exists()
    )


def state(user, other) -> str:
    """ "" (not following), "requested" or "approved"."""
    follow = Follow.objects.filter(follower=user, followed=other).first()
    return follow.status if follow else ""


# --- Asking --------------------------------------------------------------------


def _check(user, other) -> None:
    """What the person asking is told, whoever they ask for. Someone they have
    already asked costs no place on the Free plan."""
    if other is not None and other.pk == user.pk:
        raise CantFollow(CantFollow.YOURSELF)
    if not billing.can_follow_more(user) and not (other is not None and state(user, other)):
        raise CantFollow(CantFollow.LIMIT)


def ask(user, who: str, site=notify.Site, dry_run: bool = False) -> Follow | None:
    """Ask to follow someone by username or email address. An address nobody
    has gets an invitation instead, where those are on. None when nobody was
    asked: the answer to the person is the same either way."""
    who = _name(who)
    target = find_user(who)
    if target is None and not _could_be_someone(who):
        raise CantFollow(CantFollow.NOT_A_NAME)
    _check(user, target)
    if dry_run:
        return None
    if target is not None:
        return ask_account(user, target, site)
    if "@" in who:
        invite, token = invites.create(user, who)
        if invite is not None:
            notify.invite(invite, token, site)
    return None


def _could_be_someone(who: str) -> bool:
    """A username that isn't one reads the same as one that is, so nobody can
    tell who is on here. But text that is neither can't be anyone."""
    if "@" not in who:
        return re.fullmatch(r"[\w.+-]{1,150}", who) is not None
    try:
        validate_email(who)
    except ValidationError:
        return False
    return True


def ask_account(user, other, site=notify.Site) -> Follow | None:
    """Ask to follow an account already known. The other person hears of it
    once, by email; asking again changes nothing. None when refused."""
    _check(user, other)
    if refused(user, other):
        return None
    follow, created = Follow.objects.get_or_create(follower=user, followed=other)
    if created:
        notify.follow_requested(follow, site)
    return follow


# --- Answering, changing and ending -------------------------------------------------


def follower(user, pk) -> Follow:
    """A follow of this user, waiting or approved."""
    follow = Follow.objects.filter(followed=user, pk=pk).select_related("follower__person").first()
    if follow is None:
        raise NotFound("No such follower")
    return follow


def _level(level: str) -> str:
    if level not in FollowLevel.values:
        raise CantFollow(CantFollow.NOT_A_LEVEL)
    return level


def approve(user, pk, level: str, site=notify.Site) -> Follow:
    """Let someone who asked see this user's plans, at `level`. They get an email."""
    follow = follower(user, pk)
    if follow.status != Follow.Status.REQUESTED:
        raise NotFound("No such request")
    follow.level = _level(level)
    follow.status = Follow.Status.APPROVED
    follow.approved_at = timezone.now()
    follow.save()
    notify.follow_approved(follow, site)
    return follow


def set_level(user, pk, level: str) -> Follow:
    """Change what a follower sees. They aren't told."""
    follow = follower(user, pk)
    if follow.status != Follow.Status.APPROVED:
        raise NotFound("No such follower")
    follow.level = _level(level)
    follow.save(update_fields=["level"])
    return follow


def between(user, pk) -> Follow:
    """A follow this user is on either side of."""
    follow = (
        Follow.objects.filter(Q(follower=user) | Q(followed=user), pk=pk)
        .select_related("follower__person", "followed__person")
        .first()
    )
    if follow is None:
        raise NotFound("No such follow")
    return follow


def partner(user, user_id):
    """The account with this id, if there is a follow or a request between it
    and the user, either way."""
    follow = (
        Follow.objects.filter(
            Q(follower=user, followed_id=user_id) | Q(followed=user, follower_id=user_id)
        )
        .select_related("follower__person", "followed__person")
        .first()
    )
    if follow is None:
        return None
    return follow.followed if follow.follower_id == user.pk else follow.follower


def part(user, other) -> None:
    """End every follow and request between two people, both ways. A follower
    leaves the other's sharing groups with it."""
    for pk in Follow.objects.filter(
        Q(follower=user, followed=other) | Q(follower=other, followed=user)
    ).values_list("pk", flat=True):
        end(user, pk)


def end(user, pk) -> Follow:
    """Either side can end a follow: decline or remove a follower, take back a
    request, or unfollow. No email is sent."""
    follow = between(user, pk)
    follow.delete()
    return follow

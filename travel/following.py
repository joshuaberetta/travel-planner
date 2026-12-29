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
from datetime import timedelta

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import billing, invites, notify, wall
from .models import Follow, FollowAsk, FollowLevel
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
    asked: the answer to the person is the same either way, and so is the
    line they get in their list (`waiting`)."""
    typed = str(who or "").strip()
    who = _name(who)
    target = find_user(who)
    if target is None and not _could_be_someone(who):
        raise CantFollow(CantFollow.NOT_A_NAME)
    _check(user, target)
    if dry_run:
        return None
    if target is not None:
        follow = ask_account(user, target, site)
        if follow is None or follow.status == Follow.Status.REQUESTED:
            _note(user, typed, follow=follow)
        return follow
    invite = None
    if "@" in who:
        invite, token = invites.create(user, who)
        if invite is not None:
            notify.invite(invite, token, site)
        else:
            invite = invites.waiting_for(user, who)
    _note(user, typed, invite=invite)
    return None


def _note(user, typed: str, follow=None, invite=None) -> None:
    FollowAsk.objects.update_or_create(
        user=user,
        typed=typed[:254],
        defaults={"follow": follow, "invite": invite, "created": timezone.now()},
    )


def waiting(user):
    """What the user asked for and has no answer to, in their own words. A
    line goes when they are let in or cancel, and otherwise after the days an
    invitation lasts, whatever came of it: one that stayed longer, or went
    when the other person declined, would say there is an account."""
    since = timezone.now() - timedelta(days=settings.INVITE_DAYS)
    return FollowAsk.objects.filter(user=user, created__gte=since)


def named_requests(user):
    """The user's own requests to people whose name they knew when asking (by
    a follow link, or following back)."""
    return Follow.objects.filter(
        follower=user, status=Follow.Status.REQUESTED, asks=None
    ).select_related("followed__person")


@transaction.atomic
def cancel(user, pk) -> FollowAsk:
    """Take back what was asked for, whatever it led to. Nobody is told."""
    ask = FollowAsk.objects.filter(user=user, pk=pk).first()
    if ask is None:
        raise NotFound("No such request")
    if ask.invite_id and ask.invite.accepted_at is None:
        ask.invite.delete()
    if ask.follow_id and ask.follow.status == Follow.Status.REQUESTED:
        ask.follow.delete()
    ask.delete()
    return ask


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
    follow.asks.all().delete()  # they are told, and see the name from here on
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


def _unanswered(user) -> Q:
    asked = FollowAsk.objects.filter(user=user, follow__isnull=False).values("follow_id")
    return Q(follower=user, status=Follow.Status.REQUESTED, pk__in=asked)


def between(user, pk) -> Follow:
    """A follow this user is on either side of. A request they made by typing
    a name or address reads as not there: it is in `waiting`, in their words."""
    follow = (
        Follow.objects.filter(Q(follower=user) | Q(followed=user), pk=pk)
        .exclude(_unanswered(user))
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
        .exclude(_unanswered(user))
        .select_related("follower__person", "followed__person")
        .first()
    )
    if follow is None:
        return None
    return follow.followed if follow.follower_id == user.pk else follow.follower


def part(user, other) -> None:
    """End every follow and request between two people, both ways. A follower
    leaves the other's sharing groups with it."""
    for follow in Follow.objects.filter(
        Q(follower=user, followed=other) | Q(follower=other, followed=user)
    ):
        follow.delete()


def end(user, pk) -> Follow:
    """Either side can end a follow: decline or remove a follower, take back a
    request, or unfollow. No email is sent."""
    follow = between(user, pk)
    follow.delete()
    return follow

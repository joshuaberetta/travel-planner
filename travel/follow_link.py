"""A follow link: one address a person can post anywhere ("follow my travels").
Whoever opens it can ask to follow them, making an account first if they have
none. It only ever makes a request: the person still approves each one and
chooses what that follower sees, as for any other request."""

from django.utils.translation import gettext as _

from . import billing, wall
from .models import Follow, Profile
from .models_group import Block, new_token

SESSION_KEY = "travel_follow_link"


class LinkError(Exception):
    pass


def link(user) -> str:
    """The user's follow link token, made the first time it is asked for."""
    profile = user.profile
    if not profile.follow_token:
        profile.follow_token = new_token()
        profile.save(update_fields=["follow_token"])
    return profile.follow_token


def stop(user) -> None:
    """Turn the link off. One made later is a new link; the old one stays dead."""
    Profile.objects.filter(user=user).update(follow_token=None)


def owner(token: str):
    """Whose link this is, or None."""
    if not token:
        return None
    profile = (
        Profile.objects.filter(follow_token=token, user__is_active=True)
        .select_related("user__person")
        .first()
    )
    return profile.user if profile else None


def from_session(request):
    found = owner(request.session.get(SESSION_KEY, ""))
    # A made-up account's link never brings in someone new: they would be real.
    return None if wall.is_test(found) else found


def blocked(user, other) -> bool:
    """These two can't follow each other: one blocked the other, or one is a
    made-up test account and the other a real person (a visitor is real)."""
    if not wall.same_side(user, other):
        return True
    return Block.objects.filter(blocker=user, blocked=other).exists() or (
        Block.objects.filter(blocker=other, blocked=user).exists()
    )


def state(user, other) -> str:
    """ "" (not following), "requested" or "approved"."""
    follow = Follow.objects.filter(follower=user, followed=other).first()
    return follow.status if follow else ""


def ask(user, other) -> tuple[Follow, bool]:
    """Ask to follow the link's owner. Returns the follow and whether it is new."""
    if user.pk == other.pk:
        raise LinkError(_("That's you."))
    if not billing.can_follow_more(user) and not state(user, other):
        raise LinkError(
            _("The Free plan follows up to %(max)s people. Plus has no limit: see Pricing.")
            % {"max": billing.settings.FREE_FOLLOW_LIMIT}
        )
    return Follow.objects.get_or_create(follower=user, followed=other)

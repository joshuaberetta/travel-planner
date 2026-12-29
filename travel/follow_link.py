"""A follow link: one address a person can post anywhere ("follow my travels").
Whoever opens it can ask to follow them, making an account first if they have
none. It only ever makes a request: the person still approves each one and
chooses what that follower sees, as for any other request. The rules for
asking are in travel/following.py."""

from . import wall
from .models import Profile
from .models_group import new_token

SESSION_KEY = "travel_follow_link"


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

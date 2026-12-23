"""Emails about where friends are: "Tomas is in Japan", "Inès is in Spain too".

Only ever what a follower may already see on the Right now page: the city
someone chose to show (travel/now.py), to followers they approved at Location
level or above. When that city moves to another country:

- their followers hear which country, unless they switched it off;
- a follower who is in that country, or within NEAR_KM of the city, hears
  that instead ("near you");
- the person who moved hears who they follow that is already there or near.

Home is never news: coming back to a home base is recorded and tells nobody.
One email per person per move, and `CurrentPlace.told_country` records what
was last told, so running this often sends nothing twice.
"""

import logging

from . import notify, now
from .geo import haversine_km
from .language import speaking
from .models import Follow
from .models_social import CurrentPlace

log = logging.getLogger(__name__)

NEAR_KM = 400  # about a neighbouring country: a short flight or a day by train


def _near(a: dict, b: dict) -> bool:
    return haversine_km(a["lat"], a["lng"], b["lat"], b["lng"]) <= NEAR_KM


def _closeness(mine: dict | None, theirs: dict) -> str:
    """ "same" (country), "near" or ""."""
    if not mine:
        return ""
    if mine["country"] and mine["country"] == theirs["country"]:
        return "same"
    return "near" if _near(mine, theirs) else ""


def moved() -> list[tuple[CurrentPlace, dict]]:
    """People whose shown city is in another country than was last told, with
    where they are now. Records the new country as told."""
    out = []
    rows = CurrentPlace.objects.exclude(mode=CurrentPlace.Mode.OFF).select_related("user")
    for row in rows:
        spot = now.mine(row.user)
        country = (spot or {}).get("country") or ""
        if not spot or country == (row.told_country or ""):
            if spot and row.told_country is None:
                CurrentPlace.objects.filter(pk=row.pk).update(told_country=country)
            continue
        first = row.told_country is None  # seen for the first time: note it, tell nobody
        changed = CurrentPlace.objects.filter(pk=row.pk, told_country=row.told_country).update(
            told_country=country
        )
        if changed and not first and country and spot["source"] != "home":
            out.append((row, spot))
    return out


def tell_followers(user, spot: dict) -> int:
    """Tell the followers who may see it and want to hear."""
    sent = 0
    follows = (
        Follow.objects.filter(followed=user, status=Follow.Status.APPROVED)
        .exclude(level="busy")
        .select_related("follower__profile")
    )
    for follow in follows:
        reader = follow.follower
        profile = reader.profile
        if not (profile.friend_country_emails or profile.friend_near_emails):
            continue
        # What this follower sees of them, by the same rules as the page.
        seen = next((f for f in now.friends(reader) if f["username"] == user.username), None)
        if not seen or seen["country"] != spot["country"]:
            continue
        close = _closeness(now.mine(reader), seen)
        if close and not profile.friend_near_emails:
            close = ""
        if not close and not profile.friend_country_emails:
            continue
        with speaking(reader):
            sent += notify.friend_moved(reader, seen, close)
    return sent


def tell_mover(user, spot: dict) -> bool:
    """Tell the person who moved which of the people they follow are there or near."""
    if not user.profile.friend_near_emails:
        return False
    there = [(f, _closeness(spot, f)) for f in now.friends(user)]
    there = [(f, close) for f, close in there if close]
    if not there:
        return False
    with speaking(user):
        return notify.friends_nearby(user, spot, there)


def send() -> int:
    """Everything due. Returns how many emails went out."""
    sent = 0
    for row, spot in moved():
        try:
            sent += tell_followers(row.user, spot) + tell_mover(row.user, spot)
        except Exception:  # noqa: BLE001 - one person's trouble must not stop the rest
            log.exception("Could not tell friends where user %s is", row.user_id)
    return sent

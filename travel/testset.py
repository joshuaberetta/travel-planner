"""A small set of made-up people on the live site, for trying it out without
anyone's real account.

They are walled off from real people (travel/wall.py). None has a password:
the only way in is a link that works once, for a few minutes, made by
someone who runs the site, and only while the switch is on. The switch is
off until that person turns it on, and turning it off signs every test
account out at its next request.
"""

import hashlib
import logging
import secrets
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from . import costs, group, history, notify, office, pots, switches, test_ai, wall
from .models import (
    Expense,
    Follow,
    FollowLevel,
    Place,
    PlaceBrief,
    PlaceGuide,
    Stay,
    TestSignIn,
    TestSwitch,
    Trip,
    VaccineRules,
    VisaRules,
    Visibility,
)
from .models_group import TripStop
from .services import ServiceError

log = logging.getLogger(__name__)

MINUTES = 10  # how long a sign-in link works
HOURS = 12  # how long a test account stays signed in
OPEN_LINKS = 20  # unused links at one time

# username, name, home currency, language, colour, on a paid plan
PEOPLE = [
    ("test-ana", "Ana Test", "EUR", "es", "#c0392b", True),
    ("test-bo", "Bo Test", "USD", "en", "#2471a3", True),
    ("test-chidi", "Chidi Test", "GBP", "en", "#1e8449", True),
    ("test-dara", "Dara Test", "THB", "fr", "#b9770e", True),
    ("test-eli", "Eli Test", "JPY", "ar", "#7d3c98", True),
    ("test-fay", "Fay Test", "CAD", "en", "#566573", False),  # the free plan, and knows nobody
]
# who follows whom, approved or still asking, and how much they see
FOLLOWS = [
    ("test-ana", "test-bo", True, FollowLevel.DETAILS),
    ("test-bo", "test-ana", True, FollowLevel.FULL),
    ("test-ana", "test-eli", True, FollowLevel.LOCATION),
    ("test-eli", "test-ana", True, FollowLevel.DETAILS),
    ("test-chidi", "test-ana", True, FollowLevel.BUSY),  # one way only
    ("test-dara", "test-bo", False, FollowLevel.LOCATION),  # still waiting
]
PLACES = {
    "lisbon": ("Lisbon", "PT", 38.7223, -9.1393),
    "porto": ("Porto", "PT", 41.1579, -8.6291),
    "bangkok": ("Bangkok", "TH", 13.7563, 100.5018),
    "kyoto": ("Kyoto", "JP", 35.0116, 135.7681),
    "montreal": ("Montreal", "CA", 45.5019, -73.5674),
}
# who, where, days from today (start, end), title
STAYS = [
    ("test-ana", "lisbon", -2, 12, "Lisbon flat"),
    ("test-ana", "porto", 12, 16, "Porto"),
    ("test-bo", "lisbon", 3, 9, "Lisbon visit"),  # overlaps Ana and Eli
    ("test-eli", "lisbon", 6, 10, "Lisbon stopover"),
    ("test-chidi", "porto", 10, 18, "Porto"),
    ("test-dara", "bangkok", 1, 30, "Bangkok"),
    ("test-eli", "kyoto", 20, 34, "Kyoto"),
    ("test-fay", "montreal", 0, 14, "Montreal"),
]
BEEN = {
    "test-ana": "PT ES FR IT MA",
    "test-bo": "US MX PT",
    "test-chidi": "GB NG PT FR",
    "test-dara": "TH VN FR",
    "test-eli": "JP KR PT",
    "test-fay": "CA",
}
POT = "Test flat share"
TRIP = "Test trip to Porto"
# Has every feature in the menu and every one by invitation that is on when the
# set is built (net worth needs its key); the rest have a new account's short menu.
ALL_ON = "test-ana"


class TestSetError(ServiceError):
    pass


# --- Who, and whether -----------------------------------------------------------


def may_run(user) -> bool:
    """Only a superuser who runs the site switches this, resets it or makes links."""
    return bool(office.allowed(user) and user.is_superuser)


def _need(user) -> None:
    if not may_run(user):
        raise TestSetError("Only the person who runs the site can do that.")


def is_on() -> bool:
    return TestSwitch.objects.filter(pk=1, on=True).exists()


def users():
    return (
        get_user_model()
        .objects.filter(profile__is_test=True)
        .select_related("profile", "person")
        .order_by("username")
    )


def state() -> dict:
    """What the back office and the connector show."""
    return {
        "on": is_on(),
        "ai": test_ai.state(),
        "link_minutes": MINUTES,
        "people": [
            {
                "username": u.username,
                "name": u.person.name,
                "home_currency": u.profile.home_currency,
                "language": u.profile.language,
                "plan": "plus" if u.profile.complimentary else "free",
                "follows": sorted(
                    Follow.objects.filter(follower=u, status=Follow.Status.APPROVED).values_list(
                        "followed__username", flat=True
                    )
                ),
            }
            for u in users()
        ],
    }


# --- The switch -----------------------------------------------------------------


@transaction.atomic
def turn(by, on: bool) -> str:
    _need(by)
    TestSwitch.objects.update_or_create(
        pk=1,
        defaults={"on": bool(on), "changed_at": timezone.now(), "changed_by": by}
        | ({} if on else {"ai_until": None}),
    )
    TestSignIn.objects.all().delete()  # no link made before outlives a change
    log.info("test accounts turned %s by user=%s", "on" if on else "off", by.pk)
    if not on:
        return "Test accounts are off. Nobody can sign into one, and those signed in are out."
    if not users().exists():
        _build()
    return "Test accounts are on. Make a sign-in link for the one you want."


def turn_ai(by, on: bool) -> str:
    """AI for the test accounts, for a day at a time (travel/test_ai.py): from
    the back office, or by an app the owner let run the site (office_test_ai)."""
    _need(by)
    if on:
        if not is_on():
            raise TestSetError("Turn the test accounts on first.")
        if not settings.AGENT_ENABLED:
            raise TestSetError("AI isn't set up on this server.")
        if test_ai.budget() <= 0:
            raise TestSetError("The test accounts' AI budget is 0 on this server.")
    ends = timezone.now() + timedelta(hours=test_ai.HOURS) if on else None
    TestSwitch.objects.filter(pk=1).update(ai_until=ends)
    log.info("AI for test accounts turned %s by user=%s", "on" if on else "off", by.pk)
    if not on:
        return "AI is off for the test accounts."
    return f"AI is on for the test accounts. It turns itself off in {test_ai.HOURS} hours."


# --- The people -----------------------------------------------------------------


@transaction.atomic
def reset(by) -> str:
    """Back to the known start: every test account and all it made is deleted
    and built again."""
    _need(by)
    wipe()
    _build()
    log.info("test accounts reset by user=%s", by.pk)
    return f"The {len(PEOPLE)} test accounts are back to their start."


def wipe() -> int:
    """Delete every test account, with everything it owns."""
    found = list(users())
    for user in found:
        # Only what this module made is ever deleted. Anything else carrying the
        # mark is left for a person to look at.
        if user.is_staff or user.is_superuser:
            raise TestSetError(f"{user.username} has rights over the site: not deleted.")
        if not wall.test_address(user.email) or user.has_usable_password():
            raise TestSetError(f"{user.username} doesn't look like a test account: not deleted.")
    Trip.objects.filter(owner__in=found).delete()
    for user in found:
        user.delete()
    for shared in (PlaceBrief, PlaceGuide, VaccineRules, VisaRules):  # written because they asked
        shared.all_rows.filter(for_test=True).delete()
    return len(found)


def _build() -> None:
    User = get_user_model()
    today = timezone.localdate()
    who = {}
    for username, name, currency, language, colour, paid in PEOPLE:
        if User.objects.filter(username__iexact=username).exists():
            # A real person took the name first: theirs stays theirs.
            raise TestSetError(f"The name {username} is taken by an account that isn't a test one.")
        user = User(username=username, email=f"{username}@{wall.TEST_DOMAIN}", first_name=name)
        user.set_unusable_password()  # no way in but the one-time link
        user.save()
        profile = user.profile
        profile.is_test, profile.complimentary = True, paid
        profile.home_currency, profile.language = currency, language
        if username == ALL_ON:
            profile.menu = dict.fromkeys(switches.CHOICES, True)
            profile.invited = list(switches.invitable())
        profile.save()
        user.person.name, user.person.colour = name, colour
        user.person.save()
        who[username] = user
    for a, b, approved, level in FOLLOWS:
        Follow.objects.create(
            follower=who[a],
            followed=who[b],
            level=level,
            status=Follow.Status.APPROVED if approved else Follow.Status.REQUESTED,
            approved_at=timezone.now() if approved else None,
        )
    places = {}
    for key, (name, country, lat, lng) in PLACES.items():
        places[key], _made = Place.objects.get_or_create(
            source="test",
            source_id=key,
            defaults={"name": name, "city": name, "country": country, "lat": lat, "lng": lng},
        )
    for username, key, start, end, title in STAYS:
        Stay.objects.create(
            person=who[username].person,
            place=places[key],
            start_date=today + timedelta(days=start),
            end_date=today + timedelta(days=end),
            title=title,
            visibility=Visibility.FRIENDS,  # so followers see them, and overlaps show
        )
    for username, codes in BEEN.items():
        history.set_countries(who[username], codes.split())
        history.set_sharing(who[username], True)
    ana, bo, chidi, eli = (who[f"test-{n}"] for n in ("ana", "bo", "chidi", "eli"))
    with wall.acting(ana):  # whatever this would email, it doesn't
        _pot(ana, bo, eli, today)
        _trip(ana, bo, chidi, eli, places, today)
    for what, amount, category, work_for in (
        ("Groceries", "42.50", Expense.Kind.FOOD, ""),
        ("Metro card", "18.00", Expense.Kind.TRANSPORT, ""),
        ("Client lunch", "64.00", Expense.Kind.FOOD, "Northwind Ltd"),
    ):
        Expense.objects.create(
            owner=ana,
            description=what,
            category=category,
            actual=Decimal(amount),
            currency="EUR",
            date=today,
            is_work=bool(work_for),
            work_for=work_for,
            claim=Expense.Claim.REIMBURSABLE if work_for else "",
        )


def _pot(ana, bo, eli, today) -> None:
    pot = pots.create(ana, POT, "EUR")
    for friend in (bo, eli):
        group.accept(friend, group.invite_user(ana, pot, friend))
    members = {m.user.username: m for m in costs.people(pot)}
    everyone = {m.pk: None for m in members.values()}
    for payer, what, amount, currency, category in (
        ("test-ana", "Rent for the flat", "900.00", "EUR", "lodging"),
        ("test-bo", "Groceries", "86.40", "EUR", "food"),
        ("test-eli", "Dinner out", "120.00", "USD", "food"),
    ):
        costs.save_cost(
            members[payer].user,
            pot,
            {
                "description": what,
                "amount": amount,
                "currency": currency,
                "date": today,
                "category": category,
                "paid_by": members[payer].pk,
                "split": costs.Split.EQUAL,
                "parts": everyone,
            },
        )


def _trip(ana, bo, chidi, eli, places, today) -> None:
    trip = Trip.objects.create(owner=ana, title=TRIP)
    group.start(ana, trip, copy_stays=False)
    for friend in (bo, chidi):
        group.accept(friend, group.invite_user(ana, trip, friend))
    group.invite_user(ana, trip, eli)  # left waiting, to test answering one
    for position, (key, start, end) in enumerate((("lisbon", 10, 12), ("porto", 12, 16))):
        TripStop.objects.create(
            trip=trip,
            place=places[key],
            position=position,
            start_date=today + timedelta(days=start),
            end_date=today + timedelta(days=end),
            added_by=ana,
        )


# --- The one-time link ----------------------------------------------------------


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def link(by, username: str) -> str:
    """A link that signs whoever opens it into one test account: once, within
    a few minutes, and only while the switch is on."""
    _need(by)
    if not is_on():
        raise TestSetError("Test accounts are off. Turn them on in the back office first.")
    user = users().filter(username__iexact=str(username or "").strip().lstrip("@")).first()
    if user is None:
        # The same answer for a real account and for no account at all.
        raise TestSetError("No test account by that name. list_test_accounts has their names.")
    if not _safe(user):
        raise TestSetError("That account can't be signed into this way.")
    cutoff = timezone.now() - timedelta(minutes=MINUTES)
    TestSignIn.objects.filter(created__lt=cutoff).delete()
    if TestSignIn.objects.filter(used_at__isnull=True).count() >= OPEN_LINKS:
        raise TestSetError("Too many unused links. Wait a few minutes.")
    token = secrets.token_urlsafe(32)
    TestSignIn.objects.create(token_hash=_hash(token), user=user, made_by=by)
    log.info("test sign-in link made for user=%s by user=%s", user.pk, by.pk)
    return notify.site_url(reverse("travel:test_sign_in", args=[token]))


def _safe(user) -> bool:
    """May this account ever be opened by a link? Only a made-up one with no
    rights over the site. Checked when the link is made and again when used."""
    return bool(
        user.is_active and wall.is_test(user) and not user.is_staff and not user.is_superuser
    )


def redeem(token: str):
    """The account behind a link, marking the link used; None for anything
    else: switched off, unknown, used before, too old, or not a test account."""
    if not token or not is_on():
        return None
    cutoff = timezone.now() - timedelta(minutes=MINUTES)
    row = (
        TestSignIn.objects.filter(
            token_hash=_hash(token), used_at__isnull=True, created__gte=cutoff
        )
        .select_related("user__profile")
        .first()
    )
    if row is None or not _safe(row.user):
        return None
    # Used once, whoever else is asking at the same moment.
    if not TestSignIn.objects.filter(pk=row.pk, used_at__isnull=True).update(
        used_at=timezone.now()
    ):
        return None
    log.info("test sign-in link used for user=%s", row.user_id)
    return row.user

"""The wall between made-up test accounts and real people.

A test account (`Profile.is_test`) is a made-up person for trying the site
out. The two sides never meet: neither finds, follows, invites, sees, mails
or is counted with the other. Everything that lets one account reach another
asks here, so a new feature is covered by asking the same question.

Someone who isn't signed in counts as a real person.
"""

from contextlib import contextmanager
from contextvars import ContextVar

from django.contrib.auth import get_user_model, logout
from django.db import models
from django.db.models import Q
from django.shortcuts import redirect

# Test accounts get addresses here: a reserved name that can never receive mail.
TEST_DOMAIN = "test.invalid"


def is_test(user) -> bool:
    """True for a made-up account. A visitor, or no one, is a real person."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    profile = getattr(user, "profile", None)
    return bool(profile and profile.is_test)


def same_side(a, b) -> bool:
    """May these two accounts meet at all?"""
    return is_test(a) == is_test(b)


def side(user, field: str = "") -> Q:
    """A filter for accounts on `user`'s side. `field` is the path from the
    rows being filtered to their user ("owner", "follower"); empty for a
    queryset of users."""
    path = f"{field}__profile__is_test" if field else "profile__is_test"
    return Q(**{path: is_test(user)})


def real(field: str = "") -> Q:
    """A filter for real people only: for counts, reports and anything shared
    by everyone."""
    path = f"{field}__profile__is_test" if field else "profile__is_test"
    return ~Q(**{path: True})


def other_side_ids(user) -> set[int]:
    """Ids of every account `user` must never meet. For a real person this is
    the handful of test accounts; a test account gets every real one."""
    users = get_user_model().objects
    if is_test(user):
        return set(users.exclude(profile__is_test=True).values_list("pk", flat=True))
    return set(users.filter(profile__is_test=True).values_list("pk", flat=True))


def unreachable_ids(user) -> set[int]:
    """Everyone this account must not be shown or reach: whoever blocked them
    or they blocked, and everyone on the other side of the wall. The one list
    the community pages, meetups and tips leave people out by."""
    from .models_group import Block

    pairs = Block.objects.filter(Q(blocker=user) | Q(blocked=user)).values_list(
        "blocker_id", "blocked_id"
    )
    return ({x for pair in pairs for x in pair} | other_side_ids(user)) - {user.pk}


def test_address(email: str) -> bool:
    return str(email or "").strip().lower().endswith("@" + TEST_DOMAIN)


# --- While a made-up account acts --------------------------------------------

_acting: ContextVar[bool] = ContextVar("travel_test_account_acting", default=False)


def acting_as_test() -> bool:
    """Is the work now being done on behalf of a made-up account?"""
    return _acting.get()


@contextmanager
def acting(user):
    """Mark everything done inside as done for `user`. While it is a made-up
    account, no email leaves at all (see Mail), whoever it is addressed to."""
    token = _acting.set(is_test(user))
    try:
        yield
    finally:
        _acting.reset(token)


_quiet: ContextVar[bool] = ContextVar("travel_test_account_background", default=False)


def in_background() -> bool:
    """Is this a made-up account's work going on after its page was answered?"""
    return _quiet.get()


@contextmanager
def background(user):
    """For work that goes on in a thread of its own: a new thread starts
    without the marks of the request that started it, so it says again who it
    is for. For a made-up account no email and no push leaves from it."""
    token = _quiet.set(is_test(user))
    try:
        with acting(user):
            yield
    finally:
        _quiet.reset(token)


# --- What is written about places, for everyone ----------------------------------


class RealContent(models.Manager):
    """The usual manager of notes on places that everyone reads: leaves out
    what a made-up account had written. `all_rows` has both."""

    def get_queryset(self):
        return super().get_queryset().filter(for_test=False)


def content(model, user):
    """The rows of `model` (one with RealContent) this person may read: a
    made-up account also gets what its own side had written."""
    return model.all_rows.all() if is_test(user) else model.objects.all()


class Wall:
    """Middleware. Marks a made-up account's requests, keeps it out of the
    pages that change how an account signs in (it has no password and no real
    address, and must not get either), and never lets one with any rights over
    the site stay signed in."""

    CLOSED = ("/accounts/",)
    OPEN = ("/accounts/logout/",)

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if not is_test(user):
            return self.get_response(request)
        from . import testset

        if user.is_staff or user.is_superuser or not testset.is_on():
            # Never one with rights over the site; and switched off means out.
            logout(request)
            return redirect("/")
        path = request.path
        if path.startswith(self.CLOSED) and not path.startswith(self.OPEN):
            return redirect("/")
        with acting(user):
            return self.get_response(request)


class Mail:
    """An email backend in front of the real one. Mail to a made-up account's
    address is dropped, and so is all mail while a made-up account acts: a
    last line of defence, so nothing a test does can write to a real person."""

    def __init__(self, *args, **kwargs):
        from django.conf import settings
        from django.core.mail import get_connection

        self.inner = get_connection(settings.WALLED_EMAIL_BACKEND, *args, **kwargs)

    def open(self):
        return self.inner.open()

    def close(self):
        return self.inner.close()

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()

    def send_messages(self, messages):
        if acting_as_test():
            return 0
        keep = []
        for message in messages:
            for field in ("to", "cc", "bcc"):
                setattr(
                    message,
                    field,
                    [a for a in (getattr(message, field) or []) if not test_address(_bare(a))],
                )
            if message.to or message.cc or message.bcc:
                keep.append(message)
        return self.inner.send_messages(keep) if keep else 0


def _bare(address: str) -> str:
    """ "Ana <ana@test.invalid>" -> "ana@test.invalid"."""
    from email.utils import parseaddr

    return parseaddr(str(address))[1]


class Apart(Exception):
    """Something tried to join the two sides. A last line of defence: the
    code that asks should have refused politely before this."""

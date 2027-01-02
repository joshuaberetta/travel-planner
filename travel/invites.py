"""Invites: an emailed, single-use link that lets someone sign up while
sign-up is otherwise closed. When they join, the inviter's follow request is
waiting for them, as if they had already had an account."""

import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from . import contacts, limits, notify, wall
from .models import Follow, Invite

log = logging.getLogger(__name__)

SESSION_KEY = "travel_invite_id"


def hashed(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def invites_enabled() -> bool:
    return settings.SIGNUP_MODE == "invite"


def pending(qs=None):
    """Invites not yet used and not expired. One to somebody the owner has
    since set aside (travel.leads) waits until they are put back."""
    qs = Invite.objects.all() if qs is None else qs
    cutoff = timezone.now() - timedelta(days=settings.INVITE_DAYS)
    return qs.filter(
        accepted_at__isnull=True, created__gte=cutoff, subscriber__set_aside_at__isnull=True
    )


def create(inviter, email, contact=None) -> tuple[Invite | None, str | None]:
    """Make an invite and return it with its token, or (None, None) when
    invites are off, one is already pending for that address, or the
    inviter has too many open. With `contact` (one of the inviter's), the
    plans kept for them go to their new account (travel.contacts)."""
    if contact is not None and contact.owner_id != inviter.pk:
        return None, None
    email = email.strip().lower()
    if wall.is_test(inviter) or wall.test_address(email):
        return None, None  # made-up accounts never write to, or bring in, real people
    mine = pending(Invite.objects.filter(inviter=inviter, subscriber=None))
    if not invites_enabled() or mine.filter(email=email).exists():
        return None, None
    if mine.count() >= settings.INVITE_MAX_PENDING:
        return None, None
    if not limits.mail_allowed(inviter, email):
        return None, None
    token = secrets.token_urlsafe(24)
    invite = Invite.objects.create(
        inviter=inviter, email=email, token_hash=hashed(token), contact=contact
    )
    log.info(
        "invite created id=%s inviter=%s for_contact=%s", invite.pk, inviter.pk, contact is not None
    )
    return invite, token


def waiting_for(inviter, email) -> Invite | None:
    """The invite of theirs already waiting for this address."""
    mine = Invite.objects.filter(inviter=inviter, subscriber=None)
    return pending(mine.filter(email=email.strip().lower())).first()


def find(token: str) -> Invite | None:
    if not invites_enabled():
        return None
    return pending().filter(token_hash=hashed(token)).select_related("inviter").first()


def used(token: str) -> Invite | None:
    """The invite behind a link that has already made its account."""
    return Invite.objects.filter(token_hash=hashed(token), accepted_at__isnull=False).first()


def account_for(invite) -> bool:
    """Is there an account with the address the invite went to? Asked only for
    someone who holds the link, so it tells nobody else."""
    from allauth.account.utils import filter_users_by_email

    return bool(filter_users_by_email(invite.email, is_active=True))


def from_session(request) -> Invite | None:
    pk = request.session.get(SESSION_KEY)
    if not pk or not invites_enabled():
        return None
    return pending().filter(pk=pk).first()


def is_theirs(invite, user) -> bool:
    """The invitation went to an address of this account. The link can be
    opened by anyone it is passed to; only the person it was written for is
    tied to the inviter's record of them."""
    from allauth.account.models import EmailAddress

    sent_to = (invite.email or "").strip().lower()
    if not sent_to:
        return False
    return (user.email or "").strip().lower() == sent_to or (
        EmailAddress.objects.filter(user=user, email__iexact=sent_to).exists()
    )


def accept(invite: Invite, user, site=notify.Site) -> Follow | None:
    """Mark the invite used and put the inviter's follow request in place, by
    the same rules as any other (travel.following). The inviter hears that
    their invite was used when a request is now waiting."""
    from . import following  # here: asking by address makes invites

    invite.accepted_at = timezone.now()
    invite.accepted_by = user
    invite.save(update_fields=["accepted_at", "accepted_by"])
    if invite.subscriber_id:  # from the waiting list: nobody asked to follow them
        from . import leads

        log.info("waiting list invite used id=%s user=%s", invite.pk, user.pk)
        leads.made_account(invite.subscriber)
        return None
    if invite.inviter_id == user.pk or following.refused(invite.inviter, user):
        return None
    log.info("invite accepted id=%s user=%s", invite.pk, user.pk)
    contact = invite.contact
    if contact is not None and contact.owner_id == invite.inviter_id and is_theirs(invite, user):
        # The contact stays the inviter's private record; nothing on it is
        # shown or given to the new account unless the inviter chooses to.
        contacts.link(contact, user)
        log.info("contact linked invite=%s user=%s", invite.pk, user.pk)
    try:
        follow = following.ask_account(invite.inviter, user, site)
    except following.CantFollow:  # the inviter's plan has no room for one more
        return None
    if follow is not None:
        invite.asks.update(follow=follow)
        notify.invite_accepted(invite, user, site)
    return follow

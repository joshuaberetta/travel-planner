import logging

from allauth.account.signals import user_signed_up
from django.conf import settings
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.db import transaction
from django.db.models.signals import m2m_changed, post_delete, post_save
from django.dispatch import receiver

from . import invites, notify, overlaps
from .language import current
from .models import (
    PALETTE,
    Booking,
    BookingFile,
    ChatFile,
    EditedTogether,
    ExpenseReceipt,
    Follow,
    Person,
    Profile,
    Stay,
    Visibility,
)
from .models_claims import ClaimFile
from .models_costs import TripReceipt

log = logging.getLogger(__name__)


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_person_and_profile(sender, instance, created, **kwargs):
    """Every user gets a Profile and a Person (their row on map and timeline)."""
    if not created:
        return
    Profile.objects.get_or_create(user=instance)
    if not Person.objects.filter(user=instance).exists():
        colour = PALETTE[Person.objects.filter(user__isnull=False).count() % len(PALETTE)]
        name = instance.get_full_name() or instance.username
        Person.objects.create(user=instance, name=name, colour=colour)


@receiver(user_signed_up)
def keep_language(sender, request, user, **kwargs):
    """The language they signed up in is the one to write to them in."""
    if request is not None:
        user.profile.language = current()
        user.profile.save(update_fields=["language"])


@receiver(user_signed_up)
def note_campaign(sender, request, user, **kwargs):
    """The source named in the link they arrived by (travel.campaign)."""
    from . import campaign

    campaign.note(request, user)


@receiver(user_signed_up)
def note_what_brought_them(sender, request, user, **kwargs):
    """Which kind of link the signup came through, if any (travel.business)."""
    if request is None:
        return
    from . import bucket, follow_link, lists

    if invites.from_session(request) is not None:
        how = "invite"
    elif follow_link.from_session(request) is not None:
        how = "follow"
    elif bucket.from_session(request) is not None:
        how = "adventure"
    elif lists.from_session(request) is not None:
        how = "list"
    else:
        return
    user.profile.joined_via = how
    user.profile.save(update_fields=["joined_via"])


@receiver(user_signed_up)
def alert_new_account(sender, request, user, **kwargs):
    invite = invites.from_session(request) if request is not None else None
    how = f"invited by {invite.inviter.get_username()}" if invite else "without an invite"
    if invite and invite.subscriber_id:
        how = "invited from the waiting list"
    log.info("account created user=%s invited=%s", user.pk, invite is not None)
    notify.signup_alert(
        f"New account: {user.get_username()}",
        [f"{user.get_username()} ({user.email or 'no email'}) signed up, {how}."],
    )


@receiver(user_logged_in)
def log_login(sender, request, user, **kwargs):
    log.info("login user=%s", user.pk)


@receiver(user_login_failed)
def log_login_failed(sender, credentials, request=None, **kwargs):
    # Never the credentials: a mistyped password often is a real one.
    log.warning("login failed")


@receiver(user_signed_up)
def accept_invite(sender, request, user, **kwargs):
    """Signed up through an invite link: use it up and deliver the inviter's
    follow request."""
    invite = invites.from_session(request)
    if invite is None:
        return
    request.session.pop(invites.SESSION_KEY, None)
    invites.accept(invite, user, request)


def resync_for(person) -> None:
    """Refresh overlaps for a stay's owner and for everyone who follows them
    at Location level or above, once the change is committed. A contact (no
    account) only counts for the user who keeps them."""
    if not person.user_id:
        if person.owner_id:
            transaction.on_commit(lambda: overlaps.sync(person.owner))
        return
    owner = person.user

    def run():
        overlaps.sync(owner)
        # Every follower: a group level on a stay can raise a Busy follower
        # to Location.
        follows = Follow.objects.filter(
            followed=owner, status=Follow.Status.APPROVED
        ).select_related("follower")
        for f in follows:
            overlaps.sync(f.follower)

    transaction.on_commit(run)


@receiver(post_save, sender=Stay)
def stay_saved(sender, instance, raw=False, **kwargs):
    if not raw:
        resync_for(instance.person)


@receiver(post_save, sender=EditedTogether)
@receiver(post_delete, sender=EditedTogether)
def edited_together_changed(sender, instance, raw=False, **kwargs):
    """A partner who also follows the owner sees more of the stay, or less."""
    if raw or not instance.stay_id:
        return

    def run():
        stay = Stay.objects.filter(pk=instance.stay_id).select_related("person__user").first()
        if stay is not None:  # None when it was deleted, or the whole account
            resync_for(stay.person)

    transaction.on_commit(run)


@receiver(m2m_changed, sender=Stay.companions.through)
def stay_people_changed(sender, instance, action, reverse, **kwargs):
    """Who is on a stay can decide who sees it, and so who overlaps."""
    if action.startswith("post_") and not reverse and instance.visibility == Visibility.PEOPLE:
        resync_for(instance.person)


@receiver(post_delete, sender=Person)
def linked_contact_gone(sender, instance, **kwargs):
    """Stays shown to an account only through this contact are shown no more."""
    if instance.owner_id and instance.linked_user_id:
        keeper = Person.objects.filter(user_id=instance.owner_id).first()
        if keeper is not None:  # None when the whole account is going
            resync_for(keeper)


@receiver(post_delete, sender=TripReceipt)
def delete_receipt_file(sender, instance, **kwargs):
    """A receipt's picture goes with its row, however the row went (the cost,
    the trip or the account being deleted)."""
    if instance.image:
        instance.image.delete(save=False)


@receiver(post_delete, sender=ExpenseReceipt)
def delete_expense_receipt_file(sender, instance, **kwargs):
    """A receipt's file goes with its row, however the row went (the expense
    or the account being deleted)."""
    if instance.file:
        instance.file.delete(save=False)


@receiver(post_delete, sender=ClaimFile)
def delete_claim_file(sender, instance, **kwargs):
    """A claim document's stored copy goes with its row, at once, however the
    row went (the file, the claim or the account being deleted)."""
    if instance.blob:
        instance.blob.delete(save=False)


def _delete_file(file) -> None:
    """Once the delete is final: a preview deletes and rolls back."""
    if not file:
        return
    storage, name = file.storage, file.name

    def remove():
        try:
            storage.delete(name)
        except OSError:
            log.warning("could not delete a stored file")

    transaction.on_commit(remove)


@receiver(post_delete, sender=Booking)
def delete_ticket_file(sender, instance, **kwargs):
    """A deleted booking takes its ticket file with it."""
    _delete_file(instance.ticket)


@receiver(post_delete, sender=BookingFile)
@receiver(post_delete, sender=ChatFile)
def delete_own_file(sender, instance, **kwargs):
    """A document goes with its row, however the row went."""
    _delete_file(instance.file)

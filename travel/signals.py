from allauth.account.signals import user_signed_up
from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from . import invites, notify
from .models import PALETTE, Person, Profile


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
def accept_invite(sender, request, user, **kwargs):
    """Signed up through an invite link: use it up and deliver the inviter's
    follow request."""
    invite = invites.from_session(request)
    if invite is None:
        return
    request.session.pop(invites.SESSION_KEY, None)
    follow = invites.accept(invite, user)
    notify.invite_accepted(invite, user, request)
    if follow is not None:
        notify.follow_requested(follow, request)

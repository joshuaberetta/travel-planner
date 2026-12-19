from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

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

"""Weekly digest of new overlaps, for people who chose it. Run weekly from
cron, after check_overlaps."""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from travel import notifications, overlaps
from travel.models import Profile


class Command(BaseCommand):
    help = "Email the weekly overlap digest."

    def handle(self, *args, **opts):
        people = sent = 0
        users = get_user_model().objects.filter(is_active=True).select_related("profile")
        for user in users:
            if not notifications.wants(user, Profile.OverlapEmails.WEEKLY):
                continue
            overlaps.sync(user)
            count = notifications.send_pending(user, digest=True)
            if count:
                people += 1
                sent += count
        self.stdout.write(f"Digests: {people} sent, {sent} overlaps.")

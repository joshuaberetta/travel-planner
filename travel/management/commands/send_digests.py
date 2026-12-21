"""Weekly digests: new overlaps, for people who chose it, and the to-do
list's findings not yet emailed. Run weekly from cron, after check_overlaps."""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from travel import notifications, overlaps
from travel.models import Profile


class Command(BaseCommand):
    help = "Email the weekly overlap digest."

    def handle(self, *args, **opts):
        people = sent = todo = 0
        users = get_user_model().objects.filter(is_active=True).select_related("profile")
        for user in users:
            todo += notifications.send_findings(user, digest=True)
            if not notifications.wants(user, Profile.OverlapEmails.WEEKLY):
                continue
            overlaps.sync(user)
            count = notifications.send_pending(user, digest=True)
            if count:
                people += 1
                sent += count
        self.stdout.write(f"Digests: {people} sent, {sent} overlaps; {todo} to-do findings.")

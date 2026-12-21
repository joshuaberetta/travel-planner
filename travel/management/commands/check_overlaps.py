"""Refresh stored overlaps for every active user. Run from cron (see
README). Email notifications come in B7."""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from travel import overlaps


class Command(BaseCommand):
    help = "Find and store overlaps between users' stays and the people they follow."

    def handle(self, *args, **opts):
        total_new = total_changed = 0
        for user in get_user_model().objects.filter(is_active=True):
            new, changed = overlaps.sync(user)
            total_new += len(new)
            total_changed += len(changed)
        self.stdout.write(f"Overlaps: {total_new} new, {total_changed} changed.")

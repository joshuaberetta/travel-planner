"""Refresh stored overlaps for every active user, email people who asked to
hear about new overlaps straight away, and send reach-out reminders that are
due. Run hourly from cron."""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from travel import notifications, overlaps
from travel.models import Profile


class Command(BaseCommand):
    help = "Find and store overlaps, and send immediate overlap emails."

    def add_arguments(self, parser):
        parser.add_argument("--no-email", action="store_true", help="Only refresh, send nothing.")

    def handle(self, *args, no_email=False, **opts):
        total_new = total_changed = emailed = reminded = 0
        users = get_user_model().objects.filter(is_active=True).select_related("profile")
        for user in users:
            new, changed = overlaps.sync(user)
            total_new += len(new)
            total_changed += len(changed)
            if not no_email and notifications.wants(user, Profile.OverlapEmails.IMMEDIATE):
                emailed += notifications.send_pending(user, digest=False)
            if not no_email:
                reminded += notifications.send_reach_out_reminders(user)
        self.stdout.write(
            f"Overlaps: {total_new} new, {total_changed} changed; {emailed} emailed. "
            f"Reach-out reminders: {reminded}."
        )

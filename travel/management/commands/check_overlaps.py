"""Refresh stored overlaps for every active user, email people who asked to
hear about new overlaps straight away, and send reach-out reminders that are
due. Run hourly from cron."""

from django.contrib.auth import get_user_model

from travel import notifications, overlaps, wall
from travel.management.logged import LoggedCommand
from travel.models import Profile


class Command(LoggedCommand):
    help = "Find and store overlaps, and send immediate overlap emails."

    def add_arguments(self, parser):
        parser.add_argument("--no-email", action="store_true", help="Only refresh, send nothing.")

    def run(self, *args, no_email=False, **opts):
        total_new = total_changed = emailed = reminded = 0
        users = (
            get_user_model().objects.filter(wall.real(), is_active=True).select_related("profile")
        )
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

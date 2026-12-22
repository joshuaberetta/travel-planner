"""The newsletter: a few places at their best in the month ahead, from the
season bank, to everyone on the waiting list who confirmed their address.
Run weekly from cron; nobody gets it more often than every six days, and
each week's places differ from the last."""

from calendar import month_name
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from travel import notify, seasons
from travel.management.logged import LoggedCommand
from travel.models import NewsletterSubscriber

LEAD_DAYS = 45  # write about the month people can still plan for


class Command(LoggedCommand):
    help = "Send the weekly newsletter to confirmed waiting-list addresses."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Print it; send nothing")

    def run(self, *args, dry_run=False, **options):
        today = timezone.localdate()
        month = (today + timedelta(days=LEAD_DAYS)).month
        # Three of the best nine, turning over with the week of the year.
        pool = seasons.picks(month, count=9)
        if not pool:
            self.stdout.write("Nothing to write about: the season bank is empty.")
            return
        week = today.isocalendar().week
        places = [pool[(week * 3 + n) % len(pool)] for n in range(min(3, len(pool)))]
        if dry_run:
            for p in places:
                self.stdout.write(f"{p['name']}: {'; '.join(p['reasons'])}")
            return
        recent = timezone.now() - timedelta(days=6)
        to = NewsletterSubscriber.objects.filter(
            Q(last_sent_at__isnull=True) | Q(last_sent_at__lt=recent),
            confirmed_at__isnull=False,
            unsubscribed_at__isnull=True,
        )
        sent = 0
        for subscriber in to:
            if notify.newsletter_issue(subscriber, month_name[month], places):
                subscriber.last_sent_at = timezone.now()
                subscriber.save(update_fields=["last_sent_at"])
                sent += 1
        self.stdout.write(f"Sent {sent} of {to.count() + sent}.")

"""The newsletter: a few places at their best in the month ahead, from the
season bank, to everyone on the waiting list who confirmed their address.
Run weekly from cron; nobody gets it more often than every six days, and
each week's places differ from the last."""

from datetime import timedelta
from functools import cache

from django.db.models import Q
from django.utils import timezone, translation

from travel import notify, seasons
from travel.dates import month as month_name
from travel.language import ENGLISH, known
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
        week = today.isocalendar().week

        @cache
        def issue(language):
            """(month, places) in one language: three of the best nine, turning
            over with the week of the year."""
            with translation.override(language):
                pool = seasons.picks(month, count=9)
                chosen = [pool[(week * 3 + n) % len(pool)] for n in range(min(3, len(pool)))]
                return month_name(month), chosen

        places = issue(ENGLISH)[1]
        if not places:
            self.stdout.write("Nothing to write about: the season bank is empty.")
            return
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
            if notify.newsletter_issue(subscriber, *issue(known(subscriber.language) or ENGLISH)):
                subscriber.last_sent_at = timezone.now()
                subscriber.save(update_fields=["last_sent_at"])
                sent += 1
        self.stdout.write(f"Sent {sent} of {to.count() + sent}.")

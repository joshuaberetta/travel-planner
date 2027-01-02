"""Ask waiting-list entries that never got a confirmation email to confirm
(those who joined before the email existed). Each address is asked once."""

from travel.management.logged import LoggedCommand
from travel.models import NewsletterSubscriber
from travel.views_newsletter import send_confirmation


class Command(LoggedCommand):
    help = "Send the confirmation email to waiting-list entries never asked."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Only list them")

    def run(self, *args, dry_run=False, **options):
        waiting = list(
            NewsletterSubscriber.objects.filter(
                confirmed_at__isnull=True, confirmation_sent_at__isnull=True, typed_in=False
            )
        )
        sent = 0
        for subscriber in waiting:
            if dry_run:
                self.stdout.write(subscriber.email)
            elif send_confirmation(subscriber):
                sent += 1
        if not dry_run:
            self.stdout.write(f"Sent {sent} of {len(waiting)}.")

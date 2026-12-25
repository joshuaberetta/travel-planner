"""The made-up test accounts, from the server: `status`, or `remove` to
delete them all and switch them off. Turning them on is done in the back
office, by the person who runs the site."""

from django.core.management.base import BaseCommand

from travel import testset
from travel.models import TestSignIn, TestSwitch


class Command(BaseCommand):
    help = "Show the made-up test accounts, or remove them all and switch them off."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["status", "remove"])

    def handle(self, *args, action, **opts):
        if action == "remove":
            TestSwitch.objects.update_or_create(pk=1, defaults={"on": False})
            TestSignIn.objects.all().delete()
            self.stdout.write(f"Removed {testset.wipe()} test accounts. They are switched off.")
            return
        state = testset.state()
        self.stdout.write(f"Switched {'on' if state['on'] else 'off'}.")
        for row in state["people"]:
            self.stdout.write(f"  {row['username']}: {row['plan']}, {row['home_currency']}")

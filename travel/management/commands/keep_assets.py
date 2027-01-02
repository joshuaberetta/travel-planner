"""Leave this build's scripts and styles where the version before or after it can
send them (travel/assets.py). Run by deploy/entrypoint.sh on every start."""

from django.core.management.base import BaseCommand

from travel import assets


class Command(BaseCommand):
    help = "Keep this build's scripts and styles for the moment two versions answer."

    def handle(self, *args, **options):
        self.stdout.write("Kept this build's files." if assets.keep() else "Nothing new to keep.")

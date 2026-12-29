"""Print a key pair of your own for web push; keep the private one secret.
Not needed otherwise: travel/push.py makes one from the site's secret key."""

from cryptography.hazmat.primitives.asymmetric import ec
from django.core.management.base import BaseCommand

from travel.push import _pair


def make() -> tuple[str, str]:
    return _pair(ec.generate_private_key(ec.SECP256R1()))


class Command(BaseCommand):
    help = "Print a new VAPID key pair for web push, as lines for .env."

    def handle(self, *args, **options):
        public, private = make()
        self.stdout.write(f"VAPID_PUBLIC_KEY={public}")
        self.stdout.write(f"VAPID_PRIVATE_KEY={private}")
        self.stdout.write("# After a change, each device needs the app opened on it once.")

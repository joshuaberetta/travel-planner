"""Say whether the wallet keys on this server work, without showing them:

python manage.py wallet_check
"""

from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand

from travel import wallet


class Command(BaseCommand):
    help = "Check the Apple Wallet and Google Wallet keys."

    def handle(self, **options):
        for name, given, check in (
            ("Apple Wallet", settings.APPLE_WALLET_P12, self.apple),
            ("Google Wallet", settings.GOOGLE_WALLET_KEY, self.google),
        ):
            if not given:
                self.stdout.write(f"{name}: off, no key set.")
                continue
            try:
                self.stdout.write(f"{name}: {check()}")
            except wallet.WalletError as exc:
                reason = "a setting is missing" if str(exc) == "not set up" else exc
                self.stdout.write(self.style.ERROR(f"{name}: off. {reason}"))

    def apple(self) -> str:
        _key, certificate, _between = wallet.apple_keys()
        now = datetime.now(UTC)
        sample = {
            "id": "check",
            "title": "Check",
            "shape": "generic",
            "starts": now,
            "ends": now + timedelta(days=1),
            "link": settings.SITE_URL,
            "not_a": "Check",
            "lines": [],
        }
        wallet.apple_pass(sample)
        return f"ready. The certificate runs out on {certificate.not_valid_after_utc:%d %b %Y}."

    def google(self) -> str:
        wallet.google_keys()
        wallet.google_token()
        return "the key works. Try one card to see that the issuer account lets it in."

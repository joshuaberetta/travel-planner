import re
from io import StringIO

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings

from travel.models import NewsletterSubscriber
from travel.views_newsletter import HOURLY_LIMIT

HOME = "https://home.example"


@override_settings(HOME_URL=HOME)
class NewsletterTests(TestCase):
    def setUp(self):
        cache.clear()

    def post(self, email, **extra):
        return self.client.post("/newsletter/", {"email": email, **extra})

    def test_joins_once_with_the_same_answer(self):
        for email in ("Ana@Example.com", "ana@example.com"):
            r = self.post(email)
            self.assertRedirects(r, f"{HOME}/#joined", fetch_redirect_response=False)
        self.assertEqual(NewsletterSubscriber.objects.get().email, "ana@example.com")

    def test_bad_address_and_honeypot_store_nothing(self):
        r = self.post("nope")
        self.assertRedirects(r, f"{HOME}/#try-again", fetch_redirect_response=False)
        r = self.post("bot@example.com", website="x")
        self.assertRedirects(r, f"{HOME}/#joined", fetch_redirect_response=False)
        self.assertFalse(NewsletterSubscriber.objects.exists())

    def test_limited_per_address(self):
        for i in range(HOURLY_LIMIT + 2):
            self.post(f"p{i}@example.com")
        self.assertEqual(NewsletterSubscriber.objects.count(), HOURLY_LIMIT)

    def test_get_and_off(self):
        self.assertEqual(self.client.get("/newsletter/").status_code, 405)
        with override_settings(HOME_URL=""):
            self.assertEqual(self.post("a@example.com").status_code, 404)


@override_settings(
    HOME_URL=HOME, SIGNUP_ALERTS_TO=["owner@example.com"], SITE_URL="https://app.example"
)
class ConfirmAndAlertTests(TestCase):
    def setUp(self):
        cache.clear()

    def join(self, email="ana@example.com"):
        return self.client.post("/newsletter/", {"email": email})

    def link(self, to="ana@example.com"):
        msg = next(m for m in mail.outbox if m.to == [to])
        return re.search(r"https://app\.example(/newsletter/confirm/\S+/)", msg.body).group(1)

    def test_join_sends_confirmation_and_alert_once(self):
        self.join()
        subjects = {m.to[0]: m.subject for m in mail.outbox}
        self.assertIn("Confirm", subjects["ana@example.com"])
        self.assertIn("Waiting list: ana@example.com", subjects["owner@example.com"])
        mail.outbox.clear()
        self.join()  # again within a day: no second email of either kind
        self.assertEqual(mail.outbox, [])

    def test_confirm_link(self):
        self.join()
        r = self.client.get(self.link())
        self.assertRedirects(r, f"{HOME}/#confirmed", fetch_redirect_response=False)
        self.assertIsNotNone(NewsletterSubscriber.objects.get().confirmed_at)
        mail.outbox.clear()
        cache.clear()
        self.join()  # confirmed: never asked again
        self.assertEqual(mail.outbox, [])

    def test_bad_link(self):
        r = self.client.get("/newsletter/confirm/nonsense/")
        self.assertRedirects(r, f"{HOME}/#link-expired", fetch_redirect_response=False)

    def test_command_asks_earlier_entries_once(self):
        NewsletterSubscriber.objects.create(email="old@example.com")
        call_command("send_newsletter_confirmations", stdout=StringIO())
        self.assertEqual([m.to for m in mail.outbox], [["old@example.com"]])
        call_command("send_newsletter_confirmations", stdout=StringIO())
        self.assertEqual(len(mail.outbox), 1)

    def test_no_alert_without_an_address(self):
        with override_settings(SIGNUP_ALERTS_TO=[]):
            self.join()
        self.assertEqual([m.to for m in mail.outbox], [["ana@example.com"]])

    def test_without_an_address_the_superusers_hear(self):
        from django.contrib.auth import get_user_model

        get_user_model().objects.create_superuser("owner", "me@example.com", "pw")
        get_user_model().objects.create_user("guest", "guest@example.com", "pw")
        with override_settings(SIGNUP_ALERTS_TO=[]):
            self.join()
        self.assertEqual([m.to for m in mail.outbox], [["me@example.com"], ["ana@example.com"]])

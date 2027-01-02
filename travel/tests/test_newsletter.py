import re
from datetime import timedelta
from io import StringIO

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from travel.models import NewsletterSubscriber
from travel.views_newsletter import HOURLY_LIMIT

from . import pages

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
        self.join()  # again at once: no second email of either kind
        self.assertEqual(mail.outbox, [])

    def test_send_it_again_really_sends_three_times_a_day_at_most(self):
        def later(**ago):
            row = NewsletterSubscriber.objects.get()
            row.confirmation_sent_at -= timedelta(**ago)
            row.save()
            mail.outbox.clear()
            r = self.join()
            self.assertRedirects(r, f"{HOME}/#joined", fetch_redirect_response=False)
            return [m.to for m in mail.outbox]

        self.join()
        self.assertEqual(later(minutes=4), [])
        self.assertEqual(later(minutes=5), [["ana@example.com"]])
        self.assertEqual(later(minutes=5), [["ana@example.com"]])
        self.assertEqual(later(minutes=5), [])
        self.assertEqual(later(days=1), [["ana@example.com"]])

    def test_the_email_says_what_it_is_and_who_from(self):
        self.join()
        sent = next(m for m in mail.outbox if m.to == ["ana@example.com"])
        self.assertEqual(sent.subject, "Confirm your place on the waiting list")
        self.assertIn("\n— Travel\n", sent.body)
        self.assertNotIn("Vee", sent.body)

    def test_the_page_to_confirm_is_in_the_language_they_joined_in(self):
        self.client.post("/newsletter/", {"email": "ana@example.com", "language": "fr"})
        page = self.client.get(self.link())
        self.assertContains(page, '<html lang="fr"')
        self.assertEqual(pages.props(self.client, self.link())["home"], f"{HOME}/fr/")

    @override_settings(SIGNUP_MODE="invite")
    def test_sign_up_without_an_invitation_offers_the_waiting_list(self):
        self.assertContains(self.client.get(reverse("account_signup")), f"{HOME}/#join")
        with override_settings(HOME_URL=""):
            self.assertNotContains(self.client.get(reverse("account_signup")), "#join")

    def test_confirm_link(self):
        self.join()
        self.assertFalse(pages.props(self.client, self.link())["done"])
        self.assertIsNone(
            NewsletterSubscriber.objects.get().confirmed_at
        )  # opening isn't confirming
        self.assertTrue(self.client.post(self.link(), HTTP_X_PAGE="1").json()["props"]["done"])
        self.assertIsNotNone(NewsletterSubscriber.objects.get().confirmed_at)
        self.assertTrue(pages.props(self.client, self.link())["done"])  # opened again later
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

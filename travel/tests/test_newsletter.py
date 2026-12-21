from django.core.cache import cache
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

"""The legal pages: what the owner agreed to promise, word for word."""

import html
import re

from django.test import TestCase

EARLY = (
    "Early access: for now, everything in Vagemo is free, and we don't ask for a card. "
    "We'll email you at least 30 days before that changes. You pay only if you choose a "
    "paid plan yourself, and nothing you saved is deleted if you don't."
)


class TermsTests(TestCase):
    def page(self, language="en", url="/terms/"):
        reply = self.client.get(url, headers={"accept-language": language})
        self.assertEqual(reply.status_code, 200)
        text = html.unescape(re.sub(r"<[^>]+>", "", reply.content.decode()))
        return re.sub(r"\s+", " ", text)

    def test_early_access_is_free_and_word_for_word(self):
        with self.settings(SITE_NAME="Vagemo"):
            page = self.page()
        self.assertIn(EARLY, page)
        self.assertIn("Plus and Max are subscriptions, monthly or yearly", page)
        self.assertIn("your plan stays on until the end of the period you paid for", page)

    def test_no_legal_page_is_called_a_draft(self):
        for url in ("/terms/", "/privacy/", "/refunds/", "/contact/"):
            for language, draft in (
                ("en", "Draft"),
                ("fr", "Version provisoire"),
                ("es", "Borrador"),
                ("ar", "مسودة"),
            ):
                with self.subTest(url, language=language):
                    self.assertNotIn(draft, self.page(language, url))

    def test_in_every_language(self):
        for language, said in (
            ("fr", ("Accès anticipé", "Plus et Max sont des abonnements", "votre formule reste")),
            ("es", ("Acceso anticipado", "Plus y Max son suscripciones", "tu plan sigue activo")),
            ("ar", ("الوصول المبكر", "أما Plus وMax فاشتراكان", "وتبقى باقتك سارية")),
        ):
            page = self.page(language)
            for words in said:
                with self.subTest(language, words=words):
                    self.assertIn(words, page)

    def test_the_spanish_privacy_policy_suits_every_spanish_reader(self):
        """No "vosotros": it is said only in Spain."""
        page = self.page("es", "/privacy/")
        self.assertIn("qué tipo de equipo son y, si lo dices, qué usan hoy", page)
        self.assertNotRegex(page, r"(?i)\b(\w+[áé]is|sois|vosotr[oa]s|vuestr[oa]s?)\b")

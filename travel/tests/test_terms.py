"""The legal pages: what the owner agreed to promise, word for word."""

import html
import json
import re
from pathlib import Path

from django.conf import settings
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
        page = self.page("es", "/privacy/")
        self.assertIn("qué tipo de equipo son y, si lo dices, qué usan hoy", page)

    def test_no_spanish_text_speaks_only_to_spain(self):
        """No "vosotros", in the app, the emails or the landing site."""
        base = Path(settings.BASE_DIR)
        texts = [
            value
            for name in ("locales", "site")
            for entry in json.loads(
                (base / "frontend/src/i18n" / name / "es.json").read_text()
            ).values()
            for value in (entry.values() if isinstance(entry, dict) else [entry])
        ]
        catalogue = (base / "locale/es/LC_MESSAGES/django.po").read_text()
        texts += [line for line in catalogue.splitlines() if line.startswith(("msgstr", '"'))]
        self.assertGreater(len(texts), 4000)
        said = re.compile(r"(?i)\b(\w+[áé]is|sois|vosotr[oa]s|vuestr[oa]s?)\b")
        self.assertEqual([text for text in texts if said.search(text)], [])

    def test_refunds_are_the_same_for_both_paid_plans(self):
        for language, said in (
            ("en", ("If Plus or Max isn't for you, ask for a full refund", "Plus or Max stays on")),
            ("fr", ("Si Plus ou Max ne vous convient pas", "Plus ou Max reste actif")),
            ("es", ("Si Plus o Max no es para ti", "Plus o Max sigue activo")),
            ("ar", ("إذا لم تكن Plus أو Max مناسبة لك", "وتبقى Plus أو Max سارية")),
        ):
            page = self.page(language, "/refunds/")
            for words in said:
                with self.subTest(language, words=words):
                    self.assertIn(words, page)

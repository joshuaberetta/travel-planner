"""The address people can write to and who runs the site, on the contact and legal pages."""

import os
import subprocess
import sys

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings

ADDRESS = "hello@vagemo.com"


class DefaultTests(SimpleTestCase):
    def setting(self, name, **env):
        keep = {k: v for k, v in os.environ.items() if k not in ("SITE_URL", "HOME_URL")}
        code = f"from config.settings import base; print(base.{name})"
        # Set to empty rather than left out, so a .env on this machine can't fill it.
        empty = dict.fromkeys(("CONTACT_EMAIL", "LEGAL_OPERATOR", "SITE_URL", "HOME_URL"), "")
        env = {**keep, **empty, **env}
        done = subprocess.run(
            [sys.executable, "-c", code],
            cwd=settings.BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    def address(self, **env):
        return self.setting("CONTACT_EMAIL", **env)

    def test_who_runs_it_is_named_on_vagemo_alone_unless_set(self):
        live = {"SITE_URL": "https://app.vagemo.com"}
        self.assertTrue(self.setting("LEGAL_OPERATOR", **live))
        self.assertEqual(self.setting("LEGAL_OPERATOR", **live, LEGAL_OPERATOR="Acme"), "Acme")
        self.assertEqual(self.setting("LEGAL_OPERATOR", SITE_URL="https://travel.example.com"), "")

    def test_only_vagemo_itself_has_one_by_default(self):
        self.assertEqual(self.address(SITE_URL="https://app.vagemo.com/"), ADDRESS)
        self.assertEqual(self.address(HOME_URL="https://vagemo.com"), ADDRESS)
        self.assertEqual(self.address(SITE_URL="https://travel.example.com"), "")

    def test_the_servers_own_setting_wins(self):
        given = self.address(SITE_URL="https://app.vagemo.com", CONTACT_EMAIL="a@example.com")
        self.assertEqual(given, "a@example.com")

    def test_mail_comes_from_notifications_and_replies_reach_people(self):
        live = {
            "SITE_URL": "https://app.vagemo.com",
            "DEFAULT_FROM_EMAIL": "",
            "EMAIL_REPLY_TO": "",
        }
        sender = "Vagemo <notifications@vagemo.com>"
        self.assertEqual(self.setting("DEFAULT_FROM_EMAIL", **live), sender)
        self.assertEqual(self.setting("EMAIL_REPLY_TO", **live), ADDRESS)
        given = live | {
            "DEFAULT_FROM_EMAIL": "A <a@example.com>",
            "EMAIL_REPLY_TO": "b@example.com",
        }
        self.assertEqual(self.setting("DEFAULT_FROM_EMAIL", **given), "A <a@example.com>")
        self.assertEqual(self.setting("EMAIL_REPLY_TO", **given), "b@example.com")
        other = live | {"SITE_URL": "https://travel.example.com"}
        self.assertNotIn("vagemo", self.setting("DEFAULT_FROM_EMAIL", **other))


@override_settings(CONTACT_EMAIL=ADDRESS)
class PageTests(TestCase):
    def test_it_shows_on_every_page_in_every_language(self):
        for page in ("contact", "privacy", "terms", "refunds"):
            for language in ("en", "fr", "es", "ar"):
                with self.subTest(page=page, language=language):
                    shown = self.client.get(f"/{page}/", headers={"accept-language": language})
                    self.assertContains(shown, f'<a href="mailto:{ADDRESS}">{ADDRESS}</a>')
                    self.assertContains(shown, f'lang="{language}')

    @override_settings(LEGAL_OPERATOR="Sam Example")
    def test_the_name_shows_in_every_language(self):
        for page in ("contact", "privacy", "terms"):
            for language in ("en", "fr", "es", "ar"):
                with self.subTest(page=page, language=language):
                    shown = self.client.get(f"/{page}/", headers={"accept-language": language})
                    self.assertContains(shown, "Sam Example")

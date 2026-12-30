"""The address people can write to, on the contact and legal pages."""

import os
import subprocess
import sys

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings

ADDRESS = "hello@vagemo.com"


class DefaultTests(SimpleTestCase):
    def address(self, **env):
        keep = {k: v for k, v in os.environ.items() if k not in ("SITE_URL", "HOME_URL")}
        code = "from config.settings import base; print(base.CONTACT_EMAIL)"
        # Set to empty rather than left out, so a .env on this machine can't fill it.
        env = {**keep, "CONTACT_EMAIL": "", "SITE_URL": "", "HOME_URL": "", **env}
        done = subprocess.run(
            [sys.executable, "-c", code],
            cwd=settings.BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    def test_only_vagemo_itself_has_one_by_default(self):
        self.assertEqual(self.address(SITE_URL="https://app.vagemo.com/"), ADDRESS)
        self.assertEqual(self.address(HOME_URL="https://vagemo.com"), ADDRESS)
        self.assertEqual(self.address(SITE_URL="https://travel.example.com"), "")

    def test_the_servers_own_setting_wins(self):
        given = self.address(SITE_URL="https://app.vagemo.com", CONTACT_EMAIL="a@example.com")
        self.assertEqual(given, "a@example.com")


@override_settings(CONTACT_EMAIL=ADDRESS)
class PageTests(TestCase):
    def test_it_shows_on_every_page_in_every_language(self):
        for page in ("contact", "privacy", "terms", "refunds"):
            for language in ("en", "fr", "es", "ar"):
                with self.subTest(page=page, language=language):
                    shown = self.client.get(f"/{page}/", headers={"accept-language": language})
                    self.assertContains(shown, f'<a href="mailto:{ADDRESS}">{ADDRESS}</a>')
                    self.assertContains(shown, f'lang="{language}')

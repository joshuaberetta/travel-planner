"""Sign-in page, map page and the default colours for people."""

from importlib import import_module

from django.apps import apps
from django.conf import settings
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from travel.models import PALETTE

from .factories import make_user

softer = import_module("travel.migrations.0027_pastel_colours")
inks = import_module("travel.migrations.0039_ink_colours")


class LookTests(TestCase):
    def test_sign_in_page(self):
        resp = self.client.get(reverse("account_login"))
        self.assertContains(resp, "Welcome back")
        self.assertContains(resp, reverse("account_reset_password"))
        resp = self.client.post(reverse("account_login"), {"login": "x", "password": "wrong-one"})
        self.assertContains(resp, "errorlist")

    def test_map_needs_nothing_from_elsewhere(self):
        self.client.force_login(make_user("josh"))
        resp = self.client.get(reverse("travel:map"))
        self.assertNotContains(resp, 'src="http')
        self.assertNotContains(resp, 'href="http')
        # The world's outlines ship with the app; no map tiles from anywhere.
        self.assertTrue((settings.BASE_DIR / "frontend/src/assets/world-50m.json").is_file())
        self.assertIsNotNone(finders.find("js/theme.js"))

    def test_only_old_default_colours_change(self):
        josh, eve = make_user("josh").person, make_user("eve").person
        josh.colour, eve.colour = "#EA580C", "#123456"
        josh.save()
        eve.save()
        softer.soften(apps, None)
        josh.refresh_from_db()
        eve.refresh_from_db()
        self.assertEqual((josh.colour, eve.colour), ("#f2a0a0", "#123456"))
        # Then the map inks of the paper look, again only for the defaults.
        inks.ink(apps, None)
        josh.refresh_from_db()
        eve.refresh_from_db()
        self.assertEqual((josh.colour, eve.colour), ("#cf7a4d", "#123456"))
        self.assertEqual(list(softer.SOFTER.values()), list(inks.INKS))
        self.assertEqual(list(inks.INKS.values()), PALETTE)

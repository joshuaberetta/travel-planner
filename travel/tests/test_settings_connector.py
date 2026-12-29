"""Settings through the connector. Everyone here is made up."""

import json

from django.test import TestCase

from travel import mcp, mcp_settings
from travel.forms import ProfileForm
from travel.models import Profile

from .factories import invite_to, make_user


class SettingsConnectorTests(TestCase):
    def setUp(self):
        self.kit = make_user("kit")
        self.sam = make_user("sam")

    def call(self, user, tool, scopes=("read", "write"), **arguments):
        self.out = mcp._tools_call(user, set(scopes), {"name": tool, "arguments": arguments}, "mcp")
        text = self.out["content"][0]["text"]
        return text if self.out.get("isError") else json.loads(text)

    def refused(self, user, **settings):
        """Refused, one way or the other; `self.why` says how it was put."""
        try:
            self.call(user, "update_settings", settings=settings)
        except mcp.RpcError as exc:
            self.why = str(exc)
            return True
        self.why = self.out["content"][0]["text"]
        return bool(self.out.get("isError"))

    def test_every_website_setting_is_in_the_connector_or_said_not_to_be(self):
        """Add a setting to the website and this fails until it is given a
        place: in SETTINGS, with a tool of its own, website only, or no setting."""
        covered = {s.attr for s in mcp_settings.SETTINGS}
        placed = (
            covered
            | set(mcp_settings.ELSEWHERE)
            | set(mcp_settings.WEBSITE_ONLY)
            | mcp_settings.NOT_SETTINGS
            | set(mcp_settings.AS_SEVERAL)
        )
        fields = {f.name for f in Profile._meta.get_fields() if f.concrete}
        self.assertEqual(fields - placed, set())
        self.assertEqual(
            set(ProfileForm.base_fields) - {s.key for s in mcp_settings.SETTINGS}, set()
        )

    def test_reading_gives_each_setting_and_what_stays_on_the_website(self):
        got = self.call(self.kit, "get_settings")
        by = {s["setting"]: s for s in got["settings"]}
        self.assertEqual(by["home_currency"]["value"], self.kit.profile.home_currency)
        self.assertIn("other_people_see", by["share_email"])
        self.assertIn("password", got["on_the_website_only"])
        self.assertNotIn("calendar_key", json.dumps(got))

    def test_changing_says_what_it_was_and_goes_through_the_forms_checks(self):
        was = self.kit.profile.home_currency
        new = "USD" if was != "USD" else "EUR"
        dry = self.call(
            self.kit, "update_settings", settings={"home_currency": new.lower()}, dry_run=True
        )
        self.assertEqual(dry["changed"]["home_currency"], {"was": was, "now": new})
        self.kit.profile.refresh_from_db()
        self.assertEqual(self.kit.profile.home_currency, was)
        done = self.call(
            self.kit,
            "update_settings",
            settings={
                "home_currency": new,
                "overlap_radius_km": 80,
                "share_email": True,
                "language": "fr",
                "history_sharing": "followers",
                "notifications_off": ["trips"],
                "email_day_before": False,
            },
        )
        self.assertEqual(set(done["changed"]), {
            "home_currency", "overlap_radius_km", "share_email", "language", "history_sharing",
            "notifications_off", "email_day_before",
        })  # fmt: skip
        self.assertEqual(len(done["other_people_see"]), 2)
        profile = Profile.objects.get(user=self.kit)
        self.assertEqual(
            (profile.home_currency, profile.overlap_radius_km, profile.language, profile.push_off),
            (new, 80, "fr", ["trips"]),
        )
        # Someone else's settings are untouched.
        self.assertEqual(Profile.objects.get(user=self.sam).overlap_radius_km, 50)

    def test_what_the_form_refuses_is_refused_and_nothing_is_saved(self):
        for bad in (
            {"home_currency": "ZZZ"},
            {"colour": "red"},
            {"overlap_emails": "hourly"},
            {"share_email": "yes"},
            {"notifications_off": ["everything"]},
            {"password": "made-up"},
            {"nationalities": ["XX"]},
            {"calendar_key": "made-up"},
        ):
            self.assertTrue(self.refused(self.kit, **bad, overlap_radius_km=99), bad)
        self.assertEqual(Profile.objects.get(user=self.kit).overlap_radius_km, 50)

    def test_the_calendar_feed_goes_on_and_off_and_its_link_is_never_given(self):
        on = self.call(self.kit, "update_settings", settings={"calendar_feed": True})
        key = Profile.objects.get(user=self.kit).calendar_key
        self.assertTrue(key)
        self.assertNotIn(key, json.dumps(on))
        self.assertNotIn(key, json.dumps(self.call(self.kit, "get_settings")))
        again = self.call(self.kit, "update_settings", settings={"calendar_feed": True})
        self.assertEqual(again["changed"], {})
        self.assertEqual(Profile.objects.get(user=self.kit).calendar_key, key)
        self.call(self.kit, "update_settings", settings={"calendar_feed": False})
        self.assertEqual(Profile.objects.get(user=self.kit).calendar_key, "")

    def test_an_assistant_cannot_let_itself_into_insurance_claims(self):
        self.assertNotIn("claim", json.dumps(self.call(self.kit, "get_settings")))
        invite_to(self.kit, "claims")
        self.assertTrue(self.refused(self.kit, claims_connector=True))
        self.assertIn("claims_connector", self.why)
        self.assertIn(
            "give itself",
            self.call(self.kit, "get_settings")["on_the_website_only"]["claims_connector"],
        )
        self.assertFalse(Profile.objects.get(user=self.kit).claims_connector)

    def test_reading_only_cannot_change(self):
        try:
            self.call(self.kit, "update_settings", scopes=("read",), settings={"language": "es"})
            refused = bool(self.out.get("isError"))
        except mcp.RpcError:
            refused = True
        self.assertTrue(refused)
        self.assertNotEqual(Profile.objects.get(user=self.kit).language, "es")

"""The sidebar, its tabs, and the top of the dashboard."""

from datetime import timedelta
from unittest import mock

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from travel import money, nav

from .factories import make_place, make_stay, make_user


class NavTests(SimpleTestCase):
    def active(self, current):
        return [i["key"] for i in nav.build(current, True, {})["items"] if i["active"]]

    def test_pages_belong_to_one_section(self):
        pages = {
            "map": "plans",
            "stay_edit": "plans",
            "event_create": "plans",
            "bookings": "trips",
            "trip_detail": "trips",
            "expense_edit": "money",
            "sharing": "people",
            "contact_edit": "people",
            "drafts": "drafts",
        }
        for page, section in pages.items():
            self.assertEqual(self.active(page), [section], page)
        self.assertEqual(self.active("profile"), [])
        self.assertEqual(self.active(""), [])

    def test_tabs_only_on_the_views_themselves(self):
        tabs = nav.build("map", True, {})["tabs"]
        self.assertEqual([t["label"] for t in tabs if t["current"]], ["Map"])
        self.assertEqual(nav.build("stay_detail", True, {})["tabs"], [])

    def test_without_money(self):
        built = nav.build("trips", False, {})
        self.assertNotIn("money", built["by_key"])
        self.assertEqual(built["tabs"], [])

    def test_drafts_show_only_when_waiting(self):
        self.assertNotIn("drafts", nav.build("map", True, {})["by_key"])
        self.assertIn("drafts", nav.build("map", True, {"drafts": (2, "x")})["by_key"])


class DashboardTopTests(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.client.force_login(self.josh)
        self.today = timezone.localdate()
        self.place = make_place("London", 51.5, -0.12, "GB")
        patcher = mock.patch.object(money, "_fetch", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def stay(self, days, **kw):
        start = self.today + timedelta(days=days)
        return make_stay(self.josh.person, self.place, start, start + timedelta(days=3), **kw)

    def page(self):
        return self.client.get(reverse("travel:dashboard"))

    def test_next_stay_skips_ideas_and_past(self):
        self.stay(-10, title="Past")
        self.stay(5, title="Idea", status="idea")
        self.stay(9, title="Forum")
        resp = self.page()
        self.assertEqual((resp.context["next_stay"].title, resp.context["next_in"]), ("Forum", 9))
        self.assertContains(resp, "days to go")

    def test_there_now(self):
        self.stay(-1, title="Forum")
        self.assertContains(self.page(), "You're here now")

    def test_no_plans(self):
        resp = self.page()
        self.assertNotIn("next_stay", resp.context)
        self.assertEqual(resp.status_code, 200)

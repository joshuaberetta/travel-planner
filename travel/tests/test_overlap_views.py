from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import overlaps
from travel.models import Overlap, Visibility

from .factories import follow, make_place, make_stay, make_user
from .pages import page, props

F = Visibility.FRIENDS


class OverlapPageTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.anna = make_user("anna")
        self.anna.email = "anna@example.com"
        self.anna.save()
        self.bxl = make_place("Brussels", 50.85, 4.35, "BE")
        soon = timezone.localdate() + timedelta(days=30)
        self.soon = soon
        self.mine = make_stay(
            self.jody.person, self.bxl, start=soon, end=soon + timedelta(days=5), title="Work trip"
        )
        self.theirs = make_stay(
            self.anna.person,
            self.bxl,
            start=soon + timedelta(days=3),
            end=soon + timedelta(days=10),
            title="Anna secret title",
            notes="anna notes",
            visibility=F,
        )
        self.follow = follow(self.jody, self.anna, "location")
        self.client.force_login(self.jody)

    def page(self):
        return self.client.get(reverse("travel:overlaps"))

    def rows(self):
        return props(self.client, reverse("travel:overlaps"))["friends"][0]["overlaps"]

    def badge(self):
        items = page(self.client, reverse("travel:timeline"))["shared"]["nav"]["items"]
        return next(i["count"] for i in items if i["key"] == "overlaps")

    def test_lists_overlap_at_location_level(self):
        resp = self.page()
        self.assertContains(resp, "Same place, same time")
        self.assertContains(resp, "Brussels, BE")
        self.assertContains(resp, "anna")
        self.assertNotContains(resp, "Anna secret title")
        self.assertNotContains(resp, "anna notes")
        self.assertNotContains(resp, "anna@example.com")
        [friend] = props(self.client, reverse("travel:overlaps"))["friends"]
        self.assertEqual((friend["reach_out"], friend["mailto"]), ("", ""))
        self.assertEqual(friend["overlaps"][0]["theirs"]["label"], "Brussels, BE")
        # When it starts, so the page can put everyone's in one order.
        self.assertRegex(friend["overlaps"][0]["start"], r"^\d{4}-\d\d-\d\d$")

    def test_details_level_shows_title(self):
        self.follow.level = "details"
        self.follow.save()
        self.assertContains(self.page(), "Anna secret title")

    def test_busy_level_shows_nothing(self):
        self.follow.level = "busy"
        self.follow.save()
        resp = self.page()
        self.assertNotContains(resp, "Brussels")
        self.assertEqual(props(self.client, reverse("travel:overlaps"))["friends"], [])

    def test_reach_out_and_email_when_shared(self):
        prof = self.anna.profile
        prof.reach_out = "Signal: https://signal.me/#p/+27000"
        prof.share_email = True
        prof.save()
        [friend] = props(self.client, reverse("travel:overlaps"))["friends"]
        self.assertTrue(friend["mailto"].startswith("mailto:anna@example.com?subject="))
        self.assertEqual(friend["reach_out"], "Signal: https://signal.me/#p/+27000")

    def test_badge_counts_new_until_seen(self):
        overlaps.sync(self.jody)
        self.assertEqual(self.badge(), 1)
        self.assertTrue(self.rows()[0]["new"])
        self.assertEqual(self.badge(), 0)
        self.assertFalse(self.rows()[0]["new"])

    def test_together_trips_tucked_away(self):
        self.mine.companions.add(self.anna.person)
        data = props(self.client, reverse("travel:overlaps"))
        self.assertEqual([t["person"]["name"] for t in data["together"]], ["anna"])
        self.assertEqual(data["friends"], [])
        overlaps.sync(self.jody)
        self.assertEqual(overlaps.new_count(self.jody), 0)

    def test_feed_marks_overlapping_stays(self):
        overlaps.sync(self.jody)
        data = self.client.get(reverse("travel:data_json")).json()
        flags = {s["id"]: s["overlap"] for s in data["stays"]}
        self.assertEqual(flags, {self.mine.pk: True, self.theirs.pk: True})

    def test_filter_only_overlaps(self):
        other = make_stay(self.jody.person, self.bxl, start=date(2030, 1, 1), end=date(2030, 1, 2))
        overlaps.sync(self.jody)
        data = self.client.get(reverse("travel:data_json"), {"overlapping": "on"}).json()
        ids = {s["id"] for s in data["stays"]}
        self.assertEqual(ids, {self.mine.pk, self.theirs.pk})
        self.assertNotIn(other.pk, ids)

    def test_overlaps_in_nav(self):
        items = page(self.client, reverse("travel:timeline"))["shared"]["nav"]["items"]
        self.assertIn("/overlaps/", [i["url"] for i in items])

    def test_profile_saves_reach_out(self):
        self.client.post(
            reverse("travel:profile"),
            {
                "name": "Jody",
                "colour": "#2563eb",
                "overlap_radius_km": 50,
                "overlap_emails": "immediate",
                "reach_out_weeks": 3,
                "home_currency": "EUR",
                "reach_out": "WhatsApp +41",
                "share_email": "on",
            },
        )
        self.jody.profile.refresh_from_db()
        self.assertEqual(self.jody.profile.reach_out, "WhatsApp +41")
        self.assertTrue(self.jody.profile.share_email)
        self.assertEqual(self.jody.profile.overlap_emails, "immediate")


class ResyncOnSaveTests(TestCase):
    def test_saving_a_stay_refreshes_owner_and_followers(self):
        jody, anna = make_user("jody"), make_user("anna")
        follow(jody, anna, "location")
        bxl = make_place()
        start = timezone.localdate() + timedelta(days=10)
        make_stay(jody.person, bxl, start=start, end=start + timedelta(days=2))
        with self.captureOnCommitCallbacks(execute=True):
            make_stay(anna.person, bxl, start=start, end=start + timedelta(days=2), visibility=F)
        self.assertTrue(Overlap.objects.filter(viewer=jody).exists())

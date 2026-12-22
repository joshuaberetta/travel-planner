"""What a follower sees at each level, through every channel."""

from datetime import date

from django.test import TestCase
from django.urls import reverse

from travel import access
from travel.models import Event, Visibility

from .factories import follow, make_place, make_stay, make_user
from .pages import props


class LevelTests(TestCase):
    def setUp(self):
        self.shan = make_user("shantara")
        self.josh = make_user("josh")
        self.venue = make_place("Hotel Secret", 41.70123, 44.80456, "GE")
        self.venue.city = "Tbilisi"
        self.venue.save()
        self.stay = make_stay(
            self.shan.person,
            self.venue,
            title="Secret retreat",
            category="work",
            status="tentative",
            notes="door code 1234",
            visibility=Visibility.FRIENDS,
        )
        self.stay.companions.add(make_user("anna").person)
        Event.objects.create(
            person=self.shan.person,
            stay=self.stay,
            title="Hidden dinner",
            start_date=self.stay.start_date,
            end_date=self.stay.start_date,
            notes="ev notes",
        )
        self.private = make_stay(self.shan.person, self.venue, title="Private trip")
        self.client.force_login(self.josh)

    def feed(self):
        return self.client.get(reverse("travel:data_json")).json()

    def page(self, name, *args):
        return self.client.get(reverse(name, args=args))

    def assert_never_leaks(self):
        for resp in [
            self.page("travel:stay_list"),
            self.client.get(reverse("travel:data_json")),
            self.client.get(reverse("travel:stay_detail", args=[self.stay.code])),
        ]:
            body = resp.content.decode()
            self.assertNotIn("door code", body)
            self.assertNotIn("ev notes", body)
            self.assertNotIn("Private trip", body)

    def test_no_follow_sees_nothing(self):
        self.assertEqual(self.feed()["stays"], [])
        self.assertEqual(self.page("travel:stay_detail", self.stay.code).status_code, 404)

    def test_busy(self):
        follow(self.josh, self.shan, "busy")
        [row] = self.feed()["stays"]
        self.assertEqual(row["title"], "Away")
        self.assertIsNone(row["place"])
        self.assertEqual(row["category"], "hidden")
        self.assertIsNone(row["status"])
        self.assertIsNone(row["url"])
        self.assertEqual(self.feed()["events"], [])
        resp = self.page("travel:stay_list")
        (row,) = props(self.client, reverse("travel:stay_list"))["stays"]
        # The list shows such a row as "Away": nothing else is sent.
        self.assertEqual(
            (row["level"], row["where"], row["title"], row["category"], row["status"], row["url"]),
            ("busy", None, "", "hidden", None, None),
        )
        self.assertEqual((row["companions"], row["events"]), ([], []))
        for secret in ["Secret retreat", "Tbilisi", "Hotel Secret", "anna", "work"]:
            self.assertNotContains(resp, secret)
        self.assertEqual(self.page("travel:stay_detail", self.stay.code).status_code, 404)
        self.assert_never_leaks()

    def test_location(self):
        follow(self.josh, self.shan, "location")
        [row] = self.feed()["stays"]
        self.assertEqual(row["title"], "Tbilisi, GE")
        self.assertEqual(row["place"]["name"], "Tbilisi")
        self.assertEqual((row["place"]["lat"], row["place"]["lng"]), (41.7, 44.8))
        self.assertEqual(row["category"], "hidden")
        self.assertEqual(row["status"], "tentative")
        self.assertEqual(self.feed()["events"], [])
        resp = self.page("travel:stay_detail", self.stay.code)
        self.assertContains(resp, "shantara in Tbilisi, GE")
        for secret in ["Secret retreat", "Hotel Secret", "anna", "Hidden dinner", "41.70123"]:
            self.assertNotContains(resp, secret)
        self.assertNotContains(self.page("travel:stay_list"), "Secret retreat")
        self.assert_never_leaks()

    def test_details(self):
        follow(self.josh, self.shan, "details")
        [row] = self.feed()["stays"]
        self.assertEqual(row["title"], "Secret retreat")
        self.assertEqual(row["category"], "work")
        self.assertFalse(row["editable"])
        [event] = self.feed()["events"]
        self.assertEqual(event["title"], "Hidden dinner")
        resp = self.page("travel:stay_detail", self.stay.code)
        self.assertContains(resp, "Hotel Secret")
        self.assertContains(resp, "anna")
        self.assertContains(resp, "Hidden dinner")
        self.assertNotContains(resp, "Visible to")
        self.assertEqual(self.page("travel:stay_edit", self.stay.code).status_code, 404)
        self.assert_never_leaks()

    def test_filters_do_not_reveal_hidden_fields(self):
        follow(self.josh, self.shan, "location")
        url = reverse("travel:data_json")
        # Category is hidden at Location level, so a category filter must not
        # match (which would reveal it).
        self.assertEqual(self.client.get(url, {"category": "work"}).json()["stays"], [])
        self.assertEqual(len(self.client.get(url, {"status": "tentative"}).json()["stays"]), 1)
        follow_obj = self.josh.following.get()
        follow_obj.level = "busy"
        follow_obj.save()
        self.assertEqual(self.client.get(url, {"status": "tentative"}).json()["stays"], [])
        follow_obj.level = "details"
        follow_obj.save()
        self.assertEqual(len(self.client.get(url, {"category": "work"}).json()["stays"]), 1)

    def test_owner_sees_everything(self):
        self.client.force_login(self.shan)
        rows = self.feed()["stays"]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["editable"] for r in rows))
        self.assertContains(self.page("travel:stay_detail", self.stay.code), "door code")

    def test_level_for(self):
        follow(self.josh, self.shan, "location")
        self.assertEqual(access.level_for(self.josh, self.stay), access.Level.LOCATION)
        self.assertEqual(access.level_for(self.josh, self.private), access.Level.NONE)
        self.assertEqual(access.level_for(self.shan, self.stay), access.Level.OWNER)
        event = self.stay.events.get()
        self.assertEqual(access.level_for(self.josh, event), access.Level.NONE)

    def test_one_way(self):
        follow(self.josh, self.shan, "details")
        mine = make_stay(
            self.josh.person,
            self.venue,
            title="Josh trip",
            start=date(2027, 3, 1),
            end=date(2027, 3, 5),
            visibility=Visibility.FRIENDS,
        )
        self.assertNotIn(mine, access.visible_stays(self.shan))


class OwnListTests(TestCase):
    def test_owner_rows_show_everything(self):
        # Regression: the Level enum passed to templates must not be called.
        user = make_user("josh")
        make_stay(user.person, make_place(), title="My trip", category="work")
        self.client.force_login(user)
        resp = self.client.get(reverse("travel:stay_list"))
        self.assertContains(resp, "My trip")
        (row,) = props(self.client, reverse("travel:stay_list"))["stays"]
        self.assertEqual(
            (row["level"], row["category"], row["title"]), ("owner", "work", "My trip")
        )
        self.assertTrue(row["edit_url"])

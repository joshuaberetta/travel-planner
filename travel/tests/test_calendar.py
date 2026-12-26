"""The private iCal feed (C6)."""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from travel.models import Event, Visibility

from .factories import make_place, make_stay, make_user, share
from .pages import props

F = Visibility.FRIENDS


class CalendarFeedTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.eve, self.bob = make_user("eve"), make_user("bob")
        d = timezone.localdate() + timedelta(days=10)
        self.d = d
        lisbon = make_place("Lisbon", 38.72, -9.14, "PT")
        self.mine = make_stay(
            self.jody.person,
            lisbon,
            start=d,
            end=d + timedelta(days=2),
            title="Web Summit; day 1, 2",
            notes="door code 4321",
            status="tentative",
        )
        Event.objects.create(
            person=self.jody.person,
            stay=self.mine,
            title="Keynote",
            start_date=d,
            end_date=d,
            notes="secret",
        )
        make_stay(
            self.eve.person, lisbon, start=d, end=d + timedelta(days=1), title="Surf", visibility=F
        )
        make_stay(
            self.bob.person,
            lisbon,
            start=d,
            end=d + timedelta(days=1),
            title="Wedding",
            visibility=F,
        )
        make_stay(
            self.jody.person,
            lisbon,
            start=d - timedelta(days=800),
            end=d - timedelta(days=799),
            title="Old",
        )
        share(self.eve, self.jody, "location")
        share(self.bob, self.jody, "busy")
        self.client.force_login(self.jody)

    def turn_on(self):
        self.client.post("/profile/calendar/", {"action": "on"})
        url = props(self.client, "/profile/")["calendar"]["url"]
        self.assertTrue(url.startswith("http://testserver/calendar/"))
        return url.removeprefix("http://testserver")

    def ics(self, path):
        self.client.logout()
        r = self.client.get(path)
        self.client.force_login(self.jody)
        return r

    def test_off_by_default(self):
        self.assertEqual(props(self.client, "/profile/")["calendar"]["url"], "")
        self.assertEqual(self.ics(f"/calendar/{self.jody.pk}-.ics").status_code, 404)

    def test_feed_has_own_stays_and_events_without_notes(self):
        r = self.ics(self.turn_on())
        self.assertEqual(r["Content-Type"], "text/calendar; charset=utf-8")
        body = r.content.decode()
        self.assertTrue(body.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertIn("SUMMARY:Web Summit\\; day 1\\, 2", body)
        self.assertIn(f"DTSTART;VALUE=DATE:{self.d:%Y%m%d}", body)
        self.assertIn(f"DTEND;VALUE=DATE:{self.d + timedelta(days=3):%Y%m%d}", body)  # exclusive
        self.assertIn("STATUS:TENTATIVE", body)
        self.assertIn("SUMMARY:Keynote", body)
        self.assertNotIn("4321", body)
        self.assertNotIn("secret", body)
        self.assertNotIn("Old", body)  # more than a year ago
        self.assertNotIn("eve:", body)  # following is off by default
        for line in body.split("\r\n"):
            self.assertLessEqual(len(line.encode()), 75)

    def test_following_at_their_level(self):
        path = self.turn_on()
        self.client.post("/profile/calendar/", {"action": "following", "include": "1"})
        body = self.ics(path).content.decode()
        self.assertIn("SUMMARY:eve: Lisbon\\, PT", body)
        self.assertNotIn("Surf", body)
        self.assertNotIn("bob:", body)  # busy level: not in the feed
        self.assertNotIn("Wedding", body)

    def test_reset_and_off_break_old_links(self):
        old = self.turn_on()
        self.client.post("/profile/calendar/", {"action": "reset"})
        new = props(self.client, "/profile/")["calendar"]["url"].removeprefix("http://testserver")
        self.assertNotEqual(old, new)
        self.assertEqual(self.ics(old).status_code, 404)
        self.assertEqual(self.ics(new).status_code, 200)
        self.client.post("/profile/calendar/", {"action": "off"})
        self.assertEqual(self.ics(new).status_code, 404)

    def test_bad_tokens(self):
        self.turn_on()
        key = self.jody.profile.__class__.objects.get(user=self.jody).calendar_key
        for token in [f"{self.eve.pk}-{key}", f"{self.jody.pk}-wrong", "nonsense", f"x-{key}"]:
            self.assertEqual(self.ics(f"/calendar/{token}.ics").status_code, 404, token)

    def test_long_lines_are_folded(self):
        self.mine.title = "Ç" * 60
        self.mine.save()
        body = self.ics(self.turn_on()).content.decode()
        self.assertIn("\r\n ", body)
        unfolded = body.replace("\r\n ", "")
        self.assertIn("SUMMARY:" + "Ç" * 60, unfolded)

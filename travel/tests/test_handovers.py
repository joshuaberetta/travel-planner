"""Handovers: a booking's end stands out as much as its start. The test clock
is 25 Dec 2026, 12:00 UTC; every name, place and amount here is made up."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.urls import reverse

from travel import handovers, mcp, notes

from . import pages
from .factories import make_booking, make_place, make_stay, make_user

BKK = ZoneInfo("Asia/Bangkok")  # UTC+7: 19:00 on the 25th at the test's noon
TOKYO = ZoneInfo("Asia/Tokyo")


def at(zone, day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=zone)


class TodayAndTomorrowTests(TestCase):
    def setUp(self):
        self.kit = make_user("kit")
        self.scooter = make_booking(
            self.kit,
            kind="car",
            title="Scooter",
            origin="Harbour shop",
            destination="Palm Bay",
            starts_at=at(BKK, 24, 10),
            start_tz="Asia/Bangkok",
            ends_at=at(BKK, 25, 21),
            end_tz="Asia/Bangkok",
            notes="Pay 500 cash, collect the 2,000 deposit.",
        )
        self.room = make_booking(
            self.kit,
            kind="lodging",
            title="Garden House",
            destination="Palm Bay",
            starts_at=at(BKK, 22, 14),
            start_tz="Asia/Bangkok",
            ends_at=at(BKK, 26, 11),
            end_tz="Asia/Bangkok",
        )
        self.client.force_login(self.kit)

    def rows(self):
        return pages.props(self.client, reverse("travel:dashboard"))["handovers"]

    def test_a_return_tonight_and_a_checkout_tomorrow_head_the_dashboard(self):
        today, tomorrow = self.rows()
        self.assertEqual((today["day"], tomorrow["day"]), ("today", "tomorrow"))
        back = today["items"][0]
        self.assertEqual((back["action"], back["time"]), ("return", "21:00"))
        self.assertEqual(back["place"], "Palm Bay")  # where it goes back, not where it came from
        self.assertIn("collect the 2,000 deposit", back["notes"])
        self.assertFalse(back["passed"])
        out = tomorrow["items"][0]
        self.assertEqual((out["action"], out["time"]), ("check_out", "11:00"))
        self.assertEqual(out["place"], "Palm Bay")
        self.assertEqual(today["items"][0]["zone"], "")  # one zone: no need to say it

    def test_a_started_booking_stays_in_coming_up_until_it_ends(self):
        page = pages.props(self.client, reverse("travel:dashboard"))
        coming = {b["name"]: b for b in page["bookings"]}
        self.assertEqual(set(coming), {"Scooter", "Garden House"})
        self.assertEqual(coming["Scooter"]["due"]["text"], "Return Fri 25 Dec, 21:00")
        self.assertTrue(coming["Scooter"]["due"]["soon"])
        self.assertIn("Check out", coming["Garden House"]["due"]["text"])
        self.assertEqual(coming["Garden House"]["where"], "Palm Bay")
        listed = pages.props(self.client, reverse("travel:bookings"))["upcoming"]
        self.assertEqual({b["name"] for b in listed}, set(coming))

    def test_today_is_the_bookings_own_day_and_a_missed_return_stays(self):
        # 18:00 in Bangkok is past: still listed for the rest of that day there, and said.
        self.scooter.ends_at = at(BKK, 25, 18)
        self.scooter.save()
        back = self.rows()[0]["items"][0]
        self.assertTrue(back["passed"] and back["late"])
        # 01:00 on the 26th in Tokyo is still the 25th in UTC: it is "tomorrow" there.
        make_booking(
            self.kit, kind="car", title="Van", starts_at=at(TOKYO, 26, 1), start_tz="Asia/Tokyo"
        )
        days = {d["day"]: [i["name"] for i in d["items"]] for d in self.rows()}
        self.assertIn("Van", days["tomorrow"])
        # Nothing due: no block at all.
        from travel.models import Booking

        Booking.objects.filter(owner=self.kit).delete()
        self.assertEqual(self.rows(), [])

    def test_a_check_in_comes_after_the_flight_that_gets_there(self):
        from travel.models import Booking

        Booking.objects.filter(owner=self.kit).delete()
        make_booking(
            self.kit,
            kind="lodging",
            title="Maple Inn",
            starts_at=at(TOKYO, 26, 15),  # 06:00 UTC
            start_tz="Asia/Tokyo",
            ends_at=at(TOKYO, 29, 11),
            end_tz="Asia/Tokyo",
        )
        make_booking(
            self.kit,
            title="Flight north",
            origin="Riverton",
            destination="Maple City",
            starts_at=at(BKK, 26, 16),  # 09:00 UTC: after the room opens
            start_tz="Asia/Bangkok",
            ends_at=at(TOKYO, 26, 23, 30),
            end_tz="Asia/Tokyo",
        )
        items = [i for d in self.rows() for i in d["items"]]
        self.assertEqual([i["action"] for i in items], ["depart", "check_in"])
        self.assertTrue(items[1]["from"])
        self.assertEqual([bool(i["zone"]) for i in items], [True, True])  # the zone changes
        coming = pages.props(self.client, reverse("travel:dashboard"))["bookings"]
        self.assertEqual([b["name"] for b in coming], ["Flight north", "Maple Inn"])

    def test_a_table_and_an_activity_are_one_row_each_in_time_order(self):
        make_booking(
            self.kit,
            kind="experience",
            title="Massage",
            destination="Palm Bay spa",
            starts_at=at(BKK, 25, 19, 30),
            start_tz="Asia/Bangkok",
            ends_at=at(BKK, 25, 20, 30),
            end_tz="Asia/Bangkok",
            notes="Bring cash.",
        )
        make_booking(
            self.kit,
            kind="restaurant",
            title="Dinner",
            provider="Noodle Bar",
            destination="Noodle Bar",
            starts_at=at(BKK, 26, 19),
            start_tz="Asia/Bangkok",
        )
        make_booking(
            self.kit,
            kind="ticket",
            title="Show",
            starts_at=at(BKK, 25, 22),
            start_tz="Asia/Bangkok",
        )
        today, tomorrow = self.rows()
        self.assertEqual([i["action"] for i in today["items"]], ["activity", "return"])
        massage = today["items"][0]
        self.assertEqual((massage["time"], massage["until"]), ("19:30", "20:30"))
        self.assertEqual((massage["place"], massage["notes"]), ("Palm Bay spa", "Bring cash."))
        self.assertEqual([i["action"] for i in tomorrow["items"]], ["check_out", "table"])
        self.assertEqual(tomorrow["items"][1]["until"], "")
        # A table titled "Dinner" says which restaurant, once; a title that names it needs no more.
        dinner = tomorrow["items"][1]
        self.assertEqual(
            (dinner["name"], dinner["provider"], dinner["place"]), ("Dinner", "Noodle Bar", "")
        )
        self.assertEqual(massage["provider"], "")
        self.scooter.provider = "scooter"
        self.scooter.save()
        self.assertEqual(self.rows()[0]["items"][1]["provider"], "")
        self.assertEqual([h["action"] for h in handovers.plain(self.kit)][0], "activity")

    def test_the_timeline_marks_both_ends_and_the_to_do_page_shows_the_block(self):
        feed = pages.props(self.client, reverse("travel:timeline"))["feed"]
        marks = [s["title"] for s in feed["events"] if s.get("booking")]
        self.assertTrue(any("Return: Scooter 21:00" in m for m in marks), marks)
        self.assertTrue(any("Pick up: Scooter 10:00" in m for m in marks), marks)
        self.assertTrue(any("Check out: Garden House" in m for m in marks), marks)
        todo = pages.props(self.client, reverse("travel:todo"))
        self.assertEqual(todo["handovers"][0]["items"][0]["action"], "return")

    def test_the_connector_lists_what_has_started_and_what_is_due(self):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "list_bookings", "arguments": {}},
            },
            self.kit,
            {"read", "budget"},
        )["result"]["structuredContent"]
        self.assertEqual({b["title"] for b in reply["bookings"]}, {"Scooter", "Garden House"})
        self.assertEqual(
            [(h["day"], h["action"]) for h in reply["handovers"]],
            [("today", "return"), ("tomorrow", "check_out")],
        )

    def test_the_day_before_email_has_the_ends_too(self):
        stay = make_stay(
            self.kit.person, make_place("Maple City", 35.0, 135.0, "JP"), date(2026, 12, 26),
            date(2026, 12, 29), status="confirmed",
        )  # fmt: skip
        labels = [b["label"] for b in notes.day_before(stay)["bookings"]]
        self.assertIn("Return: Scooter", labels)
        self.assertIn("Check out: Garden House", labels)
        self.assertTrue(handovers.between(self.kit, date(2026, 12, 25), date(2026, 12, 25)))
        self.assertEqual(UTC.utcoffset(None), timedelta(0))

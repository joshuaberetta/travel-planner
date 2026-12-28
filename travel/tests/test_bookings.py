"""Bookings (D2): owner-only, times in their own time zones, logged."""

import json
from datetime import UTC, datetime, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import mcp, services
from travel.models import Booking, Change, Trip

from . import pages
from .factories import make_place, make_stay, make_user, share


class BookingTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.eve = make_user("eve")
        share(self.jody, self.eve)
        d = timezone.localdate() + timedelta(days=30)
        self.day = d
        self.stay = make_stay(
            self.jody.person,
            make_place("London", 51.5, -0.12, "GB"),
            d,
            d + timedelta(days=4),
            title="Forum",
            visibility="friends",
        )
        self.client.force_login(self.jody)

    def form(self, **extra):
        return {
            "kind": "flight",
            "title": "TP1350",
            "provider": "TAP",
            "reference": "ABC123",
            "origin": "Lisbon",
            "destination": "London",
            "starts_at": f"{self.day}T10:05",
            "start_tz": "Europe/Lisbon",
            "ends_at": f"{self.day}T12:40",
            "end_tz": "Europe/London",
            "cost": "189.50",
            "currency": "eur",
            "stay": self.stay.pk,
            **extra,
        }

    def add(self, **extra):
        return self.client.post(reverse("travel:booking_create"), self.form(**extra))

    def test_create_with_time_zones(self):
        r = self.add()
        b = Booking.objects.get()
        self.assertRedirects(r, reverse("travel:stay_detail", args=[self.stay.code]))
        self.assertEqual(b.owner, self.jody)
        self.assertEqual(b.currency, "EUR")
        self.assertEqual(b.local_start.strftime("%H:%M"), "10:05")
        self.assertEqual(b.local_end.strftime("%H:%M"), "12:40")
        self.assertEqual(Change.objects.get().kind, "booking")
        page = self.client.get(reverse("travel:stay_detail", args=[self.stay.code]))
        self.assertContains(page, "ABC123")
        self.assertContains(page, "10:05")
        self.assertContains(page, "12:40")

    def test_edit_shows_local_times(self):
        self.add()
        b = Booking.objects.get()
        form = pages.props(self.client, reverse("travel:booking_edit", args=[b.code]))["form"]
        self.assertEqual(form["fields"]["starts_at"]["value"], f"{self.day}T10:05")
        self.assertEqual(form["fields"]["starts_at"]["type"], "datetime")

    def test_end_before_start_across_zones(self):
        # 10:05 Lisbon is 10:05 London in winter, 11:05 London in summer: 09:00 is too early.
        self.add(ends_at=f"{self.day}T09:00")
        self.assertFalse(Booking.objects.exists())

    def test_bad_zone_and_missing_currency(self):
        r = self.add(start_tz="Mars/Base", currency="")
        self.assertContains(r, "Pick a time zone", status_code=422)
        self.assertContains(r, "Which currency?", status_code=422)
        self.assertFalse(Booking.objects.exists())

    def test_duplicate_reference_and_time(self):
        self.add()
        r = self.add(reference="abc123")
        self.assertContains(r, "already saved this booking", status_code=422)
        self.assertEqual(Booking.objects.count(), 1)
        # Same reference, return flight: fine.
        self.add(starts_at=f"{self.day + timedelta(days=4)}T18:00", ends_at="")
        self.assertEqual(Booking.objects.count(), 2)

    def test_others_get_404_and_never_see_bookings(self):
        self.add()
        b = Booking.objects.get()
        self.client.force_login(self.eve)
        for name in ("booking_edit", "booking_delete"):
            self.assertEqual(
                self.client.get(reverse(f"travel:{name}", args=[b.code])).status_code, 404
            )
        self.assertNotContains(self.client.get(reverse("travel:bookings")), "ABC123")
        page = self.client.get(reverse("travel:stay_detail", args=[self.stay.code]))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "ABC123")
        self.assertNotIn("ABC123", self.client.get(reverse("travel:data_json")).content.decode())
        # Eve can't attach a booking to Jody's stay.
        self.client.post(reverse("travel:booking_create"), self.form(reference="EVE1"))
        self.assertFalse(Booking.objects.filter(reference="EVE1").exists())

    def test_list_upcoming_and_past(self):
        self.add()
        self.add(
            reference="OLD",
            starts_at="2020-01-01T08:00",
            ends_at="2020-01-01T09:00",
            stay="",
        )
        props = pages.props(self.client, reverse("travel:bookings"))
        self.assertEqual([b["reference"] for b in props["upcoming"]], ["ABC123"])
        self.assertEqual([b["reference"] for b in props["past"]], ["OLD"])

    def test_on_trip_page_through_stay(self):
        trip = Trip.objects.create(owner=self.jody, title="UK")
        self.stay.trip = trip
        self.stay.save()
        self.add()
        self.add(reference="T2", stay="", trip=trip.pk, ends_at="")
        page = self.client.get(reverse("travel:trip_detail", args=[trip.code]))
        self.assertContains(page, "ABC123")
        self.assertContains(page, "T2")

    def test_prefill_from_stay(self):
        url = reverse("travel:booking_create") + f"?stay={self.stay.pk}"
        form = pages.props(self.client, url)["form"]
        self.assertEqual(form["fields"]["stay"]["value"], str(self.stay.pk))

    def test_delete_and_undo(self):
        self.add()
        b = Booking.objects.get()
        self.client.post(reverse("travel:booking_delete", args=[b.code]))
        self.assertFalse(Booking.objects.exists())
        services.undo(self.jody, Change.objects.filter(action="delete").get())
        b = Booking.objects.get()
        self.assertEqual(b.reference, "ABC123")
        self.assertEqual(str(b.cost), "189.50")
        self.assertEqual(b.local_start.strftime("%H:%M"), "10:05")

    def test_undo_update_keeps_instant(self):
        self.add()
        b = Booking.objects.get()
        services.save_booking(self.jody, {"seat": "12A"}, b)
        services.undo(self.jody, Change.objects.filter(action="update").get())
        b.refresh_from_db()
        self.assertEqual(b.seat, "")
        self.assertEqual(b.local_start.strftime("%H:%M"), "10:05")

    def test_aware_iso_input(self):
        b = services.save_booking(
            self.jody,
            {"kind": "train", "starts_at": "2027-03-01T09:00:00+00:00", "start_tz": "Europe/Paris"},
        )
        self.assertEqual(b.starts_at, datetime(2027, 3, 1, 9, tzinfo=UTC))
        self.assertEqual(b.local_start.strftime("%H:%M"), "10:00")

    def test_connector_doesnt_see_booking_changes(self):
        self.add()
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "list_changes", "arguments": {}},
            },
            self.jody,
            {"read"},
            "mcp:Claude",
        )
        self.assertNotIn("ABC123", json.dumps(reply))
        self.assertNotIn("booking", json.dumps(reply["result"]["structuredContent"]))


class StartingClockTests(TestCase):
    """A new booking starts on the clock where it happens: a journey where
    it leaves from, anything else at the stay."""

    def setUp(self):
        self.sam = make_user("sam")
        self.client.force_login(self.sam)
        today = timezone.localdate()
        self.lisbon = make_stay(
            self.sam.person,
            make_place("Lisbon", 38.72, -9.14, "PT"),
            today + timedelta(days=5),
            today + timedelta(days=10),
        )
        self.tokyo = make_stay(
            self.sam.person,
            make_place("Tokyo", 35.68, 139.69, "JP"),
            today + timedelta(days=10),
            today + timedelta(days=20),
        )

    def new(self, query):
        return pages.props(self.client, reverse("travel:booking_create") + query)

    def test_a_journey_leaves_on_the_clock_of_the_stay_before(self):
        props = self.new(f"?stay={self.tokyo.pk}")
        fields = props["form"]["fields"]
        self.assertEqual(fields["kind"]["value"], "flight")
        self.assertEqual(fields["start_tz"]["value"], "Europe/Lisbon")
        self.assertEqual(fields["end_tz"]["value"], "Asia/Tokyo")
        self.assertEqual(props["zones"], {"there": "Asia/Tokyo", "from": "Europe/Lisbon"})

    def test_lodging_is_on_the_clock_of_the_stay(self):
        fields = self.new(f"?stay={self.tokyo.pk}&kind=lodging")["form"]["fields"]
        self.assertEqual(fields["start_tz"]["value"], "Asia/Tokyo")
        self.assertIn(fields["end_tz"]["value"], ("", None))

    def test_home_when_nothing_comes_before(self):
        profile = self.sam.profile
        profile.home_base = make_place("Toronto", 43.65, -79.38, "CA")
        profile.save()
        fields = self.new(f"?stay={self.lisbon.pk}")["form"]["fields"]
        self.assertEqual(fields["start_tz"]["value"], "America/Toronto")
        # And with no stay named, home rather than UTC.
        self.assertEqual(self.new("")["form"]["fields"]["start_tz"]["value"], "America/Toronto")

    def test_an_unknown_kind_is_ignored_and_an_edit_has_no_zones(self):
        self.assertEqual(self.new("?kind=nonsense")["form"]["fields"]["kind"]["value"], "flight")
        start = timezone.now() + timedelta(days=6)
        b = Booking.objects.create(
            owner=self.sam, kind="train", starts_at=start, start_tz="Europe/Lisbon"
        )
        props = pages.props(self.client, reverse("travel:booking_edit", args=[b.code]))
        self.assertIsNone(props["zones"])

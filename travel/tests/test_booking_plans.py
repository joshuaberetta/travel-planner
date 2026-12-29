"""Things booked to do during a stay: a table, a class. They are bookings of
their own kinds, shown on their day and never as a stay."""

from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import journeys, mcp, money, services
from travel.models import Booking, Expense, Stay

from . import pages
from .factories import make_place, make_stay, make_user

ALL = {"read", "write", "budget"}


class PlanTests(TestCase):
    def setUp(self):
        self.maya = make_user("maya")
        self.d = timezone.localdate() + timedelta(days=30)
        self.stay = make_stay(
            self.maya.person,
            make_place("Porto", 41.15, -8.61, "PT"),
            self.d,
            self.d + timedelta(days=4),
            title="Porto",
        )
        patcher = mock.patch.object(money, "_fetch", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client.force_login(self.maya)

    def call(self, name, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            self.maya,
            ALL,
            "mcp:Claude",
        )
        return reply["result"]["structuredContent"]

    def dinner(self, **extra):
        day = self.d + timedelta(days=1)
        return services.save_booking(
            self.maya,
            {
                "kind": "restaurant",
                "title": "Casa Lume",
                "destination": "Rua das Flores 12, Porto",
                "starts_at": f"{day}T19:30",
                "start_tz": "Europe/Lisbon",
                "ends_at": f"{day}T21:30",
                "party_size": 2,
                "phone": "+351 220 000 000",
                "stay": self.stay.pk,
                **extra,
            },
        )

    def test_a_table_is_named_once_and_says_where(self):
        b = self.dinner()
        self.assertEqual(b.label, "Casa Lume")
        self.assertEqual(b.route, "")
        self.assertEqual(b.where, "Rua das Flores 12, Porto")
        self.assertEqual((b.party_size, b.phone), (2, "+351 220 000 000"))

    def test_the_connector_adds_reads_and_changes_one(self):
        day = self.d + timedelta(days=2)
        out = self.call(
            "add_booking",
            kind="experience",
            title="Tile painting class",
            destination="Atelier Azul, Porto",
            starts_at=f"{day}T10:00",
            start_tz="Europe/Lisbon",
            party_size=3,
            phone="+351 220 111 111",
            stay_id=self.stay.pk,
        )
        b = Booking.objects.get()
        self.assertEqual((b.kind, b.party_size, b.stay_id), ("experience", 3, self.stay.pk))
        text = str(out) + str(self.call("list_bookings"))
        self.assertIn("Atelier Azul, Porto", text)
        self.assertIn("+351 220 111 111", text)

    def test_one_saved_as_other_becomes_a_restaurant_in_place(self):
        b = self.dinner(kind="other")
        self.assertEqual(b.label, "Casa Lume Rua das Flores 12, Porto")
        self.call("add_booking", id=b.pk, kind="restaurant")
        b.refresh_from_db()
        self.assertEqual((b.kind, b.label), ("restaurant", "Casa Lume"))
        self.assertEqual(Booking.objects.count(), 1)

    def test_it_shows_on_the_timeline_on_its_day_and_is_not_a_stay(self):
        with mock.patch("travel.billing.has_feature", return_value=True):
            b = self.dinner()
            feed = pages.props(self.client, reverse("travel:timeline"))["feed"]
        marks = [e for e in feed["events"] if e.get("plan")]
        self.assertEqual(len(marks), 1)
        day = (self.d + timedelta(days=1)).isoformat()
        self.assertEqual((marks[0]["start"], marks[0]["end"]), (day, day))
        self.assertIn("Casa Lume", marks[0]["title"])
        self.assertIn("19:30", marks[0]["title"])
        self.assertEqual(marks[0]["url"], reverse("travel:booking_detail", args=[b.code]))
        self.assertEqual(Stay.objects.count(), 1)
        self.assertEqual(len(feed["stays"]), 1)

    def test_plans_for_a_stay_are_in_time_order_and_only_its_own(self):
        late = self.dinner()
        early = self.dinner(
            kind="experience",
            title="Tile painting class",
            starts_at=f"{self.d + timedelta(days=1)}T10:00",
            ends_at="",
            stay="",
        )
        elsewhere = self.dinner(
            title="Far away", starts_at=f"{self.d + timedelta(days=40)}T20:00", ends_at="", stay=""
        )
        flight = services.save_booking(
            self.maya,
            {"kind": "flight", "starts_at": f"{self.d}T08:00", "start_tz": "Europe/Lisbon"},
        )
        rows = journeys.plans([late, early, elsewhere, flight], self.stay)
        self.assertEqual([r["name"] for r in rows], ["Tile painting class", "Casa Lume"])
        self.assertEqual(rows[1]["when"], "19:30 – 21:30")
        self.assertEqual(journeys.travel_days([late, early]), [])

    def test_cost_counts_as_food_or_activities(self):
        self.assertEqual(money.BOOKING_CATEGORY[Booking.Kind.RESTAURANT], Expense.Kind.FOOD)
        self.assertEqual(money.BOOKING_CATEGORY[Booking.Kind.EXPERIENCE], Expense.Kind.ACTIVITIES)

    def test_the_form_takes_the_new_kinds(self):
        with mock.patch("travel.billing.has_feature", return_value=True):
            form = pages.props(self.client, reverse("travel:booking_create"))["form"]
        kinds = [c[0] for c in form["fields"]["kind"]["choices"]]
        self.assertIn("restaurant", kinds)
        self.assertIn("experience", kinds)
        self.assertIn("party_size", form["fields"])

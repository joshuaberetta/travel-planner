"""Connector tools for trips, bookings and money (D5)."""

from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from travel import mcp, money
from travel.models import Booking, Change, Draft, Expense, Trip

from .factories import make_place, make_stay, make_user

ALL = {"read", "write", "budget"}


class MoneyToolTests(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.d = timezone.localdate() + timedelta(days=30)
        self.stay = make_stay(
            self.josh.person,
            make_place("London", 51.5, -0.12, "GB"),
            self.d,
            self.d + timedelta(days=4),
            title="Forum",
        )
        patcher = mock.patch.object(money, "_fetch", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, name, scopes=ALL, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            self.josh,
            scopes,
            "mcp:Claude",
        )
        return reply.get("error") or reply["result"]

    def ok(self, name, scopes=ALL, **arguments):
        result = self.call(name, scopes, **arguments)
        self.assertNotIn("code", result, result)
        self.assertFalse(result.get("isError"), result)
        return result["structuredContent"]

    def flight(self, **extra):
        return self.ok(
            "add_booking",
            kind="flight",
            title="TP1350",
            reference="ABC123",
            origin="Lisbon",
            destination="London",
            starts_at=f"{self.d}T10:05",
            start_tz="Europe/Lisbon",
            ends_at=f"{self.d}T12:40",
            end_tz="Europe/London",
            cost=189.5,
            currency="EUR",
            stay_id=self.stay.pk,
            **extra,
        )

    def test_trip_tools(self):
        out = self.ok("save_trip", title="UK", stay_ids=[self.stay.pk], dry_run=True)
        self.assertIsNone(out["trip"]["id"])
        self.assertFalse(Trip.objects.exists())
        out = self.ok("save_trip", title="UK", stay_ids=[self.stay.pk])
        trip_id = out["trip"]["id"]
        self.assertEqual(out["stays_added"], 1)
        listed = self.ok("list_trips", scopes={"read"})
        self.assertEqual(listed["upcoming"][0]["stay_ids"], [self.stay.pk])
        # Without money access: no bookings or budget on the trip.
        self.flight()
        got = self.ok("get_trip", scopes={"read"}, id=trip_id)
        self.assertNotIn("bookings", got)
        self.assertNotIn("budget", got)
        got = self.ok("get_trip", id=trip_id)
        self.assertEqual(got["bookings"][0]["reference"], "ABC123")
        self.assertEqual(got["budget"]["spent"], "189.50")
        self.assertEqual(self.ok("get_item", kind="trip", id=trip_id)["title"], "UK")

    def test_cannot_pick_others_stays(self):
        eve = make_user("eve")
        theirs = make_stay(eve.person)
        result = self.call("save_trip", title="X", stay_ids=[theirs.pk])
        self.assertTrue(result["isError"])
        self.assertFalse(Trip.objects.exists())

    def test_add_booking_times_and_dedupe(self):
        out = self.flight()
        self.assertEqual(out["action"], "create")
        self.assertEqual(out["item"]["starts_at"][:16], f"{self.d}T10:05")
        self.assertEqual(out["item"]["source"], "Claude")
        again = self.flight(seat="14C")
        self.assertTrue(again["matched_existing"])
        self.assertEqual(again["changes"], {"seat": ["", "14C"]})
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(len(self.ok("list_bookings")["bookings"]), 1)

    def test_bad_booking_is_a_tool_error(self):
        result = self.call(
            "add_booking", kind="flight", starts_at=f"{self.d}T10:05", start_tz="Mars/Base"
        )
        self.assertTrue(result["isError"])
        self.assertIn("start_tz", result["content"][0]["text"])

    def test_expense_and_budget(self):
        b = self.flight()["id"]
        self.ok(
            "add_expense",
            description="Hotel",
            category="lodging",
            date=str(self.d),
            planned=300,
            actual="255",
            currency="EUR",  # said, or it would be the stay's own currency
            stay_id=self.stay.pk,
        )
        self.ok(
            "add_expense",
            description="Flight",
            actual=189.5,
            booking_id=b,
            is_work=True,
            claim="reimbursable",
            date=str(self.d),
        )
        out = self.ok("get_budget", year=self.d.year)
        # The flight is owed back by work: counted once, there, and not as spending.
        self.assertEqual(out["totals"]["spent"], "255.00")
        self.assertEqual(out["totals"]["owed_back"], "189.50")
        self.assertEqual(Expense.objects.get(description="Hotel").currency, "EUR")

    def test_without_budget_scope(self):
        self.assertEqual(self.call("add_booking", scopes={"read", "write"})["code"], -32602)
        self.flight()
        changes = self.ok("list_changes", scopes={"read"})["changes"]
        self.assertEqual(changes, [])
        self.assertEqual(
            self.call("get_item", scopes={"read"}, kind="booking", id=1)["code"], -32602
        )
        self.assertEqual(
            self.call("delete_item", scopes={"read", "write"}, kind="booking", id=1)["code"],
            -32602,
        )

    def test_delete_and_undo_booking(self):
        b = self.flight()["id"]
        self.ok("delete_item", kind="booking", id=b)
        self.assertFalse(Booking.objects.exists())
        self.ok("undo_last_change")
        self.assertEqual(Booking.objects.get().reference, "ABC123")
        kinds = {c["kind"] for c in self.ok("list_changes")["changes"]}
        self.assertEqual(kinds, {"booking"})

    def test_booking_drafts(self):
        items = [
            {
                "kind": "booking",
                "title": "TP1350",
                "reference": "ABC123",
                "starts_at": f"{self.d}T10:05",
                "start_tz": "Europe/Lisbon",
                "origin": "Lisbon",
                "destination": "London",
                "cost": 189.5,
                "currency": "EUR",
            },
        ]
        self.assertEqual(
            self.call("create_drafts", scopes={"read", "write"}, items=items)["code"], -32602
        )
        out = self.ok("create_drafts", items=items, source="Email from TAP", external_ref="m1")
        draft = out["drafts"][0]
        self.assertIsNone(draft["match"])
        self.assertEqual(draft["problems"], {})
        self.assertEqual(self.ok("list_drafts", scopes={"read"})["drafts"], [])
        saved = self.ok("confirm_draft", id=draft["id"])
        self.assertEqual(saved["kind"], "booking")
        b = Booking.objects.get()
        self.assertEqual((b.source, b.cost), ("Email from TAP", Decimal("189.50")))
        # The same email again matches the saved booking.
        # The same email again matches the saved booking, and has nothing to review.
        again = self.ok("create_drafts", items=items, source="Email from TAP", external_ref="m1")
        self.assertEqual(again["drafts"][0]["match"]["id"], b.pk)
        self.assertEqual(again["drafts"][0]["status"], "up_to_date")
        self.assertEqual(again["drafts"][0]["match"]["would_change"], {})
        self.assertEqual(Draft.objects.filter(status="pending").count(), 0)
        # A new time on the same reference and route is the same flight, changed.
        later = [{**items[0], "starts_at": f"{self.d}T10:50"}]
        moved = self.ok("create_drafts", items=later, source="Email from TAP", external_ref="m2")
        match = moved["drafts"][0]["match"]
        self.assertEqual((match["id"], match["reason"]), (b.pk, "reference_route"))
        self.assertEqual(list(match["would_change"]), ["starts_at"])
        self.ok("confirm_draft", id=moved["drafts"][0]["id"])
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(Booking.objects.get().local_start.strftime("%H:%M"), "10:50")
        self.assertTrue(Change.objects.filter(kind="booking", channel="mcp:Claude").exists())

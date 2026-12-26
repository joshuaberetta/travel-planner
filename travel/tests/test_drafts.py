"""Drafts (C5): proposals from outside sources wait for review."""

import json
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from travel import mcp
from travel.models import Change, Draft, Event, Stay

from . import pages
from .factories import make_place, make_stay, make_user
from .pages import props


class DraftTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.lisbon = make_place("Lisbon", 38.72, -9.14, "PT")
        self.d = timezone.localdate() + timedelta(days=30)
        self.start, self.end = self.d.isoformat(), (self.d + timedelta(days=4)).isoformat()

    def call(self, name, user=None, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            user or self.jody,
            {"read", "write"},
            "mcp:Claude",
        )
        return reply.get("error") or reply["result"]

    def ok(self, name, **arguments):
        result = self.call(name, **arguments)
        self.assertNotIn("code", result, result)
        self.assertFalse(result.get("isError"), result)
        return result["structuredContent"]

    def email(self, **extra):
        return self.ok(
            "create_drafts",
            source="Email from Hotel Lx, 3 Jan",
            external_ref="msg-42",
            items=[
                {
                    "kind": "stay",
                    "place": "Lisbon",
                    "title": "Hotel Lx",
                    "start": self.start,
                    "end": self.end,
                    **extra,
                },
                {
                    "kind": "event",
                    "title": "Flight TP123",
                    "start": self.start,
                    "category": "travel",
                },
            ],
        )

    def test_drafts_change_nothing_until_confirmed(self):
        result = self.email()
        self.assertEqual(len(result["drafts"]), 2)
        self.assertFalse(Stay.objects.exists())
        self.assertFalse(Event.objects.exists())
        self.assertFalse(Change.objects.exists())
        stay, flight = result["drafts"]
        self.assertEqual((stay["external_ref"], flight["external_ref"]), ("msg-42#1", "msg-42#2"))
        self.assertIsNone(stay["match"])
        self.assertEqual(flight["end"], self.start)

    def test_same_email_twice_updates_the_drafts(self):
        self.email()
        again = self.email(title="Hotel Lx (late checkout)")
        self.assertEqual(Draft.objects.count(), 2)
        self.assertEqual(again["drafts"][0]["title"], "Hotel Lx (late checkout)")

    def test_confirm_saves_and_logs(self):
        [stay_draft, _] = self.email()["drafts"]
        preview = self.ok("confirm_draft", id=stay_draft["id"], dry_run=True)
        self.assertEqual(preview["action"], "create")
        self.assertFalse(Stay.objects.exists())
        saved = self.ok("confirm_draft", id=stay_draft["id"], visibility="friends")
        stay = Stay.objects.get(pk=saved["id"])
        self.assertEqual(
            (stay.title, stay.external_ref, stay.visibility), ("Hotel Lx", "msg-42#1", "friends")
        )
        self.assertEqual(Change.objects.get().channel, "mcp:Claude")
        self.assertEqual(Draft.objects.get(pk=stay_draft["id"]).status, "confirmed")
        self.assertEqual(len(self.ok("list_drafts")["drafts"]), 1)
        self.assertEqual(self.call("confirm_draft", id=stay_draft["id"])["code"], -32602)

    def test_matches_existing_by_reference_and_by_dates_and_place(self):
        booked = make_stay(
            self.jody.person,
            self.lisbon,
            start=self.d,
            end=self.d + timedelta(days=4),
            title="Lisbon trip",
            external_ref="BK-9",
            visibility="friends",
            status="tentative",
        )
        [by_ref] = self.ok(
            "create_drafts",
            items=[
                {
                    "place": "Lisbon",
                    "start": self.start,
                    "end": (self.d + timedelta(days=6)).isoformat(),
                    "external_ref": "BK-9",
                }
            ],
        )["drafts"]
        self.assertEqual(
            (by_ref["match"]["id"], by_ref["match"]["reason"]), (booked.pk, "external_ref")
        )
        self.assertIn("end_date", by_ref["match"]["would_change"])
        [by_place] = self.ok(
            "create_drafts",
            items=[{"place": "Lisbon", "title": "Hotel", "start": self.start, "end": self.end}],
        )["drafts"]
        self.assertEqual(by_place["match"]["reason"], "same_dates_place")
        # Confirming the match updates it, keeping its title unless the draft has one.
        self.ok("confirm_draft", id=by_ref["id"])
        booked.refresh_from_db()
        self.assertEqual(
            (booked.title, booked.end_date), ("Lisbon trip", self.d + timedelta(days=6))
        )
        # Fields the draft didn't mention keep their values.
        self.assertEqual((booked.visibility, booked.status), ("friends", "tentative"))
        self.assertEqual(Stay.objects.count(), 1)
        # Or save it as a separate stay.
        self.ok("confirm_draft", id=by_place["id"], as_new=True)
        self.assertEqual(Stay.objects.count(), 2)

    def test_problems_are_shown_not_saved(self):
        result = self.ok(
            "create_drafts",
            items=[
                {"place": "Atlantis", "start": self.start, "end": self.end},
                {"place": "Lisbon", "start": self.end, "end": self.start},
            ],
        )
        nowhere, backwards = result["drafts"]
        self.assertIn("place", nowhere["problems"])
        self.assertIn("end_date", backwards["problems"])
        failed = self.call("confirm_draft", id=backwards["id"])
        self.assertTrue(failed["isError"])
        fixed = self.ok(
            "confirm_draft", id=backwards["id"], end=(self.d + timedelta(days=9)).isoformat()
        )
        self.assertEqual(fixed["action"], "create")

    def test_discard_and_privacy(self):
        [draft, _] = self.email()["drafts"]
        eve = make_user("eve")
        self.assertEqual(self.call("discard_draft", user=eve, id=draft["id"])["code"], -32602)
        self.assertEqual(self.ok("list_drafts", user=eve)["drafts"], [])
        self.ok("discard_draft", id=draft["id"])
        self.assertEqual(Draft.objects.get(pk=draft["id"]).status, "discarded")
        self.assertFalse(Stay.objects.exists())

    def test_limits(self):
        self.assertEqual(self.call("create_drafts", items=[])["code"], -32602)
        many = [{"place": "Lisbon", "start": self.start, "end": self.end}] * 21
        self.assertEqual(self.call("create_drafts", items=many)["code"], -32602)

    def test_web_inbox(self):
        [stay_draft, flight] = self.email()["drafts"]
        self.client.force_login(self.jody)
        page = self.client.get("/drafts/")
        self.assertContains(page, "Hotel Lx")
        self.assertContains(page, "Flight TP123")
        items = pages.page(self.client, "/drafts/")["shared"]["nav"]["items"]
        self.assertEqual(next(i["count"] for i in items if i["key"] == "drafts"), 2)
        self.client.post(f"/drafts/{stay_draft['id']}/confirm/")
        self.assertEqual(Stay.objects.get().title, "Hotel Lx")
        self.assertEqual(Change.objects.get().channel, "web")
        self.client.post(f"/drafts/{flight['id']}/discard/")
        self.assertFalse(Event.objects.exists())
        self.assertEqual(props(self.client, "/drafts/")["drafts"], [])
        other = make_user("eve")
        self.client.force_login(other)
        self.assertEqual(self.client.post(f"/drafts/{stay_draft['id']}/confirm/").status_code, 404)
        json.dumps(stay_draft)

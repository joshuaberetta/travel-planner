"""Write tools (C4): dry runs, external references, the audit log, undo."""

import json
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from travel import mcp, services
from travel.models import Change, Event, Stay, Visibility

from .factories import make_contact, make_place, make_stay, make_user, share

CH = "mcp:Claude"


class WriteToolTests(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.eve = make_user("eve")
        self.lisbon = make_place("Lisbon", 38.72, -9.14, "PT")
        d = timezone.localdate() + timedelta(days=20)
        self.d = d
        self.dates = {"start": d.isoformat(), "end": (d + timedelta(days=3)).isoformat()}

    def call(self, name, scopes=("read", "write"), user=None, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            user or self.josh,
            set(scopes),
            CH,
        )
        return reply.get("error") or reply["result"]

    def ok(self, name, **arguments):
        result = self.call(name, **arguments)
        self.assertNotIn("code", result, result)
        self.assertFalse(result.get("isError"), result)
        return result["structuredContent"]

    def test_write_tools_need_write_scope(self):
        reply = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, self.josh, {"read"})
        names = {t["name"] for t in reply["result"]["tools"]}
        self.assertNotIn("plan_stay", names)
        self.assertEqual(self.call("plan_stay", scopes=("read",), place="Lisbon")["code"], -32602)
        reply = mcp.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, self.josh, {"read", "write"}
        )
        tools = {t["name"]: t for t in reply["result"]["tools"]}
        self.assertTrue(tools["delete_item"]["annotations"]["destructiveHint"])
        self.assertFalse(tools["plan_stay"]["annotations"]["readOnlyHint"])

    def test_plan_stay_dry_run_then_save(self):
        preview = self.ok(
            "plan_stay", place="Lisbon", title="Web Summit", dry_run=True, **self.dates
        )
        self.assertEqual((preview["action"], preview["id"]), ("create", None))
        self.assertEqual(preview["item"]["title"], "Web Summit")
        self.assertEqual(preview["item"]["visibility"], "private")
        self.assertFalse(Stay.objects.exists())
        self.assertFalse(Change.objects.exists())

        saved = self.ok("plan_stay", place="Lisbon", title="Web Summit", **self.dates)
        stay = Stay.objects.get()
        self.assertEqual(
            (saved["id"], stay.place, stay.person), (stay.pk, self.lisbon, self.josh.person)
        )
        change = Change.objects.get()
        self.assertEqual((change.channel, change.action, change.kind), (CH, "create", "stay"))
        self.assertEqual(saved["change_id"], change.pk)

    def test_external_ref_makes_it_idempotent(self):
        args = {"place": "Lisbon", "title": "Hotel", "external_ref": "BK-123", **self.dates}
        first = self.ok("plan_stay", **args)
        again = self.ok("plan_stay", **args)
        self.assertEqual(Stay.objects.count(), 1)
        self.assertEqual((again["action"], again["matched_external_ref"]), ("unchanged", True))
        moved = self.ok(
            "plan_stay", external_ref="BK-123", end=(self.d + timedelta(days=5)).isoformat()
        )
        self.assertEqual(moved["id"], first["id"])
        self.assertEqual(moved["action"], "update")
        self.assertEqual(list(moved["changes"]), ["end_date"])
        self.assertEqual(Stay.objects.get().external_ref, "BK-123")
        # The same reference from someone else is their own, separate stay.
        self.ok("plan_stay", user=self.eve, **args)
        self.assertEqual(Stay.objects.count(), 2)

    def test_validation_errors_name_the_argument(self):
        result = self.call("plan_stay", place="Lisbon", start="2027-05-10", end="2027-05-01")
        self.assertTrue(result["isError"])
        fields = json.loads(result["content"][0]["text"])["fields"]
        self.assertIn("end", fields)
        result = self.call("plan_stay", place="Lisbon", visibility="everyone", **self.dates)
        self.assertIn("visibility", json.loads(result["content"][0]["text"])["fields"])
        self.assertEqual(self.call("plan_stay", place="Lisbon")["code"], -32602)
        # Not someone else's person.
        r = self.call("plan_stay", place="Lisbon", person_id=self.eve.person.pk, **self.dates)
        self.assertEqual(r["code"], -32602)

    def test_plan_for_a_contact(self):
        mum = make_contact(self.josh, "Mum")
        saved = self.ok("plan_stay", place="Lisbon", person_id=mum.pk, **self.dates)
        self.assertEqual(Stay.objects.get(pk=saved["id"]).person, mum)

    def test_add_event_in_a_stay(self):
        stay = make_stay(
            self.josh.person, self.lisbon, start=self.d, end=self.d + timedelta(days=3)
        )
        saved = self.ok("add_event", stay_id=stay.pk, title="Keynote", start=self.dates["start"])
        event = Event.objects.get(pk=saved["id"])
        self.assertEqual(
            (event.stay, event.end_date, event.person), (stay, self.d, self.josh.person)
        )
        theirs = make_stay(self.eve.person, self.lisbon)
        r = self.call("add_event", stay_id=theirs.pk, title="Crash", start=self.dates["start"])
        self.assertEqual(r["code"], -32602)

    def test_update_keeps_other_fields(self):
        stay = make_stay(self.josh.person, self.lisbon, title="Forum", notes="badge")
        updated = self.ok("update_item", id=stay.pk, status="tentative", dry_run=True)
        self.assertEqual(updated["changes"], {"status": ["confirmed", "tentative"]})
        stay.refresh_from_db()
        self.assertEqual(stay.status, "confirmed")
        self.ok("update_item", id=stay.pk, status="tentative", visibility="friends")
        stay.refresh_from_db()
        self.assertEqual(
            (stay.status, stay.visibility, stay.notes, stay.title),
            ("tentative", "friends", "badge", "Forum"),
        )
        self.assertEqual(self.call("update_item", id=stay.pk)["code"], -32602)

    def test_cannot_touch_what_you_only_see(self):
        theirs = make_stay(self.eve.person, self.lisbon, visibility=Visibility.FRIENDS)
        share(self.eve, self.josh, "details")
        self.assertEqual(self.call("update_item", id=theirs.pk, title="x")["code"], -32602)
        self.assertEqual(self.call("delete_item", id=theirs.pk)["code"], -32602)
        self.assertTrue(Stay.objects.filter(pk=theirs.pk).exists())

    def test_delete_dry_run_delete_and_undo(self):
        stay = make_stay(self.josh.person, self.lisbon, title="Forum", external_ref="R1")
        stay.companions.add(make_contact(self.josh, "Ana"))
        Event.objects.create(
            person=self.josh.person,
            stay=stay,
            title="Talk",
            start_date=stay.start_date,
            end_date=stay.start_date,
        )
        preview = self.ok("delete_item", id=stay.pk, dry_run=True)
        self.assertEqual(preview["events_deleted_too"], 1)
        self.assertTrue(Stay.objects.filter(pk=stay.pk).exists())

        self.ok("delete_item", id=stay.pk)
        self.assertFalse(Stay.objects.exists())
        self.assertFalse(Event.objects.exists())

        undone = self.ok("undo_last_change")
        self.assertEqual(undone["undone"], "delete")
        back = Stay.objects.get()
        self.assertEqual((back.title, back.external_ref), ("Forum", "R1"))
        self.assertEqual([c.name for c in back.companions.all()], ["Ana"])
        self.assertEqual([e.title for e in back.events.all()], ["Talk"])
        self.assertEqual(
            self.call("undo_last_change", change_id=undone["change"]["id"])["code"], -32602
        )

    def test_undo_update_and_create(self):
        saved = self.ok("plan_stay", place="Lisbon", title="Forum", **self.dates)
        self.ok("update_item", id=saved["id"], title="Summit")
        self.ok("undo_last_change")
        self.assertEqual(Stay.objects.get().title, "Forum")
        # The undo itself was logged; the create can now be undone too.
        create = Change.objects.filter(action="create").get()
        self.ok("undo_last_change", change_id=create.pk)
        self.assertFalse(Stay.objects.exists())

    def test_undo_twice_walks_back(self):
        saved = self.ok("plan_stay", place="Lisbon", title="Forum", **self.dates)
        self.ok("update_item", id=saved["id"], title="Summit")
        self.assertEqual(self.ok("undo_last_change")["undone"], "update")
        self.assertEqual(self.ok("undo_last_change")["undone"], "create")
        self.assertFalse(Stay.objects.exists())
        self.assertEqual(self.call("undo_last_change")["code"], -32602)

    def test_only_latest_change_can_be_undone(self):
        saved = self.ok("plan_stay", place="Lisbon", title="Forum", **self.dates)
        first = Change.objects.get()
        self.ok("update_item", id=saved["id"], title="Summit")
        result = self.call("undo_last_change", change_id=first.pk)
        self.assertTrue(result["isError"])
        self.assertIn("changed again", result["content"][0]["text"])

    def test_web_changes_are_logged_too(self):
        self.client.force_login(self.josh)
        stay = make_stay(self.josh.person, self.lisbon, title="Forum")
        data = services.snapshot(stay)
        data.update(title="Forum 2", start_date=data["start_date"], end_date=data["end_date"])
        data["companions"] = []
        self.client.post(
            f"/stays/{stay.code}/edit/", {k: v for k, v in data.items() if v is not None}
        )
        change = Change.objects.get()
        self.assertEqual((change.channel, change.action), ("web", "update"))
        self.assertEqual(
            services.diff(change.before, change.after), {"title": ["Forum", "Forum 2"]}
        )
        changes = self.ok("list_changes")["changes"]
        self.assertEqual(changes[0]["channel"], "web")
        # Nothing to undo through the connector by default: it was a web change.
        self.assertEqual(self.call("undo_last_change")["code"], -32602)

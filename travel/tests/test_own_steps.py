"""The user's own steps before a trip: theirs alone, dated, on a trip or stay."""

from datetime import date

from django.core import mail
from django.test import TestCase
from django.urls import reverse

from travel import agent, findings, mcp, notifications
from travel.models import Finding, Trip

from . import pages
from .factories import follow, make_stay, make_user


class Base(TestCase):
    def setUp(self):
        self.alex, self.robin = make_user("alex"), make_user("robin")
        follow(self.robin, self.alex, level="full")
        self.trip = Trip.objects.create(owner=self.alex, title="Lisbon in spring")
        self.stay = make_stay(
            self.alex.person, start=date(2027, 4, 1), end=date(2027, 4, 9), visibility="friends"
        )
        self.client.force_login(self.alex)

    def call(self, name, user=None, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            user or self.alex,
            {"read", "write"},
        )
        result = reply["result"]
        return {"error": result} if result.get("isError") else result["structuredContent"]


class WebTests(Base):
    def add(self, **data):
        data = {"title": "Book the flight", "due": "2027-01-14", "where": "", "detail": "", **data}
        return self.client.post(reverse("travel:todo_new"), data)

    def test_added_steps_show_apart_soonest_first_with_overdue_marked(self):
        self.add(title="Later", due="2027-02-01")
        self.add(title="No day", due="")
        self.add(title="Late already", due="2026-12-01")
        page = pages.props(self.client, reverse("travel:todo"))
        self.assertEqual([f["title"] for f in page["own"]], ["Late already", "Later", "No day"])
        self.assertEqual([f["overdue"] for f in page["own"]], [True, False, False])
        self.assertTrue(all(f["own"] for f in page["own"]))
        others = [f["title"] for g in page["groups"] for f in g["items"]]
        self.assertFalse({"Later", "No day", "Late already"} & set(others))

    def test_a_step_on_a_trip_shows_on_the_trip(self):
        self.add(where=f"trip:{self.trip.pk}", detail="Window seat")
        page = pages.props(self.client, reverse("travel:trip_detail", args=[self.trip.code]))
        self.assertEqual([s["title"] for s in page["steps"]], ["Book the flight"])
        self.assertEqual(page["steps"][0]["detail"], "Window seat")

    def test_a_step_on_a_stay_shows_on_the_stay_to_its_owner_only(self):
        self.add(where=f"stay:{self.stay.pk}")
        address = reverse("travel:stay_detail", args=[self.stay.code])
        self.assertEqual(len(pages.props(self.client, address)["findings"]), 1)
        self.client.force_login(self.robin)
        self.assertEqual(pages.props(self.client, address)["findings"], [])
        self.assertEqual(pages.props(self.client, reverse("travel:todo"))["own"], [])

    def test_edit_done_reopen_and_delete(self):
        self.add()
        step = Finding.objects.get()
        self.client.post(
            reverse("travel:todo_edit", args=[step.pk]),
            {"title": "Book the train", "due": "2027-01-20", "where": "", "detail": ""},
        )
        step.refresh_from_db()
        self.assertEqual((step.title, step.due), ("Book the train", date(2027, 1, 20)))
        self.client.post(reverse("travel:finding_action", args=[step.pk, "done"]))
        self.assertEqual(pages.props(self.client, reverse("travel:todo"))["own"], [])
        self.client.post(reverse("travel:finding_action", args=[step.pk, "reopen"]))
        self.assertEqual(len(pages.props(self.client, reverse("travel:todo"))["own"]), 1)
        self.client.post(reverse("travel:todo_delete", args=[step.pk]))
        self.assertFalse(Finding.objects.filter(pk=step.pk).exists())

    def test_nobody_else_can_open_change_or_delete_it(self):
        self.add()
        step = Finding.objects.get()
        self.client.force_login(self.robin)
        self.assertEqual(
            self.client.get(reverse("travel:todo_edit", args=[step.pk])).status_code, 404
        )
        self.assertEqual(
            self.client.post(reverse("travel:todo_delete", args=[step.pk])).status_code, 404
        )
        self.assertTrue(Finding.objects.filter(pk=step.pk).exists())

    def test_a_title_is_needed_and_another_persons_trip_is_refused(self):
        self.assertEqual(self.add(title="").status_code, 422)
        theirs = Trip.objects.create(owner=self.robin, title="Theirs")
        self.assertEqual(self.add(where=f"trip:{theirs.pk}").status_code, 422)
        self.assertFalse(Finding.objects.exists())

    def test_a_calculated_item_cannot_be_edited_or_deleted_as_a_step(self):
        other, _new = findings.save(
            self.alex, "rules:x", source=Finding.Source.RULES, title="Passport runs out"
        )
        self.assertEqual(
            self.client.get(reverse("travel:todo_edit", args=[other.pk])).status_code, 404
        )
        self.client.post(reverse("travel:todo_delete", args=[other.pk]))
        self.assertTrue(Finding.objects.filter(pk=other.pk).exists())


class QuietTests(Base):
    def test_no_email_and_nothing_given_to_the_research_agent(self):
        findings.save_own(self.alex, title="Book the flight", detail="Private thing")
        self.assertEqual(notifications.send_findings(self.alex, digest=False), 0)
        self.assertEqual(mail.outbox, [])
        prompt = agent.build_prompt(self.alex, [self.stay], [], date(2026, 12, 25))
        self.assertNotIn("Book the flight", prompt)
        self.assertNotIn("Private thing", prompt)


class ConnectorTests(Base):
    def test_add_change_list_and_delete(self):
        far = Trip.objects.create(owner=self.alex, title="Far ahead")
        saved = self.call(
            "save_finding",
            own_step=True,
            title="Book the flight",
            due="2027-01-14",
            trip_id=far.code,
            detail="Aisle",
        )["saved"]
        self.assertEqual(
            (saved["own_step"], saved["trip_id"], saved["source"]), (True, far.pk, "user")
        )
        changed = self.call("save_finding", id=saved["id"], due="2027-01-20")["saved"]
        self.assertEqual(
            (changed["title"], changed["due"], changed["detail"]),
            ("Book the flight", "2027-01-20", "Aisle"),
        )
        listed = [f for f in self.call("list_todo")["findings"] if f["own_step"]]
        self.assertEqual([f["id"] for f in listed], [saved["id"]])
        theirs = self.call("list_todo", user=self.robin)["findings"]
        self.assertFalse([f for f in theirs if f["own_step"]])
        self.call("close_todo", id=saved["id"], action="done")
        self.call("close_todo", id=saved["id"], action="reopen")
        self.assertIn("deleted", self.call("close_todo", id=saved["id"], action="delete"))
        self.assertFalse(Finding.objects.filter(source="user").exists())

    def test_only_own_steps_can_be_deleted_and_only_ones_own(self):
        other, _new = findings.save(
            self.alex, "rules:x", source=Finding.Source.RULES, title="Passport runs out"
        )
        self.assertIn("error", self.call("close_todo", id=other.pk, action="delete"))
        step = findings.save_own(self.alex, title="Mine")
        self.assertIn(
            "error", self.call("close_todo", user=self.robin, id=step.pk, action="delete")
        )
        self.assertIn("error", self.call("save_finding", user=self.robin, id=step.pk, title="x"))
        theirs = Trip.objects.create(owner=self.robin, title="Theirs")
        self.assertIn(
            "error", self.call("save_finding", own_step=True, title="x", trip_id=theirs.code)
        )
        self.assertEqual(Finding.objects.count(), 2)

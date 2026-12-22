"""The connector for group trips, undecided plans and travel history: what an
assistant can change, and that it is held to the same rules as the web app."""


from django.core import mail
from django.test import TestCase

from travel import decide, group, history, mcp
from travel.models_decide import Decision
from travel.models_group import TripMember

from .factories import follow, make_group_trip, make_place, make_stop, make_user


class Base(TestCase):
    def setUp(self):
        self.maya, self.ines, self.vera = make_user("maya"), make_user("ines"), make_user("vera")
        self.sam = make_user("sam")
        self.trip = make_group_trip(self.maya, members=[self.ines], viewers=[self.vera])
        self.fes = make_place("Fes", 34.03, -5.0, "MA")

    def call(self, user, name, scopes=("read", "write"), **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            user,
            set(scopes),
        )
        if "error" in reply:
            return reply["error"]
        result = reply["result"]
        if result.get("isError"):
            return {"error": result}
        return result["structuredContent"]

    def failed(self, reply) -> bool:
        return bool(reply.get("code") or reply.get("error") or reply.get("errors"))


class GroupToolTests(Base):
    def test_a_member_adds_to_the_route_tasks_ideas_and_feed(self):
        code = self.trip.code
        stop = self.call(
            self.ines,
            "add_group_stop",
            code=code,
            place="Fes",
            start_date="2027-03-10",
            end_date="2027-03-13",
        )
        self.assertEqual(stop["saved"], "stop")
        task = self.call(
            self.ines,
            "save_group_task",
            code=code,
            title="Book the riad",
            assignee="maya",
            due="2027-02-01",
        )
        self.call(self.ines, "save_group_task", code=code, task_id=task["id"], done=True)
        idea = self.call(self.ines, "save_group_idea", code=code, title="A night in the desert")
        self.call(self.maya, "save_group_idea", code=code, idea_id=idea["id"], vote=True)
        said = self.call(self.ines, "post_group_message", code=code, text="Booked my flight")
        self.call(self.maya, "post_group_message", code=code, text="Nice", reply_to=said["id"])
        trip = self.call(self.maya, "get_group_trip", scopes=("read",), code=code)
        self.assertEqual([s["place"] for s in trip["route"]][-1:], [str(self.fes)])
        self.assertEqual(trip["route"][-1]["id"], stop["id"])
        mine = next(t for t in trip["tasks"] if t["id"] == task["id"])
        self.assertEqual(
            (mine["assignee"], mine["done"], mine["due"]), ("maya", True, "2027-02-01")
        )
        self.assertEqual(next(i for i in trip["ideas"] if i["id"] == idea["id"])["votes"], 2)
        texts = [m["text"] for m in trip["recent_feed"]]
        self.assertIn("Booked my flight", texts)

    def test_roles_hold(self):
        code = self.trip.code
        for name, args in [
            ("add_group_stop", {"place": "Fes"}),
            ("save_group_task", {"title": "x"}),
            ("save_group_idea", {"title": "x"}),
            ("post_group_message", {"text": "x"}),
        ]:
            self.assertTrue(self.failed(self.call(self.vera, name, code=code, **args)), name)
            self.assertTrue(self.failed(self.call(self.sam, name, code=code, **args)), name)
        self.assertTrue(
            self.failed(
                self.call(self.ines, "invite_to_group_trip", code=code, email="a@example.com")
            )
        )
        self.assertEqual(
            self.trip.stops.count() + self.trip.tasks.count() + self.trip.ideas.count(), 0
        )
        # Writing needs the write scope.
        self.assertTrue(
            self.failed(
                self.call(self.ines, "post_group_message", scopes=("read",), code=code, text="x")
            )
        )

    def test_dry_run_changes_and_sends_nothing(self):
        code = self.trip.code
        out = self.call(
            self.maya, "invite_to_group_trip", code=code, email="new@example.com", dry_run=True
        )
        self.assertTrue(out["dry_run"])
        self.call(self.maya, "post_group_message", code=code, text="hello", dry_run=True)
        self.assertEqual(mail.outbox, [])
        self.assertFalse(TripMember.objects.filter(email="new@example.com").exists())
        self.assertFalse(self.trip.messages.filter(body="hello").exists())

    def test_inviting_and_answering(self):
        code = self.trip.code
        follow(self.maya, self.sam)
        follow(self.sam, self.maya)
        self.call(self.maya, "invite_to_group_trip", code=code, username="sam", role="viewer")
        listed = self.call(self.sam, "list_group_trips", scopes=("read",))
        self.assertEqual([i["code"] for i in listed["invitations"]], [code])
        self.assertEqual(
            self.call(self.sam, "answer_group_invitation", code=code, accept=True)["saved"],
            "joined",
        )
        self.assertEqual(group.role(self.sam, group.get_trip(self.sam, code)), "viewer")
        self.call(self.maya, "invite_to_group_trip", code=code, email="new@example.com")
        self.assertIn("new@example.com", mail.outbox[-1].to)

    def test_joining_a_stop(self):
        stop = make_stop(self.trip, self.fes)
        self.call(self.ines, "join_group_stop", code=self.trip.code, stop_id=stop.pk, going=False)
        self.assertEqual({m.user for m in group.going(stop)}, {self.maya})
        out = self.call(
            self.ines, "join_group_stop", code=self.trip.code, stop_id=stop.pk, add_to_my_plan=True
        )
        self.assertEqual(out["saved"], "going")
        self.assertTrue(self.ines.person.stays.filter(trip_stop=stop).exists())


class DecideToolTests(Base):
    def test_start_a_decision_set_what_matters_and_manage_options(self):
        self.call(self.maya, "save_priority", label="Walkable", weight="must")
        made = self.call(
            self.maya,
            "save_decision",
            title="August: where?",
            start_date="2027-08-04",
            end_date="2027-08-30",
        )
        code = made["decision"]["code"]
        decision = Decision.objects.get(code=code, owner=self.maya)
        self.assertEqual([p.label for p in decide.priorities_of(decision)], ["Walkable"])
        self.call(self.maya, "save_decision", decision=code, budget=2000, budget_currency="EUR")
        decision.refresh_from_db()
        self.assertEqual((decision.title, int(decision.budget)), ("August: where?", 2000))
        self.call(self.maya, "save_priority", decision=code, label="Hiking", weight="nice")
        self.call(self.maya, "save_priority", decision=code, label="walkable", weight="important")
        self.call(self.maya, "save_priority", decision=code, label="Hiking", remove=True)
        self.assertEqual(
            [(p.label, p.weight) for p in decide.priorities_of(decision)],
            [("Walkable", "important")],
        )
        option = self.call(
            self.maya,
            "add_option",
            decision=code,
            title="Morocco",
            stops=[{"place": "Fes", "nights": 5}],
        )
        oid = option["option"]["id"]
        copy = self.call(
            self.maya,
            "update_option",
            decision=code,
            option_id=oid,
            action="copy",
            title="Morocco, longer",
        )
        self.call(
            self.maya,
            "update_option",
            decision=code,
            option_id=oid,
            action="set_aside",
            reason="Too hot",
        )
        got = self.call(self.maya, "get_decision", scopes=("read",), decision=code)
        states = {o["title"]: o["status"] for o in got["options"]}
        self.assertEqual(states["Morocco"], "aside")
        self.assertIn("Morocco, longer", states)
        self.call(
            self.maya, "update_option", decision=code, option_id=copy["copy"]["id"], action="delete"
        )
        self.assertEqual(decision.options.count(), 1)
        # Nobody else's.
        self.assertTrue(
            self.failed(self.call(self.ines, "save_decision", decision=code, title="Mine now"))
        )
        self.assertTrue(
            self.failed(
                self.call(self.ines, "update_option", decision=code, option_id=oid, action="delete")
            )
        )

    def test_dry_run_and_bad_input(self):
        out = self.call(
            self.maya,
            "save_decision",
            title="Q",
            start_date="2027-08-04",
            end_date="2027-08-30",
            dry_run=True,
        )
        self.assertTrue(out["dry_run"])
        self.assertFalse(Decision.objects.exists())
        self.assertTrue(
            self.failed(
                self.call(
                    self.maya,
                    "save_decision",
                    title="Q",
                    start_date="2027-08-30",
                    end_date="2027-08-04",
                )
            )
        )
        self.assertTrue(
            self.failed(self.call(self.maya, "save_priority", label="x", weight="huge"))
        )


class HistoryToolTests(Base):
    def test_add_read_and_remove(self):
        out = self.call(
            self.maya, "add_visited", countries=["Portugal", "za", "USA"], cities=["Fes"]
        )
        self.assertEqual(out["countries"], ["Portugal", "South Africa", "United States"])
        self.assertEqual(out["numbers"]["countries"], 4)  # and Morocco, from the city
        self.call(
            self.maya,
            "add_visited",
            countries=["Portugal"],
            status="lived",
            first_year=2019,
            note="Lisbon",
        )
        got = self.call(self.maya, "get_travel_history", scopes=("read",))
        pt = next(c for c in got["countries"] if c["code"] == "PT")
        self.assertEqual((pt["status"], pt["first_year"], pt["note"]), ("lived", 2019, "Lisbon"))
        self.assertEqual(
            self.call(self.maya, "remove_visited", country="USA")["removed"], "United States"
        )
        self.assertTrue(
            self.failed(self.call(self.maya, "remove_visited", country="Morocco"))
        )  # from the city
        self.call(self.maya, "remove_visited", city="fes")
        self.assertEqual(history.codes_of(self.maya), {"PT", "ZA"})
        self.assertTrue(self.failed(self.call(self.maya, "add_visited", countries=["Narnia"])))
        self.call(self.maya, "add_visited", countries=["Japan"], dry_run=True)
        self.assertNotIn("JP", history.codes_of(self.maya))
        self.assertTrue(
            self.failed(self.call(self.maya, "add_visited", scopes=("read",), countries=["Japan"]))
        )

    def test_compare_only_with_someone_who_shares(self):
        history.set_countries(self.maya, ["PT", "JP"])
        history.set_countries(self.ines, ["JP", "PE"])
        follow(self.maya, self.ines)
        self.assertTrue(
            self.failed(
                self.call(self.maya, "compare_travel_history", scopes=("read",), username="ines")
            )
        )
        history.set_sharing(self.ines, True)
        out = self.call(self.maya, "compare_travel_history", scopes=("read",), username="ines")
        self.assertEqual((out["both"], out["only_them"]), (["Japan"], ["Peru"]))
        friends = self.call(self.maya, "get_travel_history", scopes=("read",))["friends"]
        self.assertEqual([f["username"] for f in friends], ["ines"])
        self.assertTrue(
            self.failed(
                self.call(self.ines, "compare_travel_history", scopes=("read",), username="maya")
            )
        )

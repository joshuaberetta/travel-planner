"""The assistant in a group trip's feed (travel/group_assistant.py), with the
model scripted."""

import json
from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from travel import group, group_assistant
from travel.models import AgentAllowance, AgentRun, TripAsk, TripProposal
from travel.models_group import TripIdea, TripMember, TripMessage, TripStop, TripTask

from . import pages
from .factories import make_group_trip, make_place, make_stop, make_user
from .test_assistant import Script, reply, text, use


@override_settings(AGENT_ENABLED=True)
class Base(TestCase):
    def setUp(self):
        self.ann, self.bob, self.cy = make_user("ann"), make_user("bob"), make_user("cy")
        self.dee = make_user("dee")
        self.trip = make_group_trip(self.ann, members=[self.bob, self.cy], viewers=[self.dee])
        self.fes = make_stop(self.trip, make_place("Fes", 34.0, -5.0, "MA"), added_by=self.ann)
        TripMember.objects.filter(trip=self.trip, user__in=[self.ann, self.bob]).update(
            assistant_ok=True
        )
        group._forget(self.trip)

    def call(self, words, *replies, user=None):
        """Post a message that calls the assistant, and answer it in this thread."""
        user = user or self.bob
        script = Script(*replies)
        message = group.post(user, self.trip, words)
        with (
            mock.patch("travel.agent._client", return_value=script),
            mock.patch("travel.group_assistant.launch", side_effect=group_assistant.answer),
        ):
            asked = group_assistant.ask(user, self.trip, message)
        asked.refresh_from_db()
        return asked, script

    def refused(self, user=None):
        with self.assertRaises(group.GroupError) as raised:
            self.call("@Vee hello", reply(text("x")), user=user)
        return str(raised.exception)


class AnswerTests(Base):
    def test_it_answers_in_the_feed_as_a_reply_paid_by_the_organiser(self):
        asked, script = self.call(
            "@Vee who still needs a bed in Fes?",
            reply(use("read_trip", {}), stop="tool_use"),
            reply(text("Nobody has shared a bed for Fes yet.")),
        )
        self.assertEqual(asked.status, "done")
        answer = asked.reply
        self.assertEqual((answer.kind, answer.author, answer.parent), ("bot", None, asked.message))
        self.assertEqual(answer.body, "Nobody has shared a bed for Fes yet.")
        run = AgentRun.objects.get()
        self.assertEqual((run.user, run.purpose), (self.ann, "group"))
        self.assertGreater(run.cost_usd, 0)
        seen = json.loads(script.sent[1]["messages"][2]["content"][0]["content"])
        self.assertEqual(seen["route"][0]["place"], str(self.fes.place))
        self.assertNotIn("recent_feed", seen)
        self.assertEqual({t["name"] for t in script.sent[0]["tools"]}, {
            "read_trip", "add_task", "add_idea", "propose", "place_brief", "get_season_notes",
        })  # fmt: skip

    def test_it_is_called_by_name_only(self):
        for words in ("@Vee hi", "hey @vee, hi", "(@VEE)"):
            self.assertTrue(group_assistant.called(words))
        for words in ("vee is nice", "mail me at x@vee.com", "@veex", "@vagemo hi"):
            self.assertFalse(group_assistant.called(words))

    def test_only_agreeing_members_words_are_sent(self):
        group.post(self.ann, self.trip, "Ann: riad or hotel?")
        group.post(self.cy, self.trip, "Cy: my card number is secret")
        group.post(self.bob, self.trip, "Bob: riad")
        _asked, script = self.call("@Vee sum up", reply(text("Riad.")))
        lead, feed, question = script.sent[0]["messages"][0]["content"]
        self.assertIn("bob", lead["text"].lower())
        said = [m["text"] for m in json.loads(feed["text"])]
        self.assertEqual(said, ["Ann: riad or hotel?", "Bob: riad"])
        self.assertEqual(question["text"], "@Vee sum up")
        self.assertNotIn("secret", json.dumps(script.sent))

    def test_a_failure_says_so_in_the_feed(self):
        asked, _s = self.call("@Vee hi", RuntimeError("boom"))
        self.assertEqual(asked.status, "failed")
        self.assertIn("went wrong", asked.reply.body)


class ChangeTests(Base):
    def test_tasks_and_ideas_are_added_at_once_and_can_be_undone(self):
        asked, _s = self.call(
            "@Vee add a task to book the car for ann, and an idea: hammam",
            reply(
                use("add_task", {"title": "Book the car", "assignee": "ann"}, "a"),
                use("add_idea", {"title": "Hammam"}, "b"),
                stop="tool_use",
            ),
            reply(text("Added both.")),
        )
        task = TripTask.objects.get()
        self.assertEqual(
            (task.title, task.assignee, task.created_by), ("Book the car", self.ann, self.bob)
        )
        idea = TripIdea.objects.get()
        self.assertEqual([m["label"] for m in asked.made], ["Book the car", "Hammam"])
        # The feed says who added it, and for whom.
        self.client.force_login(self.cy)
        page = reverse("travel:group_trip", args=[self.trip.code]) + "?tab=feed"
        feed = pages.props(self.client, page)["feed"]
        notes = [m for m in feed["messages"] if m["kind"] == "change"]
        self.assertEqual(
            [(m["body"], m["vee"], m["author"]) for m in notes if "Vee" in m["body"]],
            [("Vee added a task for ann: Book the car", True, None),
             ("Vee suggested: Hammam", True, None)],
        )  # fmt: skip
        with self.assertRaises(group.Denied):
            group_assistant.undo(self.cy, asked, 0)
        group_assistant.undo(self.bob, asked, 0)
        group_assistant.undo(self.ann, asked, 1)  # the organiser may too
        self.assertFalse(TripTask.objects.exists())
        idea.refresh_from_db()
        self.assertEqual(idea.status, "dropped")
        with self.assertRaises(group.GroupError):
            group_assistant.undo(self.bob, asked, 0)

    def test_a_route_change_is_only_proposed_and_made_as_whoever_approves(self):
        asked, script = self.call(
            "@Vee move Fes to the 9th and remove it too",
            reply(
                use("propose", {"action": "move_stop", "stop_id": self.fes.pk,
                                "start_date": "2027-03-09", "end_date": "2027-03-12"}, "a"),
                use("propose", {"action": "remove_stop", "stop_id": 999999}, "b"),
                stop="tool_use",
            ),
            reply(text("I proposed moving Fes.")),
        )  # fmt: skip
        self.fes.refresh_from_db()
        self.assertEqual(self.fes.start_date, date(2027, 3, 6))  # nothing changed
        proposal = TripProposal.objects.get()
        self.assertIn("Fes", proposal.summary)
        self.assertIn("9–12 Mar", proposal.summary)
        results = script.sent[1]["messages"][2]["content"]
        self.assertNotIn("is_error", results[0])
        self.assertTrue(results[1]["is_error"])
        with self.assertRaises(group.Denied):  # view-only
            group_assistant.decide(self.dee, proposal, True)
        with self.assertRaises(group.GroupError):  # bob didn't add the stop
            group_assistant.decide(self.bob, proposal, True)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, "open")
        group_assistant.decide(self.ann, proposal, True)
        self.fes.refresh_from_db()
        self.assertEqual(
            (self.fes.start_date, self.fes.end_date), (date(2027, 3, 9), date(2027, 3, 12))
        )
        proposal.refresh_from_db()
        self.assertEqual((proposal.status, proposal.decided_by), ("approved", self.ann))
        with self.assertRaises(group.GroupError):
            group_assistant.decide(self.ann, proposal, True)

    def test_declining_changes_nothing_and_each_kind_of_proposal_works(self):
        task = TripTask.objects.create(trip=self.trip, title="Visas", created_by=self.bob)
        idea = TripIdea.objects.create(
            trip=self.trip, title="Chefchaouen", place=make_place("Chefchaouen", 35.1, -5.2, "MA"),
            added_by=self.bob,
        )  # fmt: skip
        asked, _s = self.call(
            "@Vee tidy up",
            reply(
                use("propose", {"action": "remove_stop", "stop_id": self.fes.pk}, "a"),
                use("propose", {"action": "change_task", "task_id": task.pk, "assignee": "bob",
                                "done": True}, "b"),
                use("propose", {"action": "remove_task", "task_id": task.pk}, "c"),
                use("propose", {"action": "accept_idea", "idea_id": idea.pk}, "d"),
                use("propose", {"action": "change_task", "task_id": task.pk}, "e"),
                use("propose", {"action": "change_task", "task_id": task.pk,
                                "assignee": "zed"}, "f"),
                stop="tool_use",
            ),
            reply(text("Four proposals.")),
        )  # fmt: skip
        remove, change, drop, accept = asked.proposals.all()
        group_assistant.decide(self.bob, remove, False)
        self.assertTrue(TripStop.objects.filter(pk=self.fes.pk).exists())
        group_assistant.decide(self.bob, change, True)
        task.refresh_from_db()
        self.assertEqual((task.assignee, bool(task.done_at)), (self.bob, True))
        with self.assertRaises(group.GroupError):  # organiser only
            group_assistant.decide(self.bob, accept, True)
        group_assistant.decide(self.ann, accept, True)
        self.assertEqual(self.trip.stops.count(), 2)
        group_assistant.decide(self.ann, drop, True)
        self.assertFalse(TripTask.objects.exists())

    def test_a_proposal_for_something_since_removed_fails_cleanly(self):
        asked, _s = self.call(
            "@Vee drop Fes",
            reply(
                use("propose", {"action": "remove_stop", "stop_id": self.fes.pk}), stop="tool_use"
            ),
            reply(text("Proposed.")),
        )
        self.fes.delete()
        with self.assertRaises(group.GroupError):
            group_assistant.decide(self.ann, asked.proposals.get(), True)


class LimitTests(Base):
    def test_who_may_call_it(self):
        self.assertIn("agree", self.refused(self.cy))
        self.assertIn("View-only", self.refused(self.dee))
        with override_settings(AGENT_ENABLED=False):
            self.assertIn("isn't set up", self.refused())
        with override_settings(BILLING_ENABLED=True):
            self.assertIn("organiser", self.refused())
        group_assistant.set_on(self.ann, self.trip, False)
        self.assertIn("switched off", self.refused())
        with self.assertRaises(group.Denied):
            group_assistant.set_on(self.bob, self.trip, True)
        self.assertFalse(TripAsk.objects.exists())

    def test_the_organisers_budget_and_the_trips_share_of_it(self):
        with override_settings(ASSISTANT_TRIP_MONTHLY_USD=0.001):
            self.assertEqual(self.call("@Vee hi", reply(text("Hi.")))[0].status, "done")
            self.assertIn("this trip", self.refused().lower())
        AgentAllowance.objects.create(user=self.ann, monthly_budget_usd=Decimal("0"))
        self.assertIn("organiser", self.refused())

    def test_one_at_a_time_on_a_trip(self):
        message = group.post(self.bob, self.trip, "@Vee first")
        with mock.patch("travel.group_assistant.launch"):
            group_assistant.ask(self.bob, self.trip, message)
        self.assertIn("still answering", self.refused())
        self.assertTrue(group_assistant.for_page(self.bob, self.trip)["working"])


class PageTests(Base):
    def url(self):
        return reverse("travel:group_trip", args=[self.trip.code])

    def post(self, **data):
        return self.client.post(self.url(), data)

    def test_writing_its_name_in_the_feed_calls_it(self):
        self.client.force_login(self.bob)
        script = Script(
            reply(
                use("propose", {"action": "remove_stop", "stop_id": self.fes.pk}), stop="tool_use"
            ),
            reply(text("Proposed.")),
        )
        with (
            mock.patch("travel.agent._client", return_value=script),
            mock.patch("travel.group_assistant.launch", side_effect=group_assistant.answer),
        ):
            self.post(**{"do": "post", "msg-body": "@Vee drop Fes"})
        feed = pages.props(self.client, self.url() + "?tab=feed")["feed"]
        self.assertEqual(feed["assistant"], {
            "available": True, "on": True, "agreed": True, "can_switch": False, "working": False,
        })  # fmt: skip
        answer = feed["messages"][-1]["replies"][0]
        self.assertEqual(
            (answer["kind"], answer["author"], answer["body"]), ("bot", None, "Proposed.")
        )
        proposal = answer["ask"]["proposals"][0]
        self.assertTrue(proposal["can_decide"])
        self.post(do="proposal_decline", id=proposal["id"])
        self.assertEqual(TripProposal.objects.get().status, "declined")
        self.assertEqual(self.post(do="proposal_approve", id=999).status_code, 404)

    def test_someone_who_has_not_agreed_is_told_and_the_message_still_posts(self):
        self.client.force_login(self.cy)
        with mock.patch("travel.group_assistant.launch") as launch:
            self.post(**{"do": "post", "msg-body": "@Vee hi"})
            launch.assert_not_called()
            self.assertEqual(TripMessage.objects.filter(kind="message").count(), 1)
            self.post(do="assistant_agree", on="1")
            self.post(**{"do": "post", "msg-body": "@Vee hi again"})
            launch.assert_called_once()

    def test_approve_shows_only_to_those_who_may(self):
        self.call(
            "@Vee drop Fes",
            reply(
                use("propose", {"action": "remove_stop", "stop_id": self.fes.pk}), stop="tool_use"
            ),
            reply(text("Proposed.")),
        )
        proposal = TripProposal.objects.get()

        def seen(user):
            self.client.force_login(user)
            feed = pages.props(self.client, self.url() + "?tab=feed")["feed"]
            [found] = feed["messages"][-1]["replies"][0]["ask"]["proposals"]
            return found["approver"]

        self.assertEqual(seen(self.ann), "")  # organises the trip and added the stop
        self.assertEqual(seen(self.bob), "The organiser or whoever added it can approve this.")
        # Tried all the same, the change is refused and the page stays on the feed.
        answer = self.post(do="proposal_approve", id=proposal.pk)
        self.assertIn("tab=feed", answer.url)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, "open")
        proposal.action, proposal.arguments = "accept_idea", {"idea_id": 1}
        proposal.save()
        self.assertEqual(seen(self.bob), "Only the organiser can approve this.")

    def test_a_proposal_from_another_trip_cannot_be_decided_here(self):
        other = make_group_trip(self.cy, title="Other")
        asked, _s = self.call(
            "@Vee drop Fes",
            reply(
                use("propose", {"action": "remove_stop", "stop_id": self.fes.pk}), stop="tool_use"
            ),
            reply(text("Proposed.")),
        )
        self.client.force_login(self.cy)
        url = reverse("travel:group_trip", args=[other.code])
        response = self.client.post(url, {"do": "proposal_approve", "id": asked.proposals.get().pk})
        self.assertEqual(response.status_code, 404)
        self.assertTrue(TripStop.objects.filter(pk=self.fes.pk).exists())

    def test_agreeing_when_joining(self):
        eve = make_user("eve")
        invited = group.invite_link(self.ann, self.trip)
        self.client.force_login(eve)
        join = reverse("travel:group_join", args=[invited.token])
        self.assertTrue(pages.props(self.client, join)["invitation"]["assistant"])
        self.client.post(join, {"answer": "accept", "assistant_ok": "1"})
        self.assertTrue(TripMember.objects.get(trip=self.trip, user=eve).assistant_ok)

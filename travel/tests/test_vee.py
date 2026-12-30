"""Vee writes first: the app's notices as messages in the conversation."""

import json
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from travel import (
    group,
    group_assistant,
    notes,
    notifications,
    notify,
    overlaps,
    push,
    vee,
)
from travel.models import (
    AgentRun,
    AssistantTurn,
    Change,
    Finding,
    Follow,
    Profile,
    TripAsk,
    TripProposal,
    VeeNotice,
)
from travel.models_group import Block, TripMember, TripMessage

from . import pages
from .factories import follow, make_group_trip, make_stay
from .test_assistant import Base, reply, text, use
from .test_wall import mcp_call


class Vee(Base):
    def setUp(self):
        super().setUp()
        self.ann.email = "ann@example.com"
        self.ann.save()

    def wrote(self, user=None):
        turns = AssistantTurn.objects.filter(chat__user=user or self.ann, notice=True, hidden=False)
        return [t.reply for t in turns.order_by("pk")]

    def finding(self, key="visa", kind="entry", **kw):
        return Finding.objects.create(
            user=self.ann,
            key=key,
            kind=kind,
            urgency=kw.pop("urgency", "urgent"),
            source="rules",
            title=kw.pop("title", "Apply for the visa"),
            checked_at=timezone.now(),
            fingerprint="x",
            **kw,
        )

    def tell(self, words, **kw):
        return vee.write(self.ann, kw.pop("kind", "group"), words, **kw)


class KindsTests(Vee):
    """Each notice the app sends arrives once, for whom it is sent to."""

    def overlap(self):
        follow(self.ann, self.bob, level="location")
        day = self.today + timedelta(40)
        make_stay(self.ann.person, self.lisbon, day, day + timedelta(5))
        self.theirs = make_stay(
            self.bob.person,
            self.lisbon,
            day,
            day + timedelta(5),
            title="Secret title",
            visibility="friends",
        )
        overlaps.sync(self.ann)

    def test_an_overlap(self):
        self.overlap()
        notifications.send_pending(self.ann, digest=False)
        notifications.send_pending(self.ann, digest=False)
        self.assertEqual(self.wrote(), ["You'll overlap with bob in Lisbon, PT."])
        self.assertEqual(self.wrote(self.bob), [])
        turn = AssistantTurn.objects.get(notice=True)
        self.assertNotIn("Secret title", json.dumps(turn.extras))
        self.assertFalse(AgentRun.objects.exists())

    def test_an_overlap_nobody_may_see_any_more_goes_unread(self):
        self.overlap()
        notifications.send_pending(self.ann, digest=False)
        self.finding()
        notifications.send_findings(self.ann, digest=False)
        self.assertEqual(len(self.wrote()), 2)
        Follow.objects.get(follower=self.ann).delete()
        self.assertEqual(self.wrote(), ["Urgent: Apply for the visa."])
        self.assertFalse(AssistantTurn.objects.filter(reply__contains="bob").exists())

    def test_switched_off_it_does_not_arrive(self):
        self.overlap()
        self.finding()
        Profile.objects.filter(user=self.ann).update(overlap_emails="off", agent_emails="off")
        self.ann.profile.refresh_from_db()
        notifications.send_findings(self.ann, digest=False)
        self.assertFalse(notifications.wants(self.ann, "immediate"))
        Profile.objects.filter(user=self.ann).update(push_off=["overlaps"])
        notifications.send_pending(self.ann, digest=False)
        self.assertEqual(self.wrote(), [])

    def test_an_urgent_to_do(self):
        found = self.finding(due=self.today + timedelta(9))
        notifications.send_findings(self.ann, digest=False)
        notifications.send_findings(self.ann, digest=False)
        self.assertEqual(self.wrote(), ["Urgent: Apply for the visa."])
        turn = self.state()["turns"][0]
        self.assertTrue(turn["notice"])
        self.assertEqual(turn["links"][0]["url"], reverse("travel:todo_detail", args=[found.code]))
        self.assertNotIn("ref", turn["links"][0])

    def test_the_day_before(self):
        day = self.today + timedelta(1)
        stay = make_stay(self.ann.person, self.lisbon, day, day + timedelta(5))
        self.finding(kind="prep", title="Pack", stay=stay)
        self.assertTrue(notes.send_day_before(stay))
        self.assertEqual(self.wrote(), ["Tomorrow: Lisbon. 1 thing is still to do."])
        self.assertEqual(self.state()["turns"][0]["items"][0]["id"], stay.pk)

    def test_group_trips(self):
        trip = make_group_trip(self.ann, title="Fado weekend", members=[self.bob])
        group.post(self.bob, trip, "Shall we go on Friday? http://bad.example")
        group.post(self.bob, trip, "Or Saturday")
        self.assertEqual(self.wrote(), ["bob wrote in Fado weekend."])  # one a day, no words
        self.assertEqual(self.wrote(self.bob), [])
        group.post(self.bob, trip, "@ann what do you say?")
        self.assertEqual(self.wrote()[1:], ["bob mentioned you in Fado weekend."])
        # Not from a trip that is muted, nor from someone blocked.
        AssistantTurn.objects.all().delete()
        VeeNotice.objects.all().delete()
        TripMember.objects.filter(user=self.ann).update(muted=True)
        group.post(self.bob, trip, "@ann hello?")
        TripMember.objects.filter(user=self.ann).update(muted=False)
        Block.objects.create(blocker=self.ann, blocked=self.bob)
        group.post(self.bob, trip, "@ann hello?")
        self.assertEqual(self.wrote(), [])

    def test_a_proposal_goes_to_who_can_approve_it(self):
        trip = make_group_trip(self.ann, title="Fado weekend", members=[self.bob])
        message = TripMessage.objects.create(trip=trip, author=self.bob, body="Vee?")
        asked = TripAsk.objects.create(trip=trip, asker=self.bob, message=message)
        given = {"ask": asked, "arguments": {"idea_id": 1}, "summary": "Take the tram"}
        proposal = TripProposal.objects.create(action="accept_idea", **given)

        def may(user, p):
            return not group_assistant.approver(user, p)

        group.tell_of_proposals(trip, [proposal], may)
        self.assertEqual(self.wrote(), ["1 change to Fado weekend waits for a yes: Take the tram."])
        self.assertEqual(self.wrote(self.bob), [])  # only the organiser can

    def test_a_push_opens_the_thread_there(self):
        with mock.patch.object(push, "tell") as told:
            notify._tell(self.ann, "people", "bob asks you", "/people/")
        turn = AssistantTurn.objects.get(notice=True)
        self.assertEqual(told.call_args.args[3], f"/assistant/?at={turn.pk}")
        Profile.objects.filter(user=self.ann).update(vee_writes=False)
        with mock.patch.object(push, "tell") as told:
            notify._tell(self.ann, "people", "bob asks again", "/people/")
        self.assertEqual(told.call_args.args[3], "/people/")
        self.assertEqual(len(mail.outbox), 0)  # and no email of its own


class ThreadTests(Vee):
    def test_three_a_day_and_the_rest_in_the_last(self):
        for n in range(1, 6):
            self.assertTrue(self.tell(f"News {n}"))
        self.tell("Tomorrow: Lisbon", urgent=True)
        self.assertEqual(self.tell("News 2"), "")  # never twice
        self.assertEqual(
            self.wrote(),
            ["News 1.", "News 2.", "News 3.\n\nNews 4.\n\nNews 5.", "Tomorrow: Lisbon."],
        )
        self.later(hours=25)
        self.tell("News 6")
        self.assertEqual(self.wrote()[-1], "News 6.")

    def test_deleted_it_does_not_come_back(self):
        self.tell("News", once="same")
        self.client.force_login(self.ann)
        turn = AssistantTurn.objects.get(notice=True)
        self.client.post(reverse("travel:assistant_delete", args=[turn.pk]))
        self.assertEqual(self.tell("News", once="same"), "")
        self.assertEqual(self.wrote(), [])
        self.assertNotIn("News", json.dumps(list(VeeNotice.objects.values("key", "kind"))))

    def test_an_answer_to_it_knows_what_it_is_about(self):
        found = self.finding(kind="prep", title="Print the tickets")
        notifications.send_findings(self.ann, digest=False)
        turn, script = self.ask(
            "Done",
            reply(use("close_todo", {"id": found.pk, "action": "done"}, "a"), stop="tool_use"),
            reply(text("Ticked off.")),
        )
        sent = json.dumps(script.sent[0]["messages"], ensure_ascii=False)
        self.assertIn("Print the tickets", sent)
        self.assertIn(f"to-do {found.pk}", sent)
        found.refresh_from_db()
        self.assertEqual((found.state, turn.reply), ("done", "Ticked off."))
        roles = [m["role"] for m in script.sent[0]["messages"]]
        self.assertEqual(roles[:3], ["user", "assistant", "user"])

    def test_a_to_do_with_a_date_but_never_a_delete(self):
        day = (self.today + timedelta(3)).isoformat()
        given = {"title": "Look at the visa", "due": day, "kind": "entry"}
        found = self.finding()
        self.ask(
            "Remind me on Friday",
            reply(
                use("add_todo", given, "a"),
                use("close_todo", {"id": found.pk, "action": "delete"}, "b"),
                stop="tool_use",
            ),
            reply(text("It's on your list.")),
        )
        step = Finding.objects.get(title="Look at the visa")
        self.assertEqual((step.source, step.due.isoformat()), ("user", day))
        self.assertTrue(Finding.objects.filter(pk=found.pk, state="open").exists())

    def test_what_changed_since_the_last_answer_is_still_told(self):
        self.ask("Hello", reply(text("Hi.")))
        self.later(hours=0.1)
        stay = make_stay(self.ann.person, self.lisbon, self.today, self.today)
        Change.objects.create(
            user=self.ann,
            kind="stay",
            item_id=stay.pk,
            action="create",
            label="Lisbon",
            channel="web",
        )
        self.later(hours=0.1)
        self.tell("News")
        _turn, script = self.ask("And now?", reply(text("Yes.")))
        self.assertIn("Since your last answer", json.dumps(script.sent[0]["messages"]))

    def test_unread_until_it_is_on_the_screen(self):
        self.client.force_login(self.ann)
        home = reverse("travel:dashboard")
        shown = pages.page(self.client, home)
        self.assertEqual(shown["props"]["vee"]["text"], "")
        at = self.tell("News")
        shown = pages.page(self.client, home)
        self.assertEqual(shown["props"]["vee"], {"text": "News.", "url": at})
        marks = {i["key"]: i["count"] for i in shown["shared"]["nav"]["items"]}
        self.assertEqual(marks["assistant"], 1)
        self.assertEqual(self.state()["unread"], AssistantTurn.objects.get(notice=True).pk)
        self.client.post(reverse("travel:assistant_seen"))
        self.assertIsNone(self.state()["unread"])
        self.assertEqual(pages.page(self.client, home)["props"]["vee"]["text"], "")

    def test_the_setting_on_the_site_and_the_connector(self):
        self.client.force_login(self.ann)
        self.client.post(reverse("travel:vee_setting"), {"on": ""})
        self.assertEqual(self.tell("News"), "")
        shown = pages.page(self.client, reverse("travel:profile"))["props"]["vee"]
        self.assertFalse(shown["on"])
        with override_settings(MCP_ENABLED=True):
            mcp_call(self.ann, "update_settings", settings={"vee_writes": True})
        self.assertTrue(self.tell("News"))

    @override_settings(AGENT_ENABLED=False)
    def test_nothing_where_there_is_no_assistant(self):
        self.assertEqual(self.tell("News"), "")


class WithdrawnInvitationTests(Vee):
    """bob asks ann along; when one blocks the other, what Vee wrote goes."""

    def setUp(self):
        super().setUp()
        follow(self.ann, self.bob)
        self.trip = make_group_trip(self.bob, title="Porto in spring")

    def test_read_or_not_and_whoever_blocks(self):
        for a, b in ((self.ann, self.bob), (self.bob, self.ann)):
            for seen in (False, True):
                with self.subTest(blocker=a.username, seen=seen):
                    Block.objects.all().delete()
                    VeeNotice.objects.all().delete()
                    Follow.objects.all().delete()
                    follow(self.ann, self.bob)
                    group.invite_user(self.bob, self.trip, self.ann)
                    self.assertEqual(self.wrote(), ["bob invited you to plan Porto in spring."])
                    if seen:
                        vee.read(self.ann)
                    group.block(a, b)
                    self.assertEqual(self.wrote(), [])
                    self.assertFalse(vee.unread(self.ann).exists())
                    self.assertFalse(AssistantTurn.objects.filter(reply__contains="Porto").exists())
                    chat = AssistantTurn.objects.last().chat
                    self.assertNotIn("Porto", json.dumps(chat.messages))

    def test_other_news_in_the_same_message_stays(self):
        for day in range(3):
            self.tell(f"News {day}", kind="entry")
        group.invite_user(self.bob, self.trip, self.ann)
        self.tell("More news", kind="entry")
        self.assertIn("Porto", self.wrote()[-1])
        vee.read(self.ann)
        group.block(self.bob, self.ann)
        self.assertEqual(self.wrote(), ["News 0.", "News 1.", "News 2.\n\nMore news."])
        turn = AssistantTurn.objects.last()
        self.assertEqual(turn.extras["links"], [])
        self.assertNotIn("Porto", json.dumps(turn.chat.messages))

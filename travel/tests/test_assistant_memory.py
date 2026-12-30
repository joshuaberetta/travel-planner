"""What a conversation remembers of someone else's plans, and that it is gone
once they show less."""

import importlib
import json
from datetime import timedelta
from unittest import mock

from django.apps import apps

from travel import assistant, assistant_memory, following, group, services
from travel.models import AssistantChat, AssistantTurn, Audience, Event, Follow, Stay, TripMember
from travel.models_bucket import Adventure
from travel.models_decide import Decision
from travel.models_group import Block

from .factories import make_group_trip, make_stay, share
from .test_assistant import Base, reply, text, use

CANARY = "tangerine"


class MemoryTests(Base):
    """Bob shows Ann a stay whose note holds the canary word."""

    def setUp(self):
        super().setUp()
        self.follow = share(self.bob, self.ann, "full")
        self.stay = make_stay(
            self.bob.person,
            self.lisbon,
            self.today + timedelta(3),
            self.today + timedelta(9),
            visibility="friends",
            notes=f"The {CANARY} house",
        )
        found = {"kind": "stay", "id": self.stay.pk}
        _turn, script = self.ask(
            "Where is Bob?",
            reply(use("get_item", found), stop="tool_use"),
            reply(text(f"In Lisbon, at the {CANARY} house.")),
        )
        self.assertIn(CANARY, json.dumps(script.sent[1]["messages"]))

    def next_request(self, question="And the week after?"):
        turn, script = self.ask(question, reply(text("Nothing planned.")))
        return turn, json.dumps(script.sent[0]["messages"])

    def assert_forgotten(self):
        turn, sent = self.next_request()
        self.assertNotIn(CANARY, sent)
        self.assertIn("what was said before", sent)
        self.assertTrue(turn.reply.startswith("What some people share with you has changed"))
        # Said once, and what is remembered from here on starts there.
        turn, sent = self.next_request("Sure?")
        self.assertEqual(turn.reply, "Nothing planned.")
        self.assertIn("And the week after?", sent)
        # The page keeps the answers already read.
        shown = self.state()["turns"]
        self.assertIn(CANARY, shown[0]["reply"])

    def test_nothing_changed_and_the_conversation_goes_on(self):
        _turn, sent = self.next_request()
        self.assertIn(CANARY, sent)  # her last answer, as she read it
        self.assertNotIn("tool_result", sent)

    def test_a_lower_level(self):
        following.set_level(self.bob, self.follow.pk, "busy")
        self.assert_forgotten()

    def test_a_higher_level_changes_nothing(self):
        Follow.objects.filter(pk=self.follow.pk).update(level="details")
        following.set_level(self.bob, self.follow.pk, "full")
        self.assertIn(CANARY, self.next_request()[1])

    def test_a_follow_that_ended_from_either_side(self):
        for who in (self.bob, self.ann):
            with self.subTest(who=who.username):
                follow = Follow.objects.get()
                following.end(who, follow.pk)
                self.assertEqual(AssistantChat.objects.get().messages, [])
                share(self.bob, self.ann, "full")
                AssistantChat.objects.update(messages=[{"role": "user", "content": "x"}])

    def test_a_follow_that_ended(self):
        following.end(self.bob, self.follow.pk)
        self.assert_forgotten()

    def test_a_block(self):
        group.block(self.bob, self.ann)
        self.assertTrue(Block.objects.exists())
        # Nobody is told of a block, and so neither side is told of a change.
        turn, sent = self.next_request()
        self.assertNotIn(CANARY, sent)
        self.assertNotIn("some people share", sent)
        self.assertIn("is not kept", sent)
        self.assertEqual(turn.reply, "Nothing planned.")
        turn, sent = self.next_request("Sure?")
        self.assertIn("And the week after?", sent)
        self.assertNotIn("is not kept", sent)

    def test_nothing_is_said_where_nothing_was_asked_before(self):
        AssistantTurn.objects.update(notice=True)
        following.end(self.bob, self.follow.pk)
        self.assertEqual(AssistantChat.objects.get().messages, [])
        turn, sent = self.next_request()
        self.assertNotIn(CANARY, sent)
        self.assertNotIn("some people share", sent)
        self.assertEqual(turn.reply, "Nothing planned.")

    def test_a_block_by_someone_who_showed_nothing_gives_no_hint(self):
        Follow.objects.all().delete()
        AssistantChat.objects.update(
            messages=[{"role": "user", "content": CANARY}], tokens=5, cleared=None
        )
        group.block(self.bob, self.ann)
        turn, sent = self.next_request()
        self.assertIn(CANARY, sent)
        self.assertEqual(turn.reply, "Nothing planned.")

    def test_a_group_level_set_and_gone(self):
        friends = Audience.objects.create(owner=self.bob, name="Friends")
        friends.members.add(self.follow)
        self.stay.overrides.create(audience=friends, level="hidden")
        self.assert_forgotten()
        AssistantChat.objects.update(messages=[{"role": "user", "content": CANARY}])
        self.stay.overrides.get().delete()
        self.assertNotIn(CANARY, self.next_request()[1])

    def test_a_stay_set_to_only_me(self):
        services.save_stay(self.bob, {"visibility": "private"}, self.stay)
        self.assert_forgotten()

    def test_a_stay_deleted(self):
        services.delete(self.bob, self.stay)
        self.assert_forgotten()

    def test_an_event_hidden_or_deleted(self):
        event = Event.objects.create(
            person=self.bob.person, title="Show", start_date=self.today, end_date=self.today,
            visibility="friends",
        )  # fmt: skip
        services.save_event(self.bob, {"visibility": "private"}, event)
        self.assert_forgotten()
        Event.objects.filter(pk=event.pk).update(visibility="friends")
        AssistantChat.objects.update(messages=[{"role": "user", "content": CANARY}])
        services.delete(self.bob, Event.objects.get(pk=event.pk))
        self.assertNotIn(CANARY, self.next_request()[1])

    def test_a_cap_on_unconfirmed_plans(self):
        self.bob.profile.rough_level = "busy"
        self.bob.profile.save(update_fields=["rough_level"])
        self.assert_forgotten()
        # And a plan that is no longer sure, now that there is one.
        AssistantChat.objects.update(messages=[{"role": "user", "content": CANARY}])
        services.save_stay(self.bob, {"status": "idea"}, Stay.objects.get(pk=self.stay.pk))
        self.assertNotIn(CANARY, self.next_request()[1])

    def test_leaving_or_being_removed_from_a_group_trip(self):
        trip = make_group_trip(self.bob, members=[self.ann])
        group.leave(self.ann, trip)
        self.assert_forgotten()
        TripMember.objects.filter(trip=trip, user=self.ann).update(status="joined")
        AssistantChat.objects.update(messages=[{"role": "user", "content": CANARY}])
        group.remove(self.bob, trip, TripMember.objects.get(trip=trip, user=self.ann))
        self.assertNotIn(CANARY, self.next_request()[1])

    def test_a_decision_no_longer_shared(self):
        decision = Decision.objects.create(
            owner=self.bob, title="May", start_date=self.today, end_date=self.today
        )
        row = decision.shares.create(user=self.ann)
        self.assertIn(CANARY, self.next_request()[1])
        row.delete()
        self.assert_forgotten()

    def test_an_adventure_closed_to_friends(self):
        adventure = Adventure.objects.create(owner=self.bob, title="Ride", openness="friends")
        adventure.openness = "private"
        adventure.save()
        self.assert_forgotten()

    def test_an_ordinary_edit_and_other_peoples_conversations(self):
        services.save_stay(self.bob, {"title": "Sun"}, self.stay)
        kit = AssistantChat.objects.create(user=self.bob, messages=[{"role": "user"}])
        mine = make_stay(self.ann.person, self.lisbon, visibility="friends")
        services.delete(self.ann, mine)  # nobody follows her
        self.assertIn(CANARY, self.next_request()[1])
        following.end(self.bob, self.follow.pk)
        kit.refresh_from_db()
        self.assertEqual(len(kit.messages), 1)

    def test_an_answer_being_written_meanwhile_is_not_remembered(self):
        def look(*args, **kwargs):
            following.set_level(self.bob, self.follow.pk, "busy")
            return "{}", False

        with mock.patch.object(assistant, "_run_tool", side_effect=look):
            self.ask(
                "Again?",
                reply(use("get_overview", {}), stop="tool_use"),
                reply(text(f"The {CANARY} house.")),
            )
        self.assertEqual(AssistantChat.objects.get().messages, [])
        self.assert_forgotten()

    def test_conversations_from_before_are_cleaned(self):
        chat = AssistantChat.objects.get()
        rich = [
            {"role": "user", "content": [{"type": "text", "text": "Where is Bob?"}]},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "a", "name": "search"}]},
            {"role": "user", "content": [{"type": "tool_result", "content": "secret note"}]},
            {"role": "assistant", "content": [{"type": "text", "text": "In Lisbon."}]},
        ]
        words = [
            {"role": "user", "content": "Where is Bob?"},
            {"role": "assistant", "content": f"In Lisbon, at the {CANARY} house."},
        ]
        AssistantTurn.objects.create(chat=chat, asked="Failed", status="failed")
        AssistantChat.objects.update(messages=rich)
        closed = AssistantChat.objects.create(user=self.ann, closed=True)
        migration = importlib.import_module("travel.migrations.0110_plain_conversations")
        migration.keep_only_the_words(apps, None)
        chat.refresh_from_db()
        self.assertEqual(chat.messages, words)
        self.assertEqual(AssistantChat.objects.get(pk=closed.pk).messages, [])
        # The version before, still answering for a moment, may write one more.
        chat.messages = rich
        self.assertEqual(assistant_memory.remembered(chat), words)
        self.assertIn("And the week after?", self.next_request()[1])

    def test_the_one_conversation_leaves_out_what_was_forgotten_before(self):
        chat = AssistantChat.objects.get()
        old = chat.turns.get()
        chat.turns.create(asked="And now?", reply="Now.", status="done")
        chat.messages = assistant_memory.exchange("And now?", "Now.")
        chat.save()
        migration = importlib.import_module("travel.migrations.0113_one_conversation")
        migration.leave_out_what_was_forgotten(apps, None)
        old.refresh_from_db()
        self.assertTrue(old.forgotten)
        self.assertEqual(chat.turns.filter(forgotten=True).count(), 1)

    def test_a_later_stretch_and_the_search_leave_out_what_was_forgotten(self):
        self.assertTrue(assistant_memory.search(self.ann, {"words": CANARY})["found"])
        following.set_level(self.bob, self.follow.pk, "busy")
        self.assertFalse(assistant_memory.search(self.ann, {"words": CANARY})["found"])
        self.later()
        turn, sent = self.next_request()
        self.assertNotIn(CANARY, sent)
        self.assertEqual(turn.reply, "Nothing planned.")

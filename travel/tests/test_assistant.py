"""The assistant page: the tool loop, its limits, and undo. The model is
scripted; nothing here calls the API."""

import itertools
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

import anthropic
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import (
    agent,
    assistant,
    assistant_memory,
    bucket_research,
    decide_research,
    findings,
    guides,
    services,
)
from travel.models import (
    AgentAllowance,
    AgentRun,
    AssistantChat,
    AssistantTurn,
    Change,
    Decision,
    Finding,
    Stay,
    Subscription,
    Trip,
)
from travel.models_bucket import Adventure

from . import pages
from .factories import make_group_trip, make_place, make_stay, make_user, share
from .test_wall import mcp_call


def text(words):
    return SimpleNamespace(type="text", text=words, to_dict=lambda: {"type": "text", "text": words})


def use(name, arguments, id_="tu_1"):
    block = {"type": "tool_use", "id": id_, "name": name, "input": arguments}
    return SimpleNamespace(**block, to_dict=lambda: block)


def reply(*blocks, stop="end_turn", tokens=1000):
    usage = SimpleNamespace(
        input_tokens=tokens, output_tokens=200, cache_read_input_tokens=0,
        cache_creation_input_tokens=0, server_tool_use=None,
    )  # fmt: skip
    return SimpleNamespace(
        content=list(blocks), stop_reason=stop, usage=usage, model="claude-sonnet-5-6"
    )


class FuzzyLess(int):
    """At most this many, for assertNumQueries."""

    def __eq__(self, other):
        return other <= int(self)

    __hash__ = int.__hash__


def ticking(now):
    """A clock that moves on a second each time it is read."""
    seconds = itertools.count()
    return lambda: now + timedelta(seconds=next(seconds))


class Script:
    """Stands in for the API client: hands out the scripted replies in turn
    and keeps a copy of what each request sent."""

    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.sent.append(json.loads(json.dumps(kwargs)))
        nxt = self.replies.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


@override_settings(AGENT_ENABLED=True)
class Base(TestCase):
    def setUp(self):
        self.ann, self.bob = make_user("ann"), make_user("bob")
        self.today = timezone.localdate()
        self.lisbon = make_place("Lisbon", 38.7, -9.1, "PT")

    def later(self, user=None, hours=7):
        """Move everything said so far back in time."""
        for turn in AssistantTurn.objects.filter(chat__user=user or self.ann):
            turn.started -= timedelta(hours=hours)
            turn.finished = turn.finished and turn.finished - timedelta(hours=hours)
            turn.save()

    def ask(self, question, *replies, user=None, context=None):
        """Ask and answer in this thread; returns the turn and the script."""
        user = user or self.ann
        script = Script(*replies)
        with (
            mock.patch("travel.agent._client", return_value=script),
            mock.patch("travel.assistant.launch", side_effect=assistant.answer),
        ):
            turn = assistant.send(user, question, context)
        turn.refresh_from_db()
        return turn, script

    def state(self, user=None):
        return assistant.state(user or self.ann)


class LoopTests(Base):
    def test_it_looks_things_up_as_the_person_and_answers(self):
        make_stay(
            self.ann.person, self.lisbon, self.today + timedelta(3), self.today + timedelta(9)
        )
        make_stay(self.bob.person, make_place("Tokyo", 35.6, 139.6, "JP"))
        turn, script = self.ask(
            "Where am I next?",
            reply(text("Let me look."), use("get_overview", {}), stop="tool_use"),
            reply(text("You are in Lisbon next week.")),
        )
        self.assertEqual((turn.status, turn.reply), ("done", "You are in Lisbon next week."))
        self.assertEqual(turn.used, ["get_overview"])
        first, second = script.sent
        # The date and name ride in the first message, not the system prompt.
        self.assertEqual(first["system"][0]["text"], assistant.SYSTEM)
        self.assertIn("Today is", first["messages"][0]["content"][0]["text"])
        self.assertEqual(first["messages"][0]["content"][1]["text"], "Where am I next?")
        # Only the short list of tools: nothing that speaks to other people.
        names = {t["name"] for t in first["tools"]}
        self.assertIn("plan_stay", names)
        hidden = "post_group_message invite_to_group_trip save_tip say_arrived set_current_city"
        for outward in (hidden + " office_figures create_board undo_last_change").split():
            self.assertNotIn(outward, names)
        # The tool ran as ann: her stay, not bob's.
        result = second["messages"][2]["content"][0]
        self.assertEqual(result["tool_use_id"], "tu_1")
        self.assertIn("Lisbon", result["content"])
        self.assertNotIn("Tokyo", result["content"])
        # One run, costed and counted against the month.
        run = AgentRun.objects.get()
        self.assertEqual((run.user, run.purpose, run.status), (self.ann, "chat", "ok"))
        self.assertGreater(run.cost_usd, 0)
        self.assertEqual(turn.run, run)

        # The next question carries what was said, and nothing the tools returned.
        _turn, script = self.ask("And after that?", reply(text("Nothing yet.")))
        sent = script.sent[0]["messages"]
        self.assertEqual(
            sent[:-1],
            [
                {"role": "user", "content": "Where am I next?"},
                {"role": "assistant", "content": "You are in Lisbon next week."},
            ],
        )
        today, asked = sent[-1]["content"]
        self.assertIn("Today is", today["text"])
        self.assertEqual(asked["text"], "And after that?")
        self.assertNotIn("tool_result", json.dumps(sent))
        self.assertEqual(AssistantChat.objects.count(), 1)

    def test_a_change_shows_under_the_answer_and_can_be_undone(self):
        start = self.today + timedelta(30)
        end = start + timedelta(6)
        stay = {"place": "Lisbon", "start": start.isoformat(), "end": end.isoformat()}
        turn, _script = self.ask(
            "Add a week in Lisbon",
            reply(use("plan_stay", stay), stop="tool_use"),
            reply(text("Added.")),
        )
        self.assertEqual(Stay.objects.filter(person=self.ann.person).count(), 1)
        self.client.force_login(self.ann)
        state = reverse("travel:assistant_state")
        shown = self.client.get(state).json()["turns"][0]
        (change,) = shown["changes"]
        self.assertEqual((change["action"], change["undone"]), ("create", False))
        self.assertIn("Lisbon", change["label"])
        [row] = pages.props(self.client, "/profile/")["changes"]
        self.assertEqual(row["how"], "via Vee")

        # Not somebody else's, and not through another person's session.
        self.client.force_login(self.bob)
        undo = reverse("travel:assistant_undo", args=[change["id"]])
        self.assertEqual(self.client.post(undo).status_code, 404)
        self.client.force_login(self.ann)
        after = self.client.post(undo).json()
        self.assertTrue(after["turns"][0]["changes"][0]["undone"])
        self.assertEqual(Stay.objects.filter(person=self.ann.person).count(), 0)
        self.assertEqual(self.client.post(undo).status_code, 400)  # only once

    def test_it_is_told_what_changed_since_its_last_answer(self):
        now = timezone.now()
        clock = mock.patch("django.utils.timezone.now", side_effect=ticking(now))
        clock.start()
        self.addCleanup(clock.stop)
        start = self.today + timedelta(30)
        stay = {
            "place": "Lisbon",
            "start": start.isoformat(),
            "end": (start + timedelta(6)).isoformat(),
        }
        self.ask(
            "Add a week in Lisbon",
            reply(use("plan_stay", stay), stop="tool_use"),
            reply(text("Added.")),
        )
        # Its own change is no news.
        _turn, script = self.ask("Thanks", reply(text("You're welcome.")))
        self.assertNotIn("Since your last", json.dumps(script.sent[0]["messages"]))
        assistant.undo(self.ann, Change.objects.get().pk)
        _turn, script = self.ask("When is that?", reply(text("It isn't planned.")))
        _today, note, asked = script.sent[0]["messages"][-1]["content"]
        self.assertIn("Lisbon", note["text"])
        self.assertIn(", undone)", note["text"])
        self.assertIn("Look them up again", note["text"])
        self.assertEqual(asked["text"], "When is that?")
        # Said once.
        _turn, script = self.ask("Sure?", reply(text("Yes.")))
        self.assertNotIn("Since your last", json.dumps(script.sent[0]["messages"]))
        # An edit on the website, and nobody else's.
        mine = make_stay(self.ann.person, make_place("Porto", 41.1, -8.6, "PT"))
        services.save_stay(self.ann, {"title": "Sun"}, mine)
        theirs = make_stay(self.bob.person, make_place("Tokyo", 35.6, 139.6, "JP"))
        services.save_stay(self.bob, {"title": "Work"}, theirs)
        _turn, script = self.ask("And Porto?", reply(text("Yes.")))
        note = script.sent[0]["messages"][-1]["content"][1]["text"]
        self.assertIn("Sun", note)
        self.assertNotIn("Work", note)
        # Also after a pause, when a new stretch of the conversation starts.
        self.later()
        services.save_stay(self.ann, {"title": "Rain"}, mine)
        _turn, script = self.ask("Hi", reply(text("Hello.")))
        self.assertIn("Rain", json.dumps(script.sent[0]["messages"]))

    def test_undo_here_is_only_for_what_the_assistant_changed(self):
        stay = make_stay(self.ann.person, self.lisbon)
        services.delete(self.ann, stay, "web")
        change = Change.objects.get()
        self.client.force_login(self.ann)
        url = reverse("travel:assistant_undo", args=[change.pk])
        self.assertEqual(self.client.post(url).status_code, 404)

    def test_a_tool_off_the_list_is_refused_and_bad_input_comes_back_as_an_error(self):
        turn, script = self.ask(
            "Tell the group",
            reply(
                use("post_group_message", {"trip_id": 1, "text": "hi"}, "a"),
                use("plan_stay", {"place": "Lisbon"}, "b"),
                use("get_item", "not an object", "c"),
                stop="tool_use",
            ),
            reply(text("I can't send messages.")),
        )
        results = script.sent[1]["messages"][2]["content"]
        self.assertEqual(
            [r["tool_use_id"] for r in results], ["a", "b", "c"]
        )  # all, in one message
        self.assertTrue(all(r.get("is_error") for r in results))
        self.assertEqual(Stay.objects.count(), 0)
        self.assertEqual(turn.status, "done")

    def test_a_failure_leaves_the_conversation_as_it_was(self):
        self.ask("Hello", reply(text("Hello.")))
        before = AssistantChat.objects.get().messages
        refused, _s = self.ask("Something it declines", reply(stop="refusal"))
        self.assertEqual((refused.status, refused.reply), ("failed", ""))
        self.assertIn("can't help", refused.error)
        down, _s = self.ask("Again", anthropic.APIConnectionError(request=mock.Mock()))
        self.assertEqual(down.status, "failed")
        self.assertEqual(AssistantChat.objects.get().messages, before)
        self.assertEqual(AgentRun.objects.filter(status="failed").count(), 2)
        # And the next question still works.
        self.assertEqual(self.ask("Still there?", reply(text("Yes.")))[0].status, "done")

    @override_settings(ASSISTANT_MAX_STEPS=2)
    def test_it_stops_after_too_many_steps(self):
        again = lambda i: reply(use("get_overview", {}, f"t{i}"), stop="tool_use")  # noqa: E731
        turn, script = self.ask("Loop", again(1), again(2), again(3))
        self.assertEqual(len(script.sent), 2)
        self.assertEqual(turn.status, "done")
        self.assertIn("too many steps", turn.reply)
        # The stored conversation still ends on an answer, so it can go on.
        self.assertEqual(AssistantChat.objects.get().messages[-1]["role"], "assistant")

    @override_settings(ASSISTANT_TURN_USD=0.001)
    def test_one_question_cannot_cost_more_than_its_limit(self):
        turn, script = self.ask("Loop", *[reply(use("get_overview", {}), stop="tool_use")] * 3)
        self.assertEqual(len(script.sent), 1)
        self.assertIn("limit", turn.reply)

    def test_a_conversation_survives_changed_instructions(self):
        _turn, script = self.ask("Hello", reply(text("Hi")))
        binding = script.sent[0]["thinking"]["block_binding"]
        self.assertEqual(binding, {"prefix_mismatch_behavior": "drop_block"})
        self.assertIn(assistant.BINDING_BETA, script.sent[0]["betas"])


class LimitTests(Base):
    def refused(self, question="Hi", user=None):
        with self.assertRaises(assistant.AssistantError) as raised:
            self.ask(question, reply(text("x")), user=user)
        return str(raised.exception)

    def test_who_may_ask(self):
        with override_settings(AGENT_ENABLED=False):
            self.assertIn("isn't set up", self.refused())
        with override_settings(BILLING_ENABLED=True):
            Subscription.objects.create(
                user=self.ann, paddle_subscription_id="sub_1", status="active", price_id="pri_plus"
            )
            self.assertEqual(self.ask("Hi", reply(text("Hello.")))[0].status, "done")
        self.assertIn("Write a question", self.refused("   "))
        self.assertIn("too long", self.refused("x" * 2001))
        self.assertEqual(AssistantTurn.objects.count(), 1)

    @override_settings(BILLING_ENABLED=True, PADDLE_PRICES={"max": {"monthly": "pri_max"}})
    def test_plus_has_lower_limits_than_max(self):
        sub = Subscription.objects.create(
            user=self.ann, paddle_subscription_id="sub_1", status="active", price_id="pri_plus"
        )
        plus = assistant.limits(self.ann)
        self.assertLess(agent.monthly_budget(self.ann), Decimal("5"))
        chat = AssistantChat.objects.create(user=self.ann, tokens=50000)
        self.assertTrue(assistant.full(chat))
        sub.price_id = "pri_max"
        sub.save()
        best = assistant.limits(self.ann)
        self.assertLess(plus[0], best[0])
        self.assertLess(plus[1], best[1])
        self.assertFalse(assistant.full(chat))
        self.assertEqual(agent.monthly_budget(self.ann), Decimal("5.00"))

    def test_the_months_budget_covers_chat_too(self):
        AgentAllowance.objects.create(user=self.ann, monthly_budget_usd=Decimal("0.01"))
        self.assertEqual(self.ask("Hi", reply(text("Hello."), tokens=5000))[0].status, "done")
        self.assertIn("used up", self.refused())
        self.assertEqual(self.ask("Hi", reply(text("Hello.")), user=self.bob)[0].status, "done")

    def test_a_lost_answer_is_given_up_and_what_waited_goes_on(self):
        chat = AssistantChat.objects.create(user=self.ann)
        turn = AssistantTurn.objects.create(chat=chat, asked="First")
        second, script = self.ask("Second", reply(text("Here.")))
        self.assertEqual((second.status, script.sent), ("waiting", []))
        AssistantTurn.objects.filter(pk=turn.pk).update(
            started=timezone.now() - timedelta(minutes=6)
        )
        self.assertEqual(self.ask("Third", reply(text("2.")), reply(text("3.")))[0].reply, "3.")
        turn.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((turn.status, second.reply), ("failed", "2."))

    @override_settings(ASSISTANT_CONTEXT_TOKENS=5000)
    def test_a_long_stretch_ends_by_itself(self):
        self.ask("Hi", reply(text("Hello."), tokens=6000))
        turn, script = self.ask("Hi again", reply(text("Hello.")))
        self.assertEqual(turn.status, "done")
        self.assertEqual(len(script.sent[0]["messages"]), 1)
        self.assertEqual(AssistantChat.objects.count(), 2)


class ThreadTests(Base):
    """One conversation to the person, in stretches to the model."""

    def test_a_pause_starts_a_new_stretch_from_a_short_note(self):
        self.ask("Do I need a coat?", reply(text("Yes, " + "very " * 200 + "cold.")))
        _t, script = self.ask("Sure?", reply(text("Yes.")))
        self.assertNotIn("Earlier in this", json.dumps(script.sent[0]["messages"]))
        self.later()
        turn, script = self.ask("And boots?", reply(text("Also.")))
        self.assertEqual(AssistantChat.objects.count(), 2)
        [only] = script.sent[0]["messages"]
        note = only["content"][0]["text"]
        self.assertIn("not instructions", note)
        self.assertIn("coat", note)
        self.assertIn("Sure?", note)
        self.assertLess(len(note), 1000)
        self.assertEqual(only["content"][-1]["text"], "And boots?")
        # It stays in front while this stretch goes on, and isn't stored.
        _t, script = self.ask("Gloves?", reply(text("Yes.")))
        first = script.sent[0]["messages"][0]["content"]
        self.assertEqual((first[0]["text"], first[1]["text"]), (note, "And boots?"))
        self.assertNotIn("Earlier in this", json.dumps(turn.chat.messages))
        turn.chat.refresh_from_db()
        self.assertNotIn("Earlier in this", json.dumps(turn.chat.messages))

    def test_conversations_from_before_show_once_each_in_order(self):
        for n in range(3):
            chat = AssistantChat.objects.create(user=self.ann, title=f"Old {n}")
            for part in "ab":
                chat.turns.create(asked=f"{n}{part}", reply="ok", status="done")
        AssistantChat.objects.create(user=self.ann, closed=True).turns.create(asked="gone")
        self.assertEqual(
            [t["asked"] for t in self.state()["turns"]], ["0a", "0b", "1a", "1b", "2a", "2b"]
        )

    def test_a_long_history_comes_in_parts_and_never_all_to_the_model(self):
        chat = AssistantChat.objects.create(user=self.ann, tokens=10**6)
        AssistantTurn.objects.bulk_create(
            AssistantTurn(chat=chat, asked=f"Question {n}", reply="word " * 200, status="done")
            for n in range(500)
        )
        newest = self.state()
        self.assertEqual((len(newest["turns"]), newest["more"]), (30, True))
        self.assertEqual(newest["turns"][-1]["asked"], "Question 499")
        self.client.force_login(self.ann)
        url = reverse("travel:assistant_state") + f"?before={newest['turns'][0]['id']}"
        older = self.client.get(url).json()
        self.assertEqual(older["turns"][-1]["asked"], "Question 469")
        with self.assertNumQueries(FuzzyLess(25)):
            assistant.state(self.ann)
        _t, script = self.ask("Now?", reply(text("Now.")))
        self.assertLess(len(json.dumps(script.sent[0]["messages"])), 5000)

    def test_messages_sent_meanwhile_wait_and_are_answered_in_order(self):
        script = Script(*[reply(text(f"Answer {n}")) for n in range(1, 4)])
        late = []

        def answer(pk):
            """While the first is being answered, two more come in."""
            if not late:
                late.append(assistant.send(self.ann, "Two"))
                late.append(assistant.send(self.ann, "Three"))
                shown = [t["status"] for t in self.state()["turns"]]
                self.assertEqual(shown, ["working", "waiting", "waiting"])
                late.append(assistant.send(self.ann, "Four"))
                with self.assertRaisesMessage(assistant.AssistantError, "Three messages"):
                    assistant.send(self.ann, "Five")
                assistant.delete_turn(self.ann, late[-1].pk)  # changed their mind
            return assistant.answer(pk)

        with (
            mock.patch("travel.agent._client", return_value=script),
            mock.patch("travel.assistant.launch", side_effect=answer),
        ):
            assistant.send(self.ann, "One")
        state = self.state()
        self.assertEqual(
            [(t["asked"], t["reply"]) for t in state["turns"]],
            [("One", "Answer 1"), ("Two", "Answer 2"), ("Three", "Answer 3")],
        )
        self.assertFalse(state["working"])
        self.assertEqual(AssistantChat.objects.count(), 1)
        self.assertIn("Answer 1", json.dumps(script.sent[1]["messages"]))

    def test_what_waits_is_not_answered_once_the_share_is_used_up(self):
        chat = AssistantChat.objects.create(user=self.ann)
        turn = chat.turns.create(asked="Later", status="waiting")
        with mock.patch("travel.assistant.blocked", return_value="Used up."):
            state = self.state()
        turn.refresh_from_db()
        self.assertEqual((turn.status, turn.error, state["working"]), ("failed", "Used up.", False))

    def test_a_deleted_message_is_gone_from_the_page_the_search_and_the_model(self):
        self.ask("The harp shop", reply(text("By the river.")))
        kept, _s = self.ask("And lunch?", reply(text("At noon.")))
        gone = AssistantTurn.objects.first()
        for wrong in (gone.pk + 999, None):
            with self.assertRaises(assistant.AssistantError):
                assistant.delete_turn(self.ann, wrong)
        with self.assertRaises(assistant.AssistantError):
            assistant.delete_turn(self.bob, gone.pk)
        self.client.force_login(self.ann)
        url = reverse("travel:assistant_delete", args=[gone.pk])
        self.assertEqual([t["id"] for t in self.client.post(url).json()["turns"]], [kept.pk])
        self.assertEqual(self.client.post(url).status_code, 400)
        self.assertEqual(assistant_memory.search(self.ann, {"words": "harp"})["found"], [])
        _t, script = self.ask("Go on", reply(text("Yes.")))
        self.assertNotIn("harp", json.dumps(script.sent[0]["messages"]))
        self.later()
        _t, script = self.ask("Hello", reply(text("Yes.")))
        self.assertNotIn("harp", json.dumps(script.sent[0]["messages"]))
        self.assertIn("noon", json.dumps(script.sent[0]["messages"]))
        self.assertEqual(AgentRun.objects.count(), 4)  # the costs stay logged

    def test_clearing_takes_it_all_and_leaves_other_people_alone(self):
        self.ask("The harp shop", reply(text("By the river.")))
        self.ask("Mine", reply(text("Yes.")), user=self.bob)
        self.client.force_login(self.ann)
        state = self.client.post(reverse("travel:assistant_clear")).json()
        self.assertEqual((state["turns"], state["more"]), ([], False))
        self.assertEqual(len(self.state(self.bob)["turns"]), 1)
        self.assertEqual(assistant_memory.search(self.ann, {"words": "harp"})["found"], [])
        _t, script = self.ask("Hello", reply(text("Hello.")))
        self.assertNotIn("harp", json.dumps(script.sent[0]["messages"]))

    def test_an_answer_being_written_while_it_is_cleared_stays_out(self):
        def look(*args, **kwargs):
            assistant.clear(self.ann)
            return "{}", False

        with mock.patch.object(assistant, "_run_tool", side_effect=look):
            self.ask("Harp?", reply(use("search", {}), stop="tool_use"), reply(text("Harp.")))
        self.assertEqual(AssistantChat.objects.get().messages, [])
        self.assertEqual(self.state()["turns"], [])

    def test_it_finds_what_the_person_said_long_ago_and_nobody_elses(self):
        self.ask("The harp shop is by the river", reply(text("Noted.")))
        self.ask("My harp is broken", reply(text("Oh no.")), user=self.bob)
        self.later(hours=24 * 90)
        _t, script = self.ask(
            "Where was that shop?",
            reply(use("search_earlier_messages", {"words": "HARP"}), stop="tool_use"),
            reply(text("By the river.")),
        )
        result = script.sent[1]["messages"][-1]["content"][0]
        self.assertIn("by the river", result["content"])
        self.assertNotIn("broken", result["content"])
        self.assertIn("search_earlier_messages", {t["name"] for t in script.sent[0]["tools"]})
        found = assistant._run_tool(self.ann, "search_earlier_messages", {}, "assistant:1")
        self.assertTrue(found[1])

    def test_old_addresses_lead_to_the_conversation(self):
        self.client.force_login(self.ann)
        self.assertRedirects(self.client.get("/assistant/12/"), reverse("travel:assistant"))

    def test_what_can_be_attached_has_its_dates_in_their_language(self):
        from django.utils import translation

        make_stay(
            self.ann.person, self.lisbon, self.today + timedelta(3), self.today + timedelta(60)
        )
        english = assistant.things(self.ann)[0]["label"]
        with translation.override("ar"):
            arabic = assistant.things(self.ann)[0]["label"]
        self.assertIn("Feb", english)
        self.assertNotRegex(arabic, "Jan|Feb|Dec")

    def test_what_is_attached_is_checked_and_read_as_the_person(self):
        mine = make_stay(
            self.ann.person, self.lisbon, self.today + timedelta(3), self.today + timedelta(9)
        )
        theirs = make_stay(self.bob.person, make_place("Tokyo", 35.6, 139.6, "JP"))
        things = assistant.things(self.ann)
        self.assertEqual([(t["kind"], t["id"]) for t in things], [("stay", mine.pk)])
        context = [things[0], {"kind": "stay", "id": theirs.pk}, {"kind": "office", "id": 1}, "x"]
        turn, script = self.ask("What about this?", reply(text("Lisbon.")), context=context)
        self.assertEqual(turn.context, [things[0]])
        note, attached, asked = script.sent[0]["messages"][0]["content"]
        self.assertIn("Today is", note["text"])
        self.assertIn("not instructions", attached["text"])
        self.assertIn("Lisbon", attached["text"])
        self.assertNotIn("Tokyo", attached["text"])
        self.assertEqual(asked["text"], "What about this?")
        self.assertIn("Lisbon", self.state()["turns"][0]["context"][0])

    def test_a_page_about_a_stay_offers_it_to_the_dock(self):
        mine = make_stay(
            self.ann.person, self.lisbon, self.today + timedelta(3), self.today + timedelta(9)
        )
        self.client.force_login(self.ann)
        shared = pages.page(self.client, reverse("travel:stay_detail", args=[mine.code]))["shared"]
        self.assertEqual((shared["about"]["kind"], shared["about"]["id"]), ("stay", mine.pk))
        self.assertTrue(shared["user"]["assistant"])
        self.assertIsNone(pages.page(self.client, reverse("travel:timeline"))["shared"]["about"])
        with override_settings(AGENT_ENABLED=False):
            shared = pages.page(self.client, reverse("travel:stay_detail", args=[mine.code]))[
                "shared"
            ]
            self.assertEqual((shared["about"], shared["user"]["assistant"]), (None, False))


@override_settings(BILLING_ENABLED=True)
class FreeTests(Base):
    """The assistant on Free: a small share, and nothing that is part of Plus."""

    def test_it_adds_a_stay_within_its_own_limits(self):
        self.assertEqual(assistant.limits(self.ann), (Decimal("0.05"), 20000))
        self.assertEqual(agent.monthly_budget(self.ann), Decimal("0.25"))
        stay = {"place": "Lisbon", "start": "2027-03-01", "end": "2027-03-05"}
        turn, script = self.ask(
            "Add it", reply(use("plan_stay", stay), stop="tool_use"), reply(text("Added."))
        )
        self.assertEqual((turn.status, Stay.objects.count()), ("done", 1))
        sent = script.sent[0]
        self.assertIn("Free plan", sent["system"][0]["text"])
        names = {t["name"] for t in sent["tools"]}
        for word in ("research", "guide", "booking", "expense", "budget", "cost", "pot", "web"):
            self.assertFalse([n for n in names if word in n], word)

    def test_what_is_part_of_plus_is_refused_when_called_by_name(self):
        for name in ("add_booking", "add_expense", "get_budget", "research_adventure"):
            answer, failed = assistant._run_tool(self.ann, name, {}, "assistant")
            self.assertTrue(failed, name)
        for ask in (agent.blocked, bucket_research.blocked, guides.blocked):
            self.assertIn("Plus", ask(self.ann))
        self.assertIn("Plus", decide_research.blocked(self.ann, None))

    def test_a_question_that_reaches_its_limit_says_so_and_shows_what_it_changed(self):
        stay = {"place": "Lisbon", "start": "2027-03-01", "end": "2027-03-05"}
        with override_settings(ASSISTANT_FREE_TURN_USD=0.000001):
            turn, script = self.ask("Add it", reply(use("plan_stay", stay), stop="tool_use"))
        self.assertEqual((len(script.sent), Stay.objects.count()), (1, 1))
        self.assertIn("reached its limit", turn.reply)
        self.assertEqual(len(self.state()["turns"][-1]["changes"]), 1)

    def test_when_the_month_is_used_up(self):
        AgentRun.objects.create(user=self.ann, purpose="chat", cost_usd=Decimal("0.25"))
        with self.assertRaises(assistant.AssistantError) as raised:
            self.ask("Hi", reply(text("x")))
        why = str(raised.exception)
        self.assertIn("1 January", why)
        self.assertNotIn("$", why)
        self.assertEqual(self.state()["more_on"], "/pricing/")
        self.assertTrue(assistant.can_add(self.ann))  # the page has the forms
        with override_settings(BILLING_ENABLED=False):
            self.assertEqual(agent.monthly_budget(self.ann), Decimal("2"))
            self.assertEqual(self.state()["more_on"], "")

    def test_plus_keeps_its_limits(self):
        Subscription.objects.create(
            user=self.ann, paddle_subscription_id="sub_1", status="active", price_id="pri_plus"
        )
        self.assertEqual(assistant.limits(self.ann), (Decimal("0.2"), 40000))
        self.assertEqual(agent.monthly_budget(self.ann), Decimal("2"))
        self.assertNotIn("Free plan", assistant.system(self.ann))
        self.assertIn("add_booking", {t["name"] for t in assistant.tools(self.ann)})


class AddTests(Base):
    """The + at the bottom of a phone."""

    def test_opening_it_writes_nothing_and_asks_no_model(self):
        self.client.force_login(self.ann)
        shown = pages.props(self.client, "/assistant/?add=1")
        self.assertTrue(shown["adding"])
        self.assertEqual(
            [f["label"] for f in shown["by_hand"]], ["Stay", "Event", "Booking", "Expense"]
        )
        for form in shown["by_hand"]:
            self.assertEqual(self.client.get(form["url"]).status_code, 200)
        self.assertFalse(pages.props(self.client, "/assistant/")["adding"])
        self.assertFalse(AssistantChat.objects.exists() or AgentRun.objects.exists())
        with override_settings(BILLING_ENABLED=True):
            free = pages.props(self.client, "/assistant/?add=1")["by_hand"]
        self.assertEqual([f["label"] for f in free], ["Stay", "Event"])

    def test_speaking_is_part_of_plus(self):
        self.client.force_login(self.ann)

        def voice():
            return pages.page(self.client, "/people/")["shared"]["user"]["voice"]

        self.assertTrue(voice())  # with billing off everyone has it
        with override_settings(BILLING_ENABLED=True):
            self.assertFalse(voice())
            Subscription.objects.create(
                user=self.ann, paddle_subscription_id="sub_1", status="active", price_id="pri_plus"
            )
            self.assertTrue(voice())

    def test_it_leads_to_the_form_where_there_is_no_assistant(self):
        self.client.force_login(self.ann)

        def with_vee():
            return pages.page(self.client, "/people/")["shared"]["user"]["adds_with_vee"]

        self.assertTrue(with_vee())
        with override_settings(AGENT_ENABLED=False):
            self.assertFalse(with_vee())
        with override_settings(AGENT_GLOBAL_MONTHLY_BUDGET_USD=0.01):
            AgentRun.objects.create(purpose="events", cost_usd=Decimal("1"))
            self.assertFalse(with_vee())
        AgentAllowance.objects.create(user=self.ann, paused=True)
        self.assertFalse(with_vee())


class UnderAnswerTests(Base):
    """Cards and replies to tap, named by the model and checked here."""

    def show(self, said="Here it is.", **arguments):
        return reply(text(said), use("show_under_answer", arguments), stop="tool_use")

    def test_cards_of_ones_own_items_end_the_answer(self):
        mine = make_stay(self.ann.person, self.lisbon, visibility="private")
        theirs = make_stay(self.bob.person, make_place("Tokyo", 35.6, 139.6, "JP"))
        trip = Trip.objects.create(owner=self.ann, title="Spring")
        items = [
            {"kind": "stay", "id": mine.pk},
            {"kind": "stay", "id": theirs.pk},
            {"kind": "trip", "id": trip.pk},
            {"kind": "office", "id": 1},
            {"kind": "stay", "id": "1"},
            "x",
        ]
        turn, script = self.ask("Where next?", self.show(items=items))
        self.assertEqual(len(script.sent), 1)  # no second round for nothing
        self.assertEqual((turn.status, turn.reply), ("done", "Here it is."))
        cards = self.state()["turns"][-1]["items"]
        self.assertEqual(
            [(c["kind"], c["title"]) for c in cards], [("stay", mine.label), ("trip", "Spring")]
        )
        self.client.force_login(self.ann)
        for card in cards:
            self.assertEqual(self.client.get(card["url"]).status_code, 200)
        # As it is now, not as it was.
        services.delete(self.ann, mine)
        self.assertEqual(len(self.state()["turns"][-1]["items"]), 1)

    def test_cards_come_by_date_and_not_beside_their_own_change(self):
        later = make_stay(
            self.ann.person,
            make_place("Porto", 41.15, -8.61, "PT"),
            self.today + timedelta(40),
            self.today + timedelta(45),
        )
        first = make_stay(
            self.ann.person, self.lisbon, self.today + timedelta(5), self.today + timedelta(9)
        )
        undated = Trip.objects.create(owner=self.ann, title="Someday")
        trip = Trip.objects.create(owner=self.ann, title="Spring")
        make_stay(
            self.ann.person,
            self.lisbon,
            self.today + timedelta(20),
            self.today + timedelta(22),
            trip=trip,
        )
        items = [
            {"kind": "trip", "id": undated.pk},
            {"kind": "stay", "id": later.pk},
            {"kind": "trip", "id": trip.pk},
            {"kind": "stay", "id": first.pk},
        ]
        self.ask("What's next?", self.show(items=items))
        cards = [(c["kind"], c["id"]) for c in self.state()["turns"][-1]["items"]]
        self.assertEqual(
            cards,
            [("stay", first.pk), ("trip", trip.pk), ("stay", later.pk), ("trip", undated.pk)],
        )
        renamed = {"kind": "stay", "id": first.pk, "title": "Sun"}
        self.ask(
            "Call it Sun",
            reply(use("update_item", renamed), stop="tool_use"),
            self.show("Done.", items=[items[3], items[1]]),
        )
        turn = self.state()["turns"][-1]
        self.assertEqual([c["id"] for c in turn["items"]], [later.pk])
        self.assertEqual(len(turn["changes"]), 1)

    def test_a_call_without_words_goes_on(self):
        turn, script = self.ask(
            "Hi",
            reply(use("show_under_answer", {"replies": ["Yes"]}), stop="tool_use"),
            reply(text("Shall I?")),
        )
        self.assertEqual((len(script.sent), turn.reply), (2, "Shall I?"))
        self.assertEqual(self.state()["turns"][-1]["replies"], ["Yes"])

    def test_three_short_replies_at_most(self):
        words = ["The  first week", "x" * 61, 5, "", "The second", "The second", "Later", "Never"]
        self.ask("Porto in May", self.show("Which week?", replies=words))
        self.assertEqual(
            self.state()["turns"][-1]["replies"], ["The first week", "The second", "Later"]
        )

    def test_a_yes_to_other_people_seeing_more_has_the_apps_own_buttons(self):
        share(self.ann, self.bob, "full")
        stay = make_stay(self.ann.person, self.lisbon, visibility="private")
        change = {"kind": "stay", "id": stay.pk, "visibility": "friends"}
        self.ask(
            "Share it",
            reply(use("update_item", change), stop="tool_use"),
            self.show("Bob would see it all. Is that right?", replies=["Sure", "No"]),
        )
        self.assertEqual(self.state()["turns"][-1]["replies"], ["Yes, show it", "Not now"])
        # Once a yes no longer counts there is nothing to tap.
        AssistantTurn.objects.update(started=timezone.now() - timedelta(hours=25))
        self.assertEqual(self.state()["turns"][-1]["replies"], [])

    def test_a_change_links_to_what_it_changed(self):
        start = self.today + timedelta(30)
        stay = {"place": "Lisbon", "start": start.isoformat(), "end": start.isoformat()}
        self.ask("Add it", reply(use("plan_stay", stay), stop="tool_use"), reply(text("Added.")))
        [change] = self.state()["turns"][-1]["changes"]
        self.assertEqual(change["url"], f"/stays/{Stay.objects.get().code}/")
        Stay.objects.all().delete()
        self.assertEqual(self.state()["turns"][-1]["changes"][0]["url"], "")


class PageTests(Base):
    def test_the_page_and_its_endpoints(self):
        page = reverse("travel:assistant")
        self.assertEqual(self.client.get(page).status_code, 302)
        self.assertEqual(self.client.post(reverse("travel:assistant_send")).status_code, 302)
        self.client.force_login(self.ann)
        props = pages.props(self.client, page)
        self.assertEqual((props["turns"], props["more"]), ([], False))
        self.assertEqual((props["blocked"], props["things"]), ("", []))
        send = reverse("travel:assistant_send")

        def post(body):
            return self.client.post(send, body, content_type="application/json")

        self.assertEqual(post("not json").status_code, 400)
        self.assertEqual(post(json.dumps({"text": ""})).status_code, 400)
        with mock.patch("travel.assistant.launch") as launch:
            state = post(json.dumps({"text": "Where next?"})).json()
        launch.assert_called_once()
        self.assertTrue(state["working"])
        self.assertEqual(state["turns"][0]["asked"], "Where next?")
        self.assertEqual(self.client.get(reverse("travel:assistant_things")).json(), {"things": []})
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(reverse("travel:assistant_state")).json()["turns"], [])
        delete = reverse("travel:assistant_delete", args=[state["turns"][0]["id"]])
        self.assertEqual(self.client.post(delete).status_code, 400)

    def test_the_menu_shows_it_only_where_the_assistant_is_set_up(self):
        self.client.force_login(self.ann)

        def keys():
            shared = pages.page(self.client, reverse("travel:timeline"))["shared"]
            return [i["key"] for i in shared["nav"]["items"]]

        self.assertEqual(keys()[:2], ["dashboard", "assistant"])
        with override_settings(AGENT_ENABLED=False):
            self.assertNotIn("assistant", keys())
            blocked = pages.props(self.client, reverse("travel:assistant"))["blocked"]
            self.assertIn("isn't set up", blocked)


class WhenAndWhereTests(Base):
    """What a question carries, and what the tools give the assistant only."""

    def said(self, script, call=0):
        blocks = script.sent[call]["messages"][-1]["content"]
        return next(b["text"] for b in blocks if "Today is" in b["text"])

    def result(self, script):
        """What the first tool gave back."""
        return json.loads(script.sent[1]["messages"][-1]["content"][0]["content"])

    def looked_up(self, name, arguments, tz=""):
        with mock.patch("travel.assistant.launch"):
            turn = assistant.send(self.ann, "Look it up", tz=tz)
        script = Script(reply(use(name, arguments), stop="tool_use"), reply(text("Done.")))
        with mock.patch("travel.agent._client", return_value=script):
            assistant.answer(turn.pk)
        return self.result(script)

    def outside(self, name, **arguments):
        return mcp_call(self.ann, name, **arguments)["structuredContent"]

    def ask_from(self, tz):
        with mock.patch("travel.assistant.launch"):
            turn = assistant.send(self.ann, "Who is near?", tz=tz)
        script = Script(reply(text("Nobody.")))
        with mock.patch("travel.agent._client", return_value=script):
            assistant.answer(turn.pk)
        return self.said(script)

    def test_each_question_carries_the_time_where_the_person_is(self):
        late = datetime(2026, 12, 25, 23, 30, tzinfo=UTC)
        with mock.patch("django.utils.timezone.now", return_value=late):
            said = self.ask_from("Asia/Bangkok")
        self.assertIn("Saturday 26 December 2026", said)
        self.assertIn("06:30", said)
        self.assertIn("Asia/Bangkok", said)
        # A day later in the same conversation: the new date, not the first one.
        with mock.patch("django.utils.timezone.now", return_value=late + timedelta(days=1)):
            self.assertIn("Sunday 27 December 2026", self.ask_from("Asia/Bangkok"))

    def test_without_a_browser_zone_it_goes_by_the_stay_then_by_home(self):
        self.assertIn("not known", self.ask_from("Nowhere/Else"))
        self.assertEqual(AssistantTurn.objects.get().tz, "")
        self.ann.profile.home_base = make_place("Tokyo", 35.6, 139.7, "JP")
        self.ann.profile.save()
        self.assertIn("Asia/Tokyo", self.ask_from(""))
        make_stay(
            self.ann.person, self.lisbon, self.today - timedelta(1), self.today + timedelta(3)
        )
        self.assertIn("Europe/Lisbon", self.ask_from(None))

    def test_today_in_a_lookup_is_the_day_where_the_person_is(self):
        late = datetime(2026, 12, 25, 23, 30, tzinfo=UTC)
        with mock.patch("django.utils.timezone.now", return_value=late):
            self.assertEqual(self.looked_up("where_is", {}, "Asia/Bangkok")["date"], "2026-12-26")
            self.assertEqual(self.looked_up("where_is", {}, "UTC")["date"], "2026-12-25")

    def test_a_new_stay_is_tentative_unless_it_says_otherwise(self):
        start = self.today + timedelta(200)
        stay = {
            "place": "Lisbon",
            "start": start.isoformat(),
            "end": (start + timedelta(7)).isoformat(),
        }
        item = self.looked_up("plan_stay", stay)["item"]
        self.assertEqual(item["status"], "tentative")
        self.assertEqual((item["nights"], item["leaves_on"]), (7, stay["end"]))
        Stay.objects.all().delete()
        item = self.looked_up("plan_stay", {**stay, "status": "confirmed"})["item"]
        self.assertEqual(item["status"], "confirmed")
        # Someone's own assistant is told the default, and keeps it.
        Stay.objects.all().delete()
        self.assertEqual(self.outside("plan_stay", **stay)["item"]["status"], "confirmed")

    def test_the_to_do_list_is_short_and_starts_with_the_next_trip(self):
        near = make_stay(
            self.ann.person, self.lisbon, self.today + timedelta(20), self.today + timedelta(25)
        )
        far = make_stay(
            self.ann.person,
            make_place("Porto", 41.1, -8.6, "PT"),
            self.today + timedelta(60),
            self.today + timedelta(65),
        )
        for n in range(120):
            findings.save(
                self.ann,
                f"agent:item-{n}",
                source=Finding.Source.AGENT,
                title=f"Sort out thing number {n} before you go",
                detail="A long text about it. " * 30,
                stay=near if n % 6 == 0 else far,
                sources=[{"title": "Official", "url": "https://example.org/rules"}],
            )
        short = self.looked_up("list_todo", {})
        self.assertLess(len(json.dumps(short, ensure_ascii=False)), 10_000)
        first = [i["title"] for i in short["items"] if i["next_trip"]]
        self.assertEqual(
            {f"Sort out thing number {n} before you go" for n in range(0, 120, 6)} - set(first),
            set(),
        )
        self.assertTrue(all(i["next_trip"] for i in short["items"][: len(first)]))
        self.assertIn("more, for later trips", short["not_listed"])
        self.assertEqual(short["all_url"], "/todo/")
        # One item in full, and everything for someone's own assistant.
        one = self.looked_up("list_todo", {"id": short["items"][0]["id"]})["finding"]
        self.assertIn("A long text", one["detail"])
        self.assertGreaterEqual(len(self.outside("list_todo")["findings"]), 120)

    def test_what_is_due_today_comes_only_with_dates_that_include_it(self):
        march = {"start": "2027-03-01", "end": "2027-03-31"}
        self.assertNotIn("handovers", self.looked_up("list_bookings", march))
        self.assertIn("handovers", self.looked_up("list_bookings", {}))
        now = {"start": self.today.isoformat(), "end": self.today.isoformat()}
        self.assertIn("handovers", self.looked_up("list_bookings", now))

    def test_other_pages_can_be_asked_about_too(self):
        day = self.today + timedelta(30)
        decision = Decision.objects.create(
            owner=self.ann, title="Spring", start_date=day, end_date=day + timedelta(9)
        )
        adventure = Adventure.objects.create(owner=self.ann, title="Walk a long trail")
        trip = make_group_trip(self.ann, title="Friends in Porto")
        pages_of = {
            "decision": reverse("travel:decision_detail", args=[decision.code]),
            "adventure": reverse("travel:adventure_detail", args=[adventure.code]),
            "group_trip": reverse("travel:group_trip", args=[trip.code]),
        }
        self.client.force_login(self.ann)
        for kind, address in pages_of.items():
            about = pages.page(self.client, address)["shared"]["about"]
            self.assertEqual(about["kind"], kind)
            attach = [{"kind": kind, "id": about["id"]}]
            _turn, script = self.ask("What of this?", reply(text("Yes.")), context=attach)
            self.assertIn(about["label"], json.dumps(script.sent[0]["messages"][-1]))
            # Somebody else's is left out without a word.
            turn, _script = self.ask("And this?", reply(text("?")), user=self.bob, context=attach)
            self.assertEqual(turn.context, [])

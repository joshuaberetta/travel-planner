"""The assistant page: the tool loop, its limits, and undo. The model is
scripted; nothing here calls the API."""

import itertools
import json
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

import anthropic
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import agent, assistant, services
from travel.models import (
    AgentAllowance,
    AgentRun,
    AssistantChat,
    AssistantTurn,
    Change,
    Stay,
    Subscription,
)

from . import pages
from .factories import make_place, make_stay, make_user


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

    def ask(self, question, *replies, user=None, chat="last", context=None):
        """Ask and answer in this thread; returns the turn and the script.
        Goes on in the person's latest conversation unless told otherwise."""
        user = user or self.ann
        script = Script(*replies)
        if chat == "last":
            latest = assistant.chats(user).order_by("-pk").first()
            chat = latest.pk if latest else None
        with (
            mock.patch("travel.agent._client", return_value=script),
            mock.patch("travel.assistant.launch", side_effect=assistant.answer),
        ):
            turn = assistant.send(user, question, chat, context)
        turn.refresh_from_db()
        return turn, script

    def state(self, user=None):
        user = user or self.ann
        latest = assistant.chats(user).order_by("-pk").first()
        return assistant.state(user, latest.pk if latest else None)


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
        chat = AssistantChat.objects.get()
        state = reverse("travel:assistant_state") + f"?chat={chat.pk}"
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
        body = json.dumps({"chat": chat.pk})
        after = self.client.post(undo, body, content_type="application/json").json()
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
        # A new conversation has nothing old to correct.
        services.save_stay(self.ann, {"title": "Rain"}, mine)
        _turn, script = self.ask("Hi", reply(text("Hello.")), chat=None)
        self.assertNotIn("Since your last", json.dumps(script.sent[0]["messages"]))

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
            self.assertIn("Plus", self.refused())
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

    def test_one_at_a_time_and_a_lost_answer_is_given_up(self):
        chat = AssistantChat.objects.create(user=self.ann)
        turn = AssistantTurn.objects.create(chat=chat, asked="First")
        self.assertIn("Still working", self.refused())
        AssistantTurn.objects.filter(pk=turn.pk).update(
            started=timezone.now() - timedelta(minutes=6)
        )
        self.assertEqual(self.ask("Second", reply(text("Here.")))[0].status, "done")
        turn.refresh_from_db()
        self.assertEqual(turn.status, "failed")

    @override_settings(ASSISTANT_CONTEXT_TOKENS=5000)
    def test_a_long_conversation_must_be_started_over(self):
        self.ask("Hi", reply(text("Hello."), tokens=6000))
        self.assertIn("grown long", self.refused())
        _turn, script = self.ask("Hi again", reply(text("Hello.")), chat=None)
        self.assertEqual(len(script.sent[0]["messages"]), 1)
        self.assertEqual(AssistantChat.objects.count(), 2)


class ManyTests(Base):
    def test_conversations_are_kept_apart_listed_and_deleted(self):
        first, _s = self.ask("Plan my spring", reply(text("Sure.")), chat=None)
        second, script = self.ask("Something else", reply(text("Yes?")), chat=None)
        self.assertNotEqual(first.chat_id, second.chat_id)
        self.assertEqual(len(script.sent[0]["messages"]), 1)  # nothing of the first
        _t, script = self.ask("Go on", reply(text("Spring it is.")), chat=first.chat_id)
        self.assertEqual(len(script.sent[0]["messages"]), 3)
        state = assistant.state(self.ann, first.chat_id)
        self.assertEqual([c["title"] for c in state["chats"]], ["Plan my spring", "Something else"])
        self.assertEqual((state["chat"], len(state["turns"])), (first.chat_id, 2))
        # Somebody else's conversation can't be opened, continued or deleted.
        self.assertIsNone(assistant.state(self.bob, first.chat_id)["chat"])
        with self.assertRaises(assistant.AssistantError):
            self.ask("Mine now", reply(text("x")), user=self.bob, chat=first.chat_id)
        assistant.delete_chat(self.bob, first.chat_id)
        self.assertEqual(len(assistant.state(self.ann)["chats"]), 2)
        assistant.delete_chat(self.ann, first.chat_id)
        gone = AssistantChat.objects.get(pk=first.chat_id)
        self.assertEqual((gone.closed, gone.messages), (True, []))
        self.assertEqual([c["id"] for c in assistant.state(self.ann)["chats"]], [second.chat_id])
        self.assertEqual(AgentRun.objects.count(), 3)  # the costs stay logged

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
        self.assertIn("Lisbon", assistant.state(self.ann, turn.chat_id)["turns"][0]["context"][0])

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


class PageTests(Base):
    def test_the_page_and_its_endpoints(self):
        page = reverse("travel:assistant")
        self.assertEqual(self.client.get(page).status_code, 302)
        self.assertEqual(self.client.post(reverse("travel:assistant_send")).status_code, 302)
        self.client.force_login(self.ann)
        props = pages.props(self.client, page)
        self.assertEqual((props["turns"], props["chats"], props["chat"]), ([], [], None))
        self.assertEqual((props["blocked"], props["things"]), ("", []))
        send = reverse("travel:assistant_send")

        def post(body):
            return self.client.post(send, body, content_type="application/json")

        self.assertEqual(post("not json").status_code, 400)
        self.assertEqual(post(json.dumps({"text": ""})).status_code, 400)
        self.assertEqual(post(json.dumps({"text": "Hi", "chat": 999})).status_code, 400)
        with mock.patch("travel.assistant.launch") as launch:
            state = post(json.dumps({"text": "Where next?"})).json()
        launch.assert_called_once()
        self.assertTrue(state["working"])
        self.assertEqual(state["turns"][0]["asked"], "Where next?")
        self.assertEqual(
            state["chats"], [{"id": state["chat"], "title": "Where next?", "working": True}]
        )
        # Its own address, for its owner only.
        own = reverse("travel:assistant_chat", args=[state["chat"]])
        self.assertEqual(pages.props(self.client, own)["chat"], state["chat"])
        self.assertEqual(self.client.get(reverse("travel:assistant_things")).json(), {"things": []})
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(own).status_code, 404)
        listed = self.client.get(
            reverse("travel:assistant_state") + f"?chat={state['chat']}"
        ).json()
        self.assertEqual((listed["chat"], listed["chats"], listed["turns"]), (None, [], []))
        delete = reverse("travel:assistant_delete", args=[state["chat"]])
        self.client.post(delete)
        self.client.force_login(self.ann)
        self.assertEqual(len(self.client.get(reverse("travel:assistant_state")).json()["chats"]), 1)
        self.assertEqual(self.client.post(delete).json()["chats"], [])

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

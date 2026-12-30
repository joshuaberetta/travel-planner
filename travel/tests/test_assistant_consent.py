"""The assistant shows other people nothing more until the person has agreed."""

import json
from datetime import timedelta

from django.utils import timezone

from travel import assistant, assistant_consent, mcp
from travel.models import AssistantTurn, Change, Event, Follow, Stay

from .factories import make_stay, share
from .test_assistant import Base, reply, text, use


class ConsentBase(Base):
    def setUp(self):
        super().setUp()
        share(self.ann, self.bob, "full")
        self.stay = make_stay(
            self.ann.person,
            self.lisbon,
            self.today + timedelta(30),
            self.today + timedelta(36),
            visibility="private",
        )

    def seen(self, script, step=1):
        """What the tool answered in a turn, as the model got it."""
        return json.loads(script.sent[step]["messages"][-1]["content"][0]["content"])

    def write(self, question, name, arguments, **kwargs):
        turn, script = self.ask(
            question,
            reply(use(name, arguments), stop="tool_use"),
            reply(text("Is that right?")),
            **kwargs,
        )
        return turn, self.seen(script)

    def open_it(self, **extra):
        return {"kind": "stay", "id": self.stay.pk, "visibility": "friends", **extra}

    def visibility(self):
        return Stay.objects.get(pk=self.stay.pk).visibility


class ConsentTests(ConsentBase):
    def test_it_asks_first_and_changes_it_after_a_yes(self):
        _turn, said = self.write("Let my friends know", "update_item", self.open_it())
        self.assertEqual(self.visibility(), "private")
        self.assertFalse(Change.objects.exists())
        self.assertFalse(said["saved"])
        (who,) = said["who_would_see_it"]
        self.assertEqual(who["name"], self.bob.person.name)
        self.assertIn("notes and bookings", who["would_see"])
        yes = {"kind": "stay", "id": self.stay.pk, "confirmation": said["confirmation"]}
        turn, _said = self.write("Yes", "update_item", yes)
        self.assertEqual(self.visibility(), "friends")
        self.assertEqual(Change.objects.get().channel, f"assistant:{turn.pk}")

    def test_the_next_question_carries_what_waits_for_a_yes(self):
        """A conversation keeps only words, so the code has to be told again."""
        _turn, said = self.write("Let my friends know", "update_item", self.open_it())
        _turn, script = self.ask("Yes", reply(text("Done.")))
        sent = json.dumps(script.sent[0]["messages"][-1])
        self.assertIn(said["confirmation"], sent)
        self.assertIn("Not saved yet", sent)
        # Once used it is no longer told.
        _turn, said = self.write("Let my friends know", "update_item", self.open_it())
        yes = {"kind": "stay", "id": self.stay.pk, "confirmation": said["confirmation"]}
        self.write("Yes", "update_item", yes)
        _turn, script = self.ask("And now?", reply(text("Nothing.")))
        self.assertNotIn(said["confirmation"], json.dumps(script.sent[0]["messages"]))

    def test_a_code_works_once_later_and_for_its_own_person(self):
        turn, script = self.ask(
            "Share it",
            reply(use("update_item", self.open_it()), stop="tool_use"),
            reply(text("Hm.")),
        )
        code = self.seen(script)["confirmation"]
        yes = self.open_it(confirmation=code)
        # In the same answer, as if the model agreed with itself.
        AssistantTurn.objects.filter(pk=turn.pk).update(status="working")
        self.write("Elsewhere", "update_item", yes, user=self.bob)
        self.assertEqual(self.visibility(), "private")
        AssistantTurn.objects.filter(pk=turn.pk).update(status="done")
        self.later(hours=7)  # also when a new stretch of the conversation starts
        turn, _said = self.write("Yes", "update_item", yes)
        self.assertEqual(self.visibility(), "friends")
        Stay.objects.filter(pk=self.stay.pk).update(visibility="private")
        self.write("Again", "update_item", yes)
        self.assertEqual(self.visibility(), "private")

    def test_a_code_runs_out_and_fails_within_the_same_answer(self):
        turn, said = self.write("Share it", "update_item", self.open_it())
        yes = self.open_it(confirmation=said["confirmation"])
        AssistantTurn.objects.filter(pk=turn.pk).update(
            started=timezone.now() - timedelta(hours=25)
        )
        self.write("Yes", "update_item", yes)
        self.assertEqual(self.visibility(), "private")
        turn = AssistantTurn.objects.create(chat=turn.chat, asked="Share it")
        channel = f"assistant:{turn.pk}"
        first, _f = assistant._run_tool(self.ann, "update_item", self.open_it(), channel, turn)
        yes = self.open_it(confirmation=json.loads(first)["confirmation"])
        again, _f = assistant._run_tool(self.ann, "update_item", yes, channel, turn)
        self.assertFalse(json.loads(again)["saved"])
        self.assertEqual(self.visibility(), "private")

    def test_a_message_sent_before_the_question_was_there_is_no_yes(self):
        turn, said = self.write("Share it", "update_item", self.open_it())
        yes = self.open_it(confirmation=said["confirmation"])
        early = AssistantTurn.objects.create(
            chat=turn.chat, asked="Yes please", sent=turn.finished - timedelta(seconds=9)
        )
        self.assertEqual(assistant_consent.waiting(early), "")
        assistant._run_tool(self.ann, "update_item", yes, f"assistant:{early.pk}", early)
        self.assertEqual(self.visibility(), "private")
        AssistantTurn.objects.filter(pk=early.pk).update(status="done")
        self.write("Yes", "update_item", yes)
        self.assertEqual(self.visibility(), "friends")

    def test_a_deleted_question_can_no_longer_be_agreed_to(self):
        turn, said = self.write("Share it", "update_item", self.open_it())
        assistant.delete_turn(self.ann, turn.pk)
        self.write("Yes", "update_item", self.open_it(confirmation=said["confirmation"]))
        self.assertEqual(self.visibility(), "private")

    def test_the_change_made_is_the_one_that_was_shown(self):
        other = make_stay(self.ann.person, self.lisbon, visibility="private")
        _turn, said = self.write("Share it", "update_item", self.open_it())
        swapped = {
            "kind": "stay",
            "id": other.pk,
            "visibility": "friends",
            "confirmation": said["confirmation"],
        }
        self.write("Yes", "update_item", swapped)
        self.assertEqual(self.visibility(), "friends")
        self.assertEqual(Stay.objects.get(pk=other.pk).visibility, "private")

    def test_showing_less_and_ordinary_changes_need_no_question(self):
        Stay.objects.filter(pk=self.stay.pk).update(visibility="friends")
        less = {"kind": "stay", "id": self.stay.pk, "visibility": "private"}
        self.write("Hide it", "update_item", less)
        self.assertEqual(self.visibility(), "private")
        Stay.objects.filter(pk=self.stay.pk).update(visibility="friends")
        self.write("Rename", "update_item", {"kind": "stay", "id": self.stay.pk, "title": "Sun"})
        self.assertEqual(Stay.objects.get(pk=self.stay.pk).title, "Sun")

    def test_something_new_for_friends_waits_too(self):
        start = (self.today + timedelta(60)).isoformat()
        event = {"title": "Picnic", "start": start, "visibility": "friends"}
        self.write("Add a picnic my friends can see", "add_event", event)
        self.assertFalse(Event.objects.exists())
        self.write("Add a picnic", "add_event", {"title": "Picnic", "start": start})
        self.assertEqual(Event.objects.get().visibility, "private")

    def test_an_event_in_a_stay_people_see_already_needs_no_question(self):
        Stay.objects.filter(pk=self.stay.pk).update(visibility="friends")
        start = self.stay.start_date.isoformat()
        inside = {"title": "Dinner", "start": start, "stay_id": self.stay.pk}
        self.write("Add dinner", "add_event", inside)
        self.assertTrue(Event.objects.filter(title="Dinner", stay=self.stay).exists())

    def test_a_level_that_rises_by_confirming_counts(self):
        """With a lower level for unconfirmed plans, confirming one shows more."""
        self.ann.profile.rough_level = "busy"
        self.ann.profile.save()
        Stay.objects.filter(pk=self.stay.pk).update(visibility="friends", status="idea")
        done = {"kind": "stay", "id": self.stay.pk, "status": "confirmed"}
        _turn, said = self.write("It's booked", "update_item", done)
        self.assertEqual(Stay.objects.get(pk=self.stay.pk).status, "idea")
        self.assertIn("notes", said["who_would_see_it"][0]["would_see"])

    def test_nobody_follows_yet(self):
        Follow.objects.all().delete()
        _turn, said = self.write("Share it", "update_item", self.open_it())
        self.assertIn("Nobody follows", said["who_would_see_it"])
        self.assertEqual(self.visibility(), "private")

    def test_one_question_with_buttons_and_one_yes(self):
        """For a stay, an event and a change to a stay: asked once, done once."""
        start = (self.today + timedelta(60)).isoformat()
        new = {"place": "Lisbon", "start": start, "end": start, "visibility": "friends"}
        event = {"title": "Picnic", "start": start, "visibility": "friends"}
        cases = [
            ("plan_stay", new, lambda: Stay.objects.filter(start_date=start).count()),
            ("add_event", event, lambda: Event.objects.count()),
            ("update_item", self.open_it(), lambda: int(self.visibility() == "friends")),
        ]
        for name, arguments, made in cases:
            with self.subTest(name):
                _turn, said = self.write("Show it", name, arguments)
                self.assertEqual(made(), 0)
                self.assertIn("ask once", said["why"])
                replies = self.state()["turns"][-1]["replies"]
                self.assertEqual(replies, ["Yes, show it", "Not now"])
                yes = {**arguments, "confirmation": said["confirmation"]}
                turn, _said = self.write(replies[0], name, yes)
                self.assertEqual(made(), 1)
                self.assertEqual((turn.pending or [], turn.reply), ([], "Is that right?"))
                self.assertEqual(self.state()["turns"][-1]["replies"], [])

    def test_a_yes_to_something_else_leaves_the_code_unused(self):
        _turn, said = self.write("Share it", "update_item", self.open_it())
        start = (self.today + timedelta(60)).isoformat()
        other = {"title": "Picnic", "start": start, "confirmation": said["confirmation"]}
        self.write("Yes, add the picnic", "add_event", other)
        self.assertEqual(self.visibility(), "private")
        self.assertEqual(Event.objects.get().visibility, "private")
        # And that ended the question: a later yes gets a new one.
        self.write("Yes", "update_item", self.open_it(confirmation=said["confirmation"]))
        self.assertEqual(self.visibility(), "private")

    def test_any_answer_but_a_yes_ends_the_question(self):
        turn, said = self.write("Share it", "update_item", self.open_it())
        self.ask("Not now", reply(text("Fine, it stays private.")))
        turn.refresh_from_db()
        self.assertEqual(turn.pending, [])
        _turn, script = self.ask("Where am I in May?", reply(text("At home.")))
        self.assertNotIn(said["confirmation"], json.dumps(script.sent[0]["messages"]))
        # The same wish later: the old code is worth nothing, and it asks again.
        turn, again = self.write(
            "Make it visible after all",
            "update_item",
            self.open_it(confirmation=said["confirmation"]),
        )
        self.assertEqual(self.visibility(), "private")
        self.assertNotEqual(again["confirmation"], said["confirmation"])
        self.assertEqual(self.state()["turns"][-1]["replies"], ["Yes, show it", "Not now"])

    def test_a_question_passed_over_is_not_brought_up_again(self):
        self.write("Let my friends know", "update_item", self.open_it())
        turn, script = self.ask("What's next for me?", reply(text("Lisbon, on 24 Jan.")))
        sent = json.dumps(script.sent[0]["messages"][-1])
        self.assertIn("answer only that: don't mention that this waits", sent)
        self.assertIn("offer no reply about it", sent)
        self.assertEqual((turn.extras or {}).get("replies", []), [])
        self.assertEqual(AssistantTurn.objects.exclude(pending=[]).exclude(pending=None).count(), 0)

    def test_a_late_yes_gets_the_question_again_and_no_talk_of_a_refusal(self):
        _turn, said = self.write("Share it", "update_item", self.open_it())
        self.assertNotIn("had ended", said["why"])
        self.ask("Where am I in May?", reply(text("At home.")))
        late = use("update_item", self.open_it(confirmation=said["confirmation"]))
        turn, script = self.ask(
            "Yes, show it",
            reply(late, stop="tool_use"),
            reply(late, stop="tool_use"),
            reply(text("Bob would see everything. Show it?")),
        )
        first, again = self.seen(script, 1), self.seen(script, 2)
        self.assertIn("Ask the question anew", first["why"])
        self.assertIn("Don't call this again", first["why"])
        # Called twice all the same: one question, one code.
        self.assertEqual(first["confirmation"], again["confirmation"])
        self.assertEqual(len(turn.pending), 1)
        self.assertEqual(self.visibility(), "private")
        self.write("Yes", "update_item", self.open_it(confirmation=again["confirmation"]))
        self.assertEqual(self.visibility(), "friends")

    def test_an_answer_that_failed_leaves_the_question_open(self):
        turn, said = self.write("Share it", "update_item", self.open_it())
        self.ask("Yes, show it", RuntimeError("boom"))
        turn.refresh_from_db()
        self.assertEqual(len(turn.pending), 1)
        self.write("Yes", "update_item", self.open_it(confirmation=said["confirmation"]))
        self.assertEqual(self.visibility(), "friends")
        turn, _said = self.write("Share it", "update_item", self.open_it(visibility="private"))
        turn, _said = self.write("Show it", "update_item", self.open_it())
        self.ask("Not now", RuntimeError("boom"))
        turn.refresh_from_db()
        self.assertEqual(turn.pending, [])

    def test_its_own_tools_never_say_to_ask_before_saving(self):
        told = {t["name"]: t["description"] for t in assistant.tools(self.ann)}
        for name in assistant_consent.WRITES:
            with self.subTest(name):
                self.assertNotIn("ask before", told[name])
                self.assertIn("Always call it before you say who would see it", told[name])
        self.assertIn("ask before saving", mcp.TOOLS["plan_stay"].description)


class ShowTests(ConsentBase):
    """Asked to show what is in the plans already: one question, with who."""

    WISHES = (
        "Let my followers see my Lisbon stay.",
        "Show my Lisbon stay to my followers.",
        "Montre mon séjour à Lisbonne à mes abonnés.",
        "Deja que mis seguidores vean mi estancia en Lisboa.",
        "اعرض إقامتي في لشبونة لمن هم من متابعيّ",
    )

    def show(self, **extra):
        return use("show_to_followers", {"kind": "stay", "id": self.stay.pk, **extra})

    def looked_up(self):
        return reply(use("get_item", {"kind": "stay", "id": self.stay.pk}), stop="tool_use")

    def test_the_tool_saves_nothing_and_says_who_would_see_it(self):
        turn, script = self.ask(
            self.WISHES[0], reply(self.show(), stop="tool_use"), reply(text("Show it to Bob?"))
        )
        said = self.seen(script)
        self.assertFalse(said["saved"])
        self.assertEqual(said["who_would_see_it"][0]["name"], self.bob.person.name)
        self.assertEqual((self.visibility(), len(script.sent)), ("private", 2))
        self.assertEqual(self.state()["turns"][-1]["replies"], ["Yes, show it", "Not now"])
        # The code works with either tool, once.
        yes = self.show(confirmation=said["confirmation"])
        self.ask("Yes, show it", reply(yes, stop="tool_use"), reply(text("Bob sees it now.")))
        self.assertEqual(self.visibility(), "friends")
        turn.refresh_from_db()
        self.assertEqual(turn.pending, [])

    def test_a_question_in_its_own_words_is_sent_back_before_it_is_shown(self):
        for before in (False, True):
            for wish in self.WISHES:
                with self.subTest(wish=wish, before=before):
                    assistant.clear(self.ann)
                    if before:
                        self.ask("Where am I in May?", reply(text("At home.")))
                    turn, script = self.ask(
                        wish,
                        self.looked_up(),
                        reply(
                            text("Followers would see the dates. Share it?"),
                            use("show_under_answer", {"replies": ["Yes, share it"]}),
                            stop="tool_use",
                        ),
                        reply(self.show(), stop="tool_use"),
                        reply(text("Bob would see everything. Show it?")),
                    )
                    self.assertIn("From the app", json.dumps(script.sent[2]["messages"][-1]))
                    self.assertEqual(turn.reply, "Bob would see everything. Show it?")
                    shown = self.state()["turns"][-1]["replies"]
                    self.assertEqual(shown, ["Yes, show it", "Not now"])
                    self.assertEqual(self.visibility(), "private")

    def test_it_is_sent_back_once_and_only_for_such_a_wish(self):
        which = reply(text("Which of the two?"))
        turn, script = self.ask(self.WISHES[0], which, which)
        self.assertEqual((turn.reply, len(script.sent)), ("Which of the two?", 2))
        for asked, said in (
            ("Add a week in Lisbon", "From which day?"),
            ("Who can see my Lisbon stay? My followers?", "Nobody yet."),
        ):
            _turn, script = self.ask(asked, reply(text(said)))
            self.assertEqual(len(script.sent), 1)

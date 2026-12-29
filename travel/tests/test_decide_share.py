"""Comparing a decision's options with named people: what the owner, an
invited person, a former invitee and a stranger each can see and do, in the
app and through the connector. Everyone and every place here is made up."""

import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core import mail
from django.test import override_settings
from django.urls import reverse

from travel import access, assistant, decide, decide_share, mcp, services
from travel.account_data import export
from travel.models import Change, Stay
from travel.models_decide import (
    DecisionShare,
    Option,
    OptionPreference,
    OptionRating,
    OptionSuggestion,
    Rating,
)
from travel.models_group import Block

from .factories import follow, make_place, make_stay, make_user
from .pages import props
from .test_assistant import Script, reply, text, use
from .test_decide import SOON, Base

# What must never reach a guest, wherever it would come from.
PRIVATE = (
    "3000",  # the budget
    "1234.50",  # an option's cost
    "Owner's own note",
    "Option note, private",
    "No car",  # a priority
    "Good food",
    "Trains everywhere",  # a rating's note
    "Colombia",  # the option set aside
    "Too far this time",  # why it was set aside
    "Lisbon",  # the owner's stay before the stretch
    "cyprian",  # who else was asked; too long to turn up in a random code
)


class ShareBase(Base):
    def setUp(self):
        super().setUp()
        self.cy = make_user("cyprian")
        self.zed = make_user("zed")  # a stranger: follows nobody here
        for friend in (self.anna, self.cy):
            friend.email = f"{friend.username}@example.com"
            friend.save()
            follow(friend, self.jody)
        self.decision.notes = "Owner's own note"
        self.decision.save()
        Option.objects.filter(pk=self.italy.pk).update(
            notes="Option note, private", cost=Decimal("1234.50")
        )
        OptionRating.objects.create(
            option=self.italy, priority=self.must, rating=Rating.STRONG, note="Trains everywhere"
        )
        self.aside = self.option(
            "Colombia", [(self.bogota, 30)], status="aside", reason="Too far this time"
        )
        make_stay(self.jody.person, self.lisbon, SOON - timedelta(days=9), SOON - timedelta(days=2))
        self.page = reverse("travel:decision_detail", args=[self.decision.code])
        self.together = reverse("travel:decision_together", args=[self.decision.code])
        self.do = reverse("travel:decision_shared_do", args=[self.decision.code])

    def call(self, user, tool, **arguments):
        out = mcp._tools_call(
            user, {"read", "write", "budget"}, {"name": tool, "arguments": arguments}, "mcp"
        )
        return json.loads(out["content"][0]["text"])

    def refused(self, user, tool, **arguments):
        with self.assertRaises(mcp.RpcError, msg=tool):
            mcp._tools_call(
                user, {"read", "write", "budget"}, {"name": tool, "arguments": arguments}, "mcp"
            )

    def ask(self, *people):
        return decide_share.share(self.jody, self.decision, people or [self.anna])


class RoleTests(ShareBase):
    def test_private_until_shared_and_each_role_is_what_access_says(self):
        role = access.decision_role
        self.assertEqual(role(self.jody, self.decision), "owner")
        for other in (self.anna, self.cy, self.zed):
            self.assertIsNone(role(other, self.decision))
        self.ask()
        self.assertEqual(role(self.anna, self.decision), "guest")
        self.assertIsNone(role(self.cy, self.decision))
        self.assertIsNone(role(self.zed, self.decision))
        self.assertEqual(list(access.shared_decisions(self.anna)), [self.decision])
        self.assertEqual(list(access.shared_decisions(self.jody)), [])

    def test_an_option_needs_a_stop_before_it_is_compared(self):
        empty = self.option("Somewhere warm", [])
        with self.assertRaises(decide_share.ShareError) as refused:
            self.ask()
        self.assertIn("Add a stop first: “Somewhere warm”", str(refused.exception))
        self.assertFalse(DecisionShare.objects.exists())
        empty.status = "aside"  # not shown, so it doesn't matter
        empty.save()
        self.ask()

    def test_only_people_the_owner_knows_can_be_asked(self):
        with self.assertRaises(decide_share.ShareError):
            self.ask(self.zed)
        with self.assertRaises(decide_share.ShareError):
            self.ask(self.jody)
        Block.objects.create(blocker=self.anna, blocked=self.jody)
        with self.assertRaises(decide_share.ShareError):
            self.ask(self.anna)
        self.assertFalse(DecisionShare.objects.exists())
        # And nobody but the owner can share it.
        with self.assertRaises(decide_share.NotFound):
            decide_share.share(self.cy, self.decision, [self.zed])

    def test_a_block_ends_it_at_once_either_way(self):
        self.ask()
        Block.objects.create(blocker=self.jody, blocked=self.anna)
        self.assertIsNone(access.decision_role(self.anna, self.decision))
        self.client.force_login(self.anna)
        self.assertEqual(self.client.get(self.page).status_code, 404)


class GuestViewTests(ShareBase):
    def test_a_guest_sees_the_options_and_routes_and_nothing_private(self):
        self.ask(self.anna, self.cy)
        seen = decide_share.view(self.decision, self.anna)
        self.assertEqual([o["title"] for o in seen["options"]], ["Italy", "Spain"])
        self.assertEqual(
            [s["place"]["name"] for s in seen["options"][0]["stops"]], ["Rome", "Bologna"]
        )
        self.assertEqual(seen["options"][0]["nights"], 30)
        text = json.dumps(seen)
        for secret in PRIVATE:
            self.assertNotIn(secret, text, secret)
        # The page gives the same and no more.
        self.client.force_login(self.anna)
        got = props(self.client, self.page)
        self.assertEqual(sorted(got), ["shared", "urls"])
        for secret in PRIVATE:
            self.assertNotIn(secret, json.dumps(got), secret)

    def test_the_owner_is_shown_exactly_that_before_sharing(self):
        got = props(self.client, self.together)
        self.assertEqual(got["with"], [])
        self.assertEqual(sorted(u["name"] for u in got["can_ask"]), ["anna", "cyprian"])
        self.ask()
        seen = decide_share.view(self.decision, self.anna)
        for row in seen["options"]:
            row.pop("for_you")
        self.assertEqual(got["preview"], seen)

    def test_the_distance_is_between_the_options_own_stops_only(self):
        self.ask()
        seen = decide_share.view(self.decision, self.anna)
        spain = seen["options"][1]
        self.assertEqual(spain["km"], 0)  # one stop: nothing from the owner's Lisbon stay
        own = decide.checks(self.jody, self.decision, self.spain)
        self.assertGreater(own["km"], 0)

    def test_for_you_comes_from_the_guests_own_plans_only(self):
        # The guest has a stay of their own in the stretch; the owner another.
        make_stay(self.anna.person, self.madrid, SOON + timedelta(days=3), SOON + timedelta(days=6))
        self.ask()
        seen = decide_share.view(self.decision, self.anna)
        clashes = seen["options"][0]["for_you"]["clashes"]
        self.assertTrue(clashes)
        self.assertNotIn("Lisbon", json.dumps(seen))
        # The owner's own checks know nothing of the guest's stay.
        own = decide.checks(self.jody, self.decision, self.italy)
        self.assertNotIn("Madrid", json.dumps(own["clashes"]))

    def test_every_other_page_of_the_decision_stays_the_owners(self):
        self.ask()
        self.client.force_login(self.anna)
        for name, args in (
            ("decision_edit", []),
            ("decision_compare", []),
            ("decision_history", []),
            ("decision_together", []),
            ("decision_delete", []),
            ("option_edit", [self.italy.pk]),
            ("option_create", []),
        ):
            where = reverse(f"travel:{name}", args=[self.decision.code, *args])
            self.assertEqual(self.client.get(where).status_code, 404, name)
        for action in ("choose", "aside", "delete"):
            where = reverse(
                "travel:option_action", args=[self.decision.code, self.italy.pk, action]
            )
            self.assertEqual(self.client.post(where).status_code, 404, action)
        self.italy.refresh_from_db()
        self.assertEqual(self.italy.status, "open")

    def test_a_stranger_and_a_former_guest_find_nothing(self):
        self.ask()
        decide_share.prefer(self.anna, self.decision, self.italy.pk, "Trains")
        decide_share.suggest(self.anna, self.decision, "Made-up coast")
        decide_share.stop(self.jody, self.decision, self.anna)
        for who in (self.anna, self.zed, self.cy):
            self.client.force_login(who)
            self.assertEqual(self.client.get(self.page).status_code, 404)
            self.assertEqual(self.client.post(self.do, {"do": "prefer"}).status_code, 404)
            self.assertEqual(props(self.client, reverse("travel:decisions"))["shared"], [])
            with self.assertRaises(decide_share.NotFound):
                decide_share.prefer(who, self.decision, self.italy.pk)
            with self.assertRaises(decide_share.NotFound):
                decide_share.suggest(who, self.decision, "Another")
        # What they said went with their access.
        self.assertFalse(OptionPreference.objects.exists())
        self.assertFalse(OptionSuggestion.objects.exists())


class GuestActionTests(ShareBase):
    def setUp(self):
        super().setUp()
        self.ask(self.anna, self.cy)
        self.client.force_login(self.anna)

    def test_prefer_one_with_a_short_why_and_move_it(self):
        self.client.post(self.do, {"do": "prefer", "option": self.italy.pk, "comment": "Trains"})
        self.client.post(self.do, {"do": "prefer", "option": self.spain.pk, "comment": "x" * 300})
        mine = OptionPreference.objects.get(user=self.anna)
        self.assertEqual((mine.option, len(mine.comment)), (self.spain, 200))
        decide_share.prefer(self.cy, self.decision, self.spain.pk)
        seen = decide_share.view(self.decision, self.anna)
        # Nothing tells a guest that anyone else answered, or was asked.
        self.assertNotIn("preferred_by", json.dumps(seen))
        self.assertEqual(seen["your_preference"]["option_id"], self.spain.pk)
        # The owner sees who, and why.
        said = decide_share.for_owner(self.decision)["preferences"]
        self.assertEqual(sorted(p["name"] for p in said), ["anna", "cyprian"])
        # An option set aside can't be preferred: a guest doesn't see it.
        self.assertEqual(
            self.client.post(self.do, {"do": "prefer", "option": self.aside.pk}).status_code, 404
        )
        self.client.post(self.do, {"do": "unprefer"})
        self.assertFalse(OptionPreference.objects.filter(user=self.anna).exists())

    def test_a_suggestion_becomes_an_option_only_at_the_owners_word(self):
        self.client.post(self.do, {"do": "suggest", "title": "Made-up coast", "note": "By train"})
        found = OptionSuggestion.objects.get()
        self.assertEqual(self.decision.options.count(), 3)  # nothing added
        self.client.force_login(self.cy)  # another guest can't answer it
        self.client.post(self.together, {"do": "take", "id": found.pk})
        self.assertEqual(self.decision.options.count(), 3)
        self.client.force_login(self.jody)
        self.assertEqual(props(self.client, self.page)["together"]["waiting"], 1)
        self.client.post(self.together, {"do": "take", "id": found.pk})
        found.refresh_from_db()
        self.assertEqual((found.status, found.option.title), ("taken", "Made-up coast"))
        seen = decide_share.view(self.decision, self.anna)
        self.assertEqual(seen["your_suggestions"][0]["status"], "taken")
        self.assertIn("Made-up coast", [o["title"] for o in seen["options"]])
        # The other guest never sees who suggested what.
        self.assertEqual(decide_share.view(self.decision, self.cy)["your_suggestions"], [])

    def test_choosing_makes_stays_for_the_owner_alone(self):
        decide_share.prefer(self.anna, self.decision, self.italy.pk)
        decide.choose(self.jody, self.italy)
        self.assertTrue(Stay.objects.filter(person=self.jody.person, place=self.rome).exists())
        self.assertFalse(Stay.objects.filter(person=self.anna.person).exists())
        seen = decide_share.view(self.decision, self.anna)
        # The others were set aside by the choice, so the guest sees the one chosen.
        self.assertEqual([(o["title"], o["chosen"]) for o in seen["options"]], [("Italy", True)])
        # Decided: nothing more to say on it.
        with self.assertRaises(decide_share.ShareError):
            decide_share.prefer(self.anna, self.decision, self.spain.pk)
        with self.assertRaises(decide_share.ShareError):
            decide_share.suggest(self.anna, self.decision, "Late idea")

    def test_a_guest_can_leave_and_what_they_said_goes_too(self):
        decide_share.prefer(self.anna, self.decision, self.italy.pk, "Trains")
        self.client.post(self.do, {"do": "leave"})
        self.assertEqual(self.client.get(self.page).status_code, 404)
        self.assertFalse(OptionPreference.objects.filter(user=self.anna).exists())
        self.assertEqual([u.username for u in decide_share.guests(self.decision)], ["cyprian"])


class OwnerPageTests(ShareBase):
    def test_share_tells_them_and_stop_ends_it(self):
        self.client.post(self.together, {"do": "invite", "p": [self.anna.pk, self.cy.pk]})
        self.assertEqual(
            sorted(m.to[0] for m in mail.outbox), ["anna@example.com", "cyprian@example.com"]
        )
        body = mail.outbox[0].body
        self.assertIn("Spring: where?", body)
        for secret in PRIVATE[:-1]:
            self.assertNotIn(secret, body, secret)
        self.client.post(self.together, {"do": "stop", "p": [self.cy.pk]})
        self.assertEqual([u.username for u in decide_share.guests(self.decision)], ["anna"])
        self.client.post(self.together, {"do": "stop"})
        self.assertFalse(DecisionShare.objects.exists())

    def test_someone_who_cannot_be_asked_is_refused_the_same_way(self):
        self.client.post(self.together, {"do": "invite", "p": [self.zed.pk]})
        self.assertFalse(DecisionShare.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_export_and_account_deletion(self):
        self.ask()
        decide_share.prefer(self.anna, self.decision, self.italy.pk, "Trains")
        decide_share.suggest(self.anna, self.decision, "Made-up coast")
        mine = export(self.jody)["comparing_options_together"]["compared_with_others"][0]
        self.assertEqual(mine["with"][0]["name"], "anna")
        self.assertEqual(mine["preferences"][0]["comment"], "Trains")
        theirs = export(self.anna)["comparing_options_together"]["asked_to_compare"][0]
        self.assertEqual(theirs["preference"], {"option": "Italy", "comment": "Trains"})
        self.assertEqual(theirs["suggestions"][0]["title"], "Made-up coast")
        for secret in PRIVATE:
            self.assertNotIn(secret, json.dumps(theirs), secret)
        # The guest deletes their account: nothing of theirs is left on it.
        self.anna.delete()
        self.assertFalse(DecisionShare.objects.exists())
        self.assertFalse(OptionPreference.objects.exists())
        self.assertFalse(OptionSuggestion.objects.exists())
        self.decision.refresh_from_db()


class ConnectorTests(ShareBase):
    def test_the_owner_previews_shares_and_stops(self):
        dry = self.call(
            self.jody,
            "share_decision",
            decision=self.decision.code,
            usernames=["anna"],
            dry_run=True,
        )
        self.assertEqual(dry["comparing_with"], ["anna"])
        self.assertEqual([o["title"] for o in dry["they_see"]["options"]], ["Italy", "Spain"])
        for secret in PRIVATE:
            self.assertNotIn(secret, json.dumps(dry["they_see"]), secret)
        self.assertFalse(DecisionShare.objects.exists())
        self.assertEqual(mail.outbox, [])
        self.call(self.jody, "share_decision", decision=self.decision.code, usernames=["anna"])
        self.assertEqual(len(mail.outbox), 1)
        got = self.call(self.jody, "get_decision", decision=self.decision.code)
        self.assertEqual(got["comparing_together"]["with"][0]["name"], "anna")
        self.call(self.jody, "share_decision", decision=self.decision.code, stop=True)
        self.assertFalse(DecisionShare.objects.exists())
        self.refused(self.jody, "share_decision", decision=self.decision.code, usernames=["zed"])
        self.refused(self.jody, "share_decision", decision=self.decision.code, usernames=["nobody"])

    def test_a_guest_reads_prefers_and_suggests_and_changes_nothing_else(self):
        self.ask()
        listed = self.call(self.anna, "list_decisions")
        self.assertEqual(listed["decisions"], [])
        self.assertEqual(listed["asked_to_compare"][0]["decision"], self.decision.code)
        seen = self.call(self.anna, "get_shared_decision", decision=self.decision.code)
        for secret in PRIVATE:
            self.assertNotIn(secret, json.dumps(seen), secret)
        self.call(
            self.anna,
            "prefer_option",
            decision=self.decision.code,
            option_id=self.italy.pk,
            comment="Trains",
        )
        made = self.call(
            self.anna, "suggest_option", decision=self.decision.code, title="Made-up coast"
        )
        self.assertEqual(OptionPreference.objects.get().comment, "Trains")
        # The owner's tools don't open it for a guest.
        code = self.decision.code
        self.refused(self.anna, "get_decision", decision=code)
        self.refused(self.anna, "choose_option", decision=code, option_id=self.italy.pk)
        self.refused(self.anna, "update_option", decision=code, option_id=self.italy.pk, title="x")
        self.refused(self.anna, "add_option", decision=code, title="Sneaked in")
        self.refused(self.anna, "share_decision", decision=code, usernames=["cyprian"])
        self.refused(
            self.anna,
            "answer_option_suggestion",
            decision=code,
            suggestion_id=made["suggested"]["id"],
            add=True,
        )
        done = self.call(
            self.jody,
            "answer_option_suggestion",
            decision=code,
            suggestion_id=made["suggested"]["id"],
            add=True,
        )
        self.assertEqual(done["suggestion"]["status"], "taken")

    def test_a_former_guest_and_a_stranger_reach_nothing(self):
        self.ask()
        decide_share.stop(self.jody, self.decision)
        code = self.decision.code
        for who in (self.anna, self.zed):
            self.assertEqual(self.call(who, "list_decisions")["asked_to_compare"], [])
            self.refused(who, "get_shared_decision", decision=code)
            self.refused(who, "prefer_option", decision=code, option_id=self.italy.pk)
            self.refused(who, "suggest_option", decision=code, title="Another")
            self.refused(who, "get_decision", decision=code)


class AfterTheLiveTestTests(ShareBase):
    def test_the_person_asked_sees_it_on_home_and_in_the_menu_until_they_answer(self):
        from travel import dashboard

        self.ask(self.anna, self.cy)
        waiting = [a for a in dashboard.actions(self.anna) if a.kind == "compare"]
        self.assertEqual(len(waiting), 1)
        self.assertIn("Spring: where?", waiting[0].text)
        self.assertEqual(waiting[0].url, self.page)
        self.assertEqual([d.pk for d in decide_share.waiting(self.anna)], [self.decision.pk])
        self.assertEqual(decide_share.waiting(self.zed), [])
        # Answered, or stopped: nothing waits.
        decide_share.prefer(self.anna, self.decision, self.italy.pk)
        self.assertEqual(decide_share.waiting(self.anna), [])
        self.assertEqual([a for a in dashboard.actions(self.anna) if a.kind == "compare"], [])
        decide_share.stop(self.jody, self.decision, self.cy)
        self.assertEqual(decide_share.waiting(self.cy), [])

    def test_a_guest_never_learns_how_many_answered_at_any_point(self):
        self.ask(self.anna, self.cy)
        decide_share.prefer(self.cy, self.decision, self.italy.pk, "Made-up why")
        before = json.dumps(decide_share.view(self.decision, self.anna))
        decide_share.prefer(self.anna, self.decision, self.italy.pk)
        after = json.dumps(decide_share.view(self.decision, self.anna))
        decide.choose(self.jody, self.italy)
        chosen = json.dumps(decide_share.view(self.decision, self.anna))
        for seen in (before, after, chosen):
            self.assertNotIn("preferred", seen.replace("your_preference", ""))
            self.assertNotIn("Made-up why", seen)
        # The owner sees who said what.
        said = decide_share.for_owner(self.decision)["preferences"]
        self.assertEqual(sorted(p["name"] for p in said), ["anna", "cyprian"])

    def test_the_stays_a_choice_made_are_not_a_clash_with_it(self):
        self.assertEqual(decide.checks(self.jody, self.decision, self.italy)["clashes"], [])
        decide.choose(self.jody, self.italy)
        self.decision.refresh_from_db()
        self.assertEqual(decide.checks(self.jody, self.decision, self.italy)["clashes"], [])
        # A stay made some other way, on the same nights, still is one.
        first = self.italy.stops.order_by("position").first()
        legs = decide.schedule(self.decision, self.italy.stops.all())
        make_stay(self.jody.person, make_place("Elsewhere"), legs[0].start, legs[0].end)
        self.assertTrue(first and decide.checks(self.jody, self.decision, self.italy)["clashes"])

    def test_the_decide_tab_is_marked_without_a_number(self):
        from travel import nav

        self.ask(self.anna, self.cy)
        built = nav.build("timeline", True, {"plans": (len(decide_share.waiting(self.anna)), "")})
        marks = {t["label"]: t["mark"] for t in built["tabs"]}
        self.assertTrue(marks["Decide"])
        self.assertEqual(sum(marks.values()), 1)
        nobody = nav.build("timeline", True, {"plans": (0, "")})
        self.assertFalse(any(t["mark"] for t in nobody["tabs"]))


@override_settings(AGENT_ENABLED=True)
class InTheAssistantTests(ShareBase):
    """Vee opens what the user was asked to compare, as its page shows it."""

    def talk(self, user, *replies):
        script = Script(*replies)
        with (
            mock.patch("travel.agent._client", return_value=script),
            mock.patch("travel.assistant.launch", side_effect=assistant.answer),
        ):
            turn = assistant.send(user, "Which would suit me?")
        turn.refresh_from_db()
        return turn, json.dumps([sent["messages"] for sent in script.sent])

    def test_it_reads_only_what_the_page_shows(self):
        self.ask(self.anna, self.cy)
        look = use("get_shared_decision", {"decision": self.decision.code})
        turn, sent = self.talk(
            self.anna,
            reply(use("list_decisions", {}), stop="tool_use"),
            reply(look, stop="tool_use"),
            reply(text("Italy.")),
        )
        self.assertEqual(turn.used, ["list_decisions", "get_shared_decision"])
        self.assertIn("Italy", sent)
        for secret in PRIVATE:
            self.assertNotIn(secret, sent, secret)

    def test_not_asked_or_no_longer_asked(self):
        self.ask()
        decide_share.stop(self.jody, self.decision)
        for who in (self.anna, self.zed):
            for tool in ("get_shared_decision", "prefer_option"):
                arguments = {"decision": self.decision.code, "option_id": self.italy.pk}
                said, failed = assistant._run_tool(who, tool, arguments, "assistant:1")
                self.assertTrue(failed)
                self.assertNotIn("Italy", said)

    def test_a_pick_has_an_undo(self):
        self.ask()
        mine = OptionPreference.objects.filter(user=self.anna)

        def pick(option, **more):
            arguments = {"decision": self.decision.code, "option_id": option.pk, **more}
            turn, _sent = self.talk(
                self.anna, reply(use("prefer_option", arguments), stop="tool_use"),
                reply(text("Done.")),
            )  # fmt: skip
            state = assistant.state(self.anna, turn.chat_id)
            return state["turns"][-1]["changes"][0]

        first = pick(self.italy, comment="Trains")
        self.assertEqual((first["kind"], first["label"]), ("preference", "Italy"))
        second = pick(self.spain)
        self.assertEqual(mine.get().option, self.spain)
        with self.assertRaises(services.ServiceError):  # the later one first
            assistant.undo(self.anna, first["id"])
        assistant.undo(self.anna, second["id"])
        self.assertEqual((mine.get().option, mine.get().comment), (self.italy, "Trains"))
        assistant.undo(self.anna, first["id"])
        self.assertFalse(mine.exists())

    def test_the_log_forgets_with_the_access_and_undo_gives_none_back(self):
        self.ask()
        decide_share.prefer(self.anna, self.decision, self.italy.pk)
        decide_share.prefer(self.anna, self.decision, self.spain.pk)
        change = Change.objects.filter(user=self.anna).first()
        self.decision.status = "dropped"
        self.decision.save()
        with self.assertRaises(services.ServiceError):
            services.undo(self.anna, change)
        change.refresh_from_db()
        self.assertIsNone(change.undone_at)
        decide_share.stop(self.jody, self.decision)
        self.assertFalse(Change.objects.filter(user=self.anna).exists())

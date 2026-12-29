"""The rest of what an assistant can do through the connector: run a group
trip, decide who follows the user, What's on, and tidy up to-dos, contacts,
trips, decisions and boards. Each is held to the web app's own rules."""

from datetime import timedelta

from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone

from travel import board as boards
from travel import decide, group, mcp, whatson
from travel.models import Finding, Follow, Person, Stay, Trip
from travel.models_assistant import TripAsk, TripProposal
from travel.models_decide import Decision
from travel.models_group import TripIdea, TripMember, TripStop

from .factories import (
    follow,
    invite_to,
    make_booking,
    make_contact,
    make_group_trip,
    make_place,
    make_stay,
    make_stop,
    make_user,
)


class Base(TestCase):
    def setUp(self):
        self.maya, self.ines, self.vera = make_user("maya"), make_user("ines"), make_user("vera")
        for u in (self.maya, self.ines, self.vera):
            u.email = f"{u.username}@example.com"
            u.save(update_fields=["email"])
        self.trip = make_group_trip(self.maya, members=[self.ines], viewers=[self.vera])
        self.fes = make_place("Fes", 34.03, -5.0, "MA")

    def call(self, user, tool, /, scopes=("read", "write"), **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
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


class GroupTripTests(Base):
    def test_a_private_trip_becomes_a_group_trip_with_its_stays_as_stops(self):
        with override_settings(BILLING_ENABLED=False):
            trip = Trip.objects.create(owner=self.ines, title="Lisbon")
            make_stay(self.ines.person, make_place("Lisbon", 38.72, -9.14, "PT"), trip=trip)
            seen = self.call(self.ines, "start_group_trip", trip_id=trip.pk, dry_run=True)
            self.assertTrue(seen["dry_run"])
            trip.refresh_from_db()
            self.assertFalse(trip.shared)
            made = self.call(self.ines, "start_group_trip", trip_id=trip.pk)
        self.assertEqual((made["saved"], made["stops"]), ("group trip", 1))
        self.assertEqual(group.role(self.ines, Trip.objects.get(pk=trip.pk)), "organiser")
        # Someone else's trip is not there to start.
        self.assertTrue(self.failed(self.call(self.maya, "start_group_trip", trip_id=trip.pk)))

    def test_stops_are_changed_moved_and_removed_at_the_right_role(self):
        code = self.trip.code
        first = make_stop(self.trip, added_by=self.maya)
        second = make_stop(self.trip, self.fes, added_by=self.ines, position=1)
        changed = self.call(
            self.ines,
            "change_group_stop",
            code=code,
            stop_id=second.pk,
            start_date="2027-03-11",
            end_date="2027-03-14",
            notes="By train",
        )
        self.assertEqual(changed["saved"], "stop")
        second.refresh_from_db()
        self.assertEqual((str(second.start_date), second.notes), ("2027-03-11", "By train"))
        # A member can't change the organiser's stop, or reorder the route.
        for arguments in ({"stop_id": first.pk, "notes": "x"}, {"stop_id": second.pk}):
            reply = self.call(
                self.ines, "change_group_stop", code=code, action="change", **arguments
            ) if "notes" in arguments else self.call(
                self.ines, "change_group_stop", code=code, action="move_up", **arguments
            )  # fmt: skip
            self.assertTrue(self.failed(reply), reply)
        moved = self.call(
            self.maya, "change_group_stop", code=code, stop_id=second.pk, action="move_up"
        )
        self.assertEqual(moved["order"][0], str(self.fes))
        self.call(self.ines, "change_group_stop", code=code, stop_id=second.pk, action="delete")
        self.assertFalse(TripStop.objects.filter(pk=second.pk).exists())

    def test_tasks_are_deleted_and_ideas_settled(self):
        code = self.trip.code
        task = self.call(self.ines, "save_group_task", code=code, title="Book the riad")
        gone = self.call(self.ines, "save_group_task", code=code, task_id=task["id"], delete=True)
        self.assertEqual(gone["deleted"], "task")
        self.assertFalse(self.trip.tasks.exists())
        idea = self.call(self.ines, "save_group_idea", code=code, title="Fes", place="Fes")
        # Only the organiser puts an idea on the route.
        refused = self.call(
            self.ines, "save_group_idea", code=code, idea_id=idea["id"], decision="accept"
        )
        self.assertTrue(self.failed(refused))
        done = self.call(
            self.maya, "save_group_idea", code=code, idea_id=idea["id"], decision="accept"
        )
        self.assertEqual(done["stop"]["place"], str(self.fes))
        other = self.call(self.ines, "save_group_idea", code=code, title="A desert night")
        self.call(self.ines, "save_group_idea", code=code, idea_id=other["id"], decision="drop")
        self.assertEqual(TripIdea.objects.get(pk=other["id"]).status, "dropped")
        self.call(self.maya, "save_group_idea", code=code, idea_id=other["id"], decision="reopen")
        self.assertEqual(TripIdea.objects.get(pk=other["id"]).status, "open")

    def test_the_organiser_manages_members_and_others_cannot(self):
        code = self.trip.code
        refused = self.call(
            self.ines, "manage_group_member", code=code, username="vera", action="remove"
        )
        self.assertTrue(self.failed(refused))
        self.call(
            self.maya, "manage_group_member", code=code, username="vera", action="make_member"
        )
        self.assertEqual(group.role(self.vera, self.trip), "member")
        seen = self.call(
            self.maya,
            "manage_group_member",
            code=code,
            username="vera",
            action="remove",
            dry_run=True,
        )
        self.assertTrue(seen["dry_run"])
        self.assertTrue(group.can_view(self.vera, self.trip))
        self.call(self.maya, "manage_group_member", code=code, username="vera", action="remove")
        self.assertFalse(group.can_view(self.vera, Trip.objects.get(pk=self.trip.pk)))
        # An invitation shows to the organiser, and can be cancelled.
        self.call(self.maya, "invite_to_group_trip", code=code, email="new@example.com")
        waiting = self.call(self.maya, "get_group_trip", code=code)["invitations_waiting"]
        self.assertEqual(waiting[0]["to"], "new@example.com")
        self.assertNotIn("invitations_waiting", self.call(self.ines, "get_group_trip", code=code))
        self.call(
            self.maya,
            "manage_group_member",
            code=code,
            invitation_id=waiting[0]["invitation_id"],
            action="cancel_invitation",
        )
        self.assertFalse(group.pending(self.trip).exists())
        self.call(self.maya, "manage_group_member", code=code, username="ines", action="hand_over")
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.owner, self.ines)

    def test_leaving_and_ending(self):
        code = self.trip.code
        # The organiser can't just leave.
        self.assertTrue(self.failed(self.call(self.maya, "leave_group_trip", code=code)))
        # A member can't end it for everyone.
        refused = self.call(self.ines, "leave_group_trip", code=code, end_for_everyone=True)
        self.assertTrue(self.failed(refused))
        self.assertEqual(self.call(self.ines, "leave_group_trip", code=code)["saved"], "left")
        self.assertFalse(group.can_view(self.ines, Trip.objects.get(pk=self.trip.pk)))
        ended = self.call(self.maya, "leave_group_trip", code=code, end_for_everyone=True)
        self.assertEqual(ended["saved"], "ended")
        self.trip.refresh_from_db()
        self.assertFalse(self.trip.shared)

    def test_a_booking_is_shown_to_the_group_only_with_the_budget_scope(self):
        code = self.trip.code
        booking = make_booking(self.ines, starts_at=timezone.now() + timedelta(days=30))
        denied = self.call(self.ines, "share_group_booking", code=code, booking_id=booking.pk)
        self.assertTrue(self.failed(denied))
        scopes = ("read", "write", "budget")
        shared = self.call(
            self.ines,
            "share_group_booking",
            scopes=scopes,
            code=code,
            booking_id=booking.pk,
            for_usernames=["maya"],
        )
        self.assertEqual(shared["saved"], "shared")
        booking.refresh_from_db()
        self.assertTrue(booking.shared_with_group)
        # Not someone else's booking.
        other = self.call(
            self.maya, "share_group_booking", scopes=scopes, code=code, booking_id=booking.pk
        )
        self.assertTrue(self.failed(other))
        self.call(
            self.ines,
            "share_group_booking",
            scopes=scopes,
            code=code,
            booking_id=booking.pk,
            share=False,
        )
        booking.refresh_from_db()
        self.assertFalse(booking.shared_with_group)

    def test_a_proposal_is_listed_and_decided(self):
        code = self.trip.code
        said = group.post(self.ines, self.trip, "@Vee add Fes")
        asked = TripAsk.objects.create(trip=self.trip, asker=self.ines, message=said)
        proposal = TripProposal.objects.create(
            ask=asked,
            action="add_stop",
            arguments={"place_id": self.fes.pk},
            summary="Add Fes to the route",
        )
        waiting = self.call(self.maya, "get_group_trip", code=code)["proposals_waiting"]
        self.assertEqual(
            waiting,
            [{"id": proposal.pk, "summary": "Add Fes to the route", "you_can_approve": True}],
        )
        refused = self.call(
            self.vera, "answer_group_proposal", code=code, proposal_id=proposal.pk, approve=True
        )
        self.assertTrue(self.failed(refused))
        self.call(
            self.ines, "answer_group_proposal", code=code, proposal_id=proposal.pk, approve=False
        )
        proposal.refresh_from_db()
        self.assertEqual((proposal.status, proposal.decided_by), ("declined", self.ines))
        self.assertFalse(self.call(self.maya, "get_group_trip", code=code)["proposals_waiting"])

    def test_a_message_is_deleted_by_its_author(self):
        code = self.trip.code
        said = self.call(self.ines, "post_group_message", code=code, text="Wrong trip, sorry")
        refused = self.call(self.vera, "delete_group_message", code=code, message_id=said["id"])
        self.assertTrue(self.failed(refused))
        self.call(self.ines, "delete_group_message", code=code, message_id=said["id"])
        self.assertTrue(self.trip.messages.get(pk=said["id"]).deleted_at)


class FollowTests(Base):
    def test_requests_followers_and_levels(self):
        follow(self.ines, self.maya, approved=False)
        follow(self.vera, self.maya, level="location")
        follow(self.maya, self.vera)
        seen = self.call(self.maya, "list_follows", scopes=("read",))
        self.assertEqual([r["username"] for r in seen["requests_waiting"]], ["ines"])
        self.assertEqual([(f["username"], f["sees"]) for f in seen["followers"]],
                         [("vera", "location")])  # fmt: skip
        self.assertEqual(seen["you_follow"][0]["status"], "approved")
        request = seen["requests_waiting"][0]["follow_id"]
        # Someone else can't approve Maya's follower.
        refused = self.call(self.vera, "set_follower_access", follow_id=request, level="full")
        self.assertTrue(self.failed(refused))
        preview = self.call(
            self.maya, "set_follower_access", follow_id=request, level="busy", dry_run=True
        )
        self.assertTrue(preview["dry_run"])
        self.assertEqual(Follow.objects.get(pk=request).status, "requested")
        mail.outbox.clear()
        done = self.call(self.maya, "set_follower_access", follow_id=request, level="busy")
        self.assertEqual((done["saved"], done["sees"]), ("approved", "busy"))
        self.assertEqual(len(mail.outbox), 1)  # Ines is told
        again = self.call(self.maya, "set_follower_access", follow_id=request, level="details")
        self.assertEqual(again["saved"], "level")
        self.assertEqual(Follow.objects.get(pk=request).level, "details")
        bad = self.call(self.maya, "set_follower_access", follow_id=request, level="everything")
        self.assertTrue(self.failed(bad))

    def test_asking_to_follow_says_the_same_whoever_exists(self):
        mail.outbox.clear()
        known = self.call(self.ines, "follow_someone", who="maya")
        unknown = self.call(self.ines, "follow_someone", who="nobody-here")
        self.assertEqual(known["note"], unknown["note"])
        self.assertTrue(Follow.objects.filter(follower=self.ines, followed=self.maya).exists())
        self.assertEqual(len(mail.outbox), 1)
        self.call(self.ines, "follow_someone", who="maya")  # asking twice sends nothing new
        self.assertEqual(len(mail.outbox), 1)
        self.assertTrue(self.failed(self.call(self.ines, "follow_someone", who="ines")))
        dry = self.call(self.vera, "follow_someone", who="maya", dry_run=True)
        self.assertTrue(dry["dry_run"])
        self.assertFalse(Follow.objects.filter(follower=self.vera).exists())

    def test_either_side_ends_a_follow_and_nobody_else(self):
        f = follow(self.ines, self.maya)
        self.assertTrue(self.failed(self.call(self.vera, "remove_follow", follow_id=f.pk)))
        gone = self.call(self.maya, "remove_follow", follow_id=f.pk)
        self.assertEqual(gone["was"], "a follower")
        g = follow(self.ines, self.vera)
        self.assertEqual(self.call(self.ines, "remove_follow", follow_id=g.pk)["was"], "followed")
        self.assertFalse(Follow.objects.exists())

    def test_a_contact_is_renamed_and_deleted_with_their_stays(self):
        lian = make_contact(self.maya)
        make_stay(lian)
        self.assertTrue(self.failed(self.call(self.ines, "update_contact", id=lian.pk, name="X")))
        saved = self.call(self.maya, "update_contact", id=lian.pk, name="Lian B", notes="Brother")
        self.assertEqual(saved["person"]["name"], "Lian B")
        dry = self.call(self.maya, "update_contact", id=lian.pk, delete=True, dry_run=True)
        self.assertIn("1 stay", dry["would"])
        self.assertTrue(Person.objects.filter(pk=lian.pk).exists())
        self.call(self.maya, "update_contact", id=lian.pk, delete=True)
        self.assertFalse(Stay.objects.filter(person_id=lian.pk).exists())
        # The user's own person is not a contact.
        own = self.call(self.maya, "update_contact", id=self.maya.person.pk, delete=True)
        self.assertTrue(self.failed(own))


class WhatsOnTests(Base):
    def setUp(self):
        super().setUp()
        today = timezone.localdate()
        self.day = today + timedelta(days=20)
        self.stay = make_stay(self.maya.person, self.fes, self.day, self.day + timedelta(days=5))
        make_stay(self.ines.person, self.fes, self.day, self.day + timedelta(days=5))

    def add(self, user, **arguments):
        data = {"place": "Fes", "starts": self.day.isoformat(), **arguments}
        return self.call(user, "add_whats_on", **data)

    def test_an_event_needs_a_link_and_shows_to_others_in_town(self):
        self.assertTrue(self.failed(self.add(self.ines, title="Sacred music", kind="music")))
        made = self.add(
            self.ines, title="Sacred music", kind="music", link="https://example.com/fes"
        )
        self.assertEqual(made["action"], "create")
        seen = self.call(self.maya, "whats_on", scopes=("read",))
        self.assertEqual(seen["places"][0]["stay_id"], self.stay.pk)
        self.assertEqual([e["title"] for e in seen["places"][0]["events"]], ["Sacred music"])
        by_place = self.call(
            self.maya, "whats_on", scopes=("read",), place="Fes", start=self.day.isoformat()
        )
        self.assertEqual(len(by_place["places"][0]["events"]), 1)
        # Only its owner takes it down.
        event = made["event"]["id"]
        self.assertTrue(self.failed(self.call(self.maya, "remove_whats_on", id=event)))
        self.call(self.ines, "remove_whats_on", id=event)
        self.assertFalse(self.call(self.maya, "whats_on", place="Fes",
                                   start=self.day.isoformat())["places"][0]["events"])  # fmt: skip

    def test_a_meetup_for_friends_is_hidden_from_strangers_and_joined_by_friends(self):
        dry = self.add(self.ines, title="Rooftop tea", kind="meetup", dry_run=True)
        self.assertTrue(dry["dry_run"])
        made = self.add(self.ines, title="Rooftop tea", kind="meetup", audience="friends")
        meetup = made["event"]["id"]
        self.assertEqual(self.call(self.maya, "whats_on")["places"][0]["events"], [])
        self.assertTrue(self.failed(self.call(self.maya, "join_meetup", id=meetup)))
        follow(self.maya, self.ines)
        self.assertEqual(self.call(self.maya, "join_meetup", id=meetup)["saved"], "in")
        row = self.call(self.ines, "whats_on")["places"][0]["events"][0]
        self.assertEqual((row["people_in"], row["who_is_in"]), (1, [self.maya.person.name]))
        self.assertEqual(
            self.call(self.maya, "join_meetup", id=meetup, join=False)["saved"], "not in"
        )
        # A host can't join their own.
        self.assertTrue(self.failed(self.call(self.ines, "join_meetup", id=meetup)))

    def test_liked_kinds_replace_the_list(self):
        saved = self.call(self.maya, "set_event_kinds", kinds=["music", "meetup", "nonsense"])
        self.assertEqual(saved["kinds_you_like"], ["music"])
        self.assertEqual(whatson.likes(self.maya), ["music"])


class TidyTests(Base):
    def test_a_todo_is_ticked_off_dismissed_and_reopened_by_its_owner(self):
        item = Finding.objects.create(
            user=self.maya, key="k", title="Renew passport", checked_at=timezone.now()
        )
        self.assertTrue(self.failed(self.call(self.ines, "close_todo", id=item.pk, action="done")))
        self.assertEqual(self.call(self.maya, "close_todo", id=item.pk, action="done")["saved"],
                         "done")  # fmt: skip
        self.assertEqual(self.call(self.maya, "list_todo")["findings"], [])
        self.call(self.maya, "close_todo", id=item.pk, action="reopen")
        self.assertEqual(len(self.call(self.maya, "list_todo")["findings"]), 1)
        self.assertTrue(self.failed(self.call(self.maya, "close_todo", id=item.pk, action="x")))

    def test_a_trip_is_deleted_and_its_stays_kept(self):
        trip = Trip.objects.create(owner=self.ines, title="Lisbon")
        stay = make_stay(self.ines.person, trip=trip)
        self.assertTrue(self.failed(self.call(self.maya, "delete_trip", id=trip.pk)))
        dry = self.call(self.ines, "delete_trip", id=trip.pk, dry_run=True)
        self.assertIn("1 stay", dry["would"])
        self.assertEqual(self.call(self.ines, "delete_trip", id=trip.pk)["stays_kept"], 1)
        self.assertTrue(Stay.objects.filter(pk=stay.pk, trip__isnull=True).exists())
        # A group trip is ended first.
        self.assertTrue(self.failed(self.call(self.maya, "delete_trip", id=self.trip.pk)))
        self.assertTrue(Trip.objects.filter(pk=self.trip.pk).exists())

    def test_an_options_stops_are_edited_and_a_decision_dropped_and_reopened(self):
        made = self.call(
            self.maya,
            "save_decision",
            title="Where in March?",
            start_date="2027-03-01",
            end_date="2027-03-20",
        )
        code = made["decision"]["code"]
        make_place("Rabat", 34.02, -6.83, "MA")
        option = self.call(
            self.maya,
            "add_option",
            decision=code,
            title="Morocco",
            stops=[{"place": "Fes", "nights": 4}],
        )["option"]
        added = self.call(
            self.maya,
            "change_option_stops",
            decision=code,
            option_id=option["id"],
            action="add",
            place="Rabat",
            nights=3,
        )
        stops = added["option"]["stops"]
        self.assertEqual([s["given_nights"] for s in stops], [4, 3])
        self.call(
            self.maya,
            "change_option_stops",
            decision=code,
            option_id=option["id"],
            action="change",
            stop_id=stops[1]["id"],
            nights=5,
        )
        moved = self.call(
            self.maya,
            "change_option_stops",
            decision=code,
            option_id=option["id"],
            action="move_up",
            stop_id=stops[1]["id"],
        )
        self.assertEqual([s["given_nights"] for s in moved["option"]["stops"]], [5, 4])
        left = self.call(
            self.maya,
            "change_option_stops",
            decision=code,
            option_id=option["id"],
            action="remove",
            stop_id=stops[0]["id"],
        )
        self.assertEqual(len(left["option"]["stops"]), 1)
        # Not someone else's decision.
        other = self.call(self.ines, "set_decision_state", decision=code, action="drop")
        self.assertTrue(self.failed(other))
        self.call(self.maya, "set_decision_state", decision=code, action="drop")
        self.assertEqual(Decision.objects.get(code=code).status, "dropped")
        self.call(self.maya, "set_decision_state", decision=code, action="pick_up")
        self.assertEqual(Decision.objects.get(code=code).status, "open")
        decision = decide.get_decision(self.maya, code)
        decide.choose(self.maya, decide.options_of(decision)[0])
        undone = self.call(self.maya, "set_decision_state", decision=code, action="undo_choice")
        self.assertEqual(undone["stays_removed"], 1)
        self.assertEqual(Decision.objects.get(code=code).status, "open")

    def test_a_board_is_paused_resumed_and_closed_by_its_owner(self):
        board, _token = boards.create(self.maya, "Japan", "Concierge")
        invite_to(self.maya, "boards")
        invite_to(self.ines, "boards")
        refused = self.call(self.ines, "set_board_state", board=board.pk, state="paused")
        self.assertTrue(self.failed(refused))
        self.call(self.maya, "set_board_state", board=board.pk, state="paused")
        board.refresh_from_db()
        self.assertTrue(board.paused)
        self.call(self.maya, "set_board_state", board=board.pk, state="on")
        board.refresh_from_db()
        self.assertFalse(board.paused)
        self.call(self.maya, "set_board_state", board=board.pk, state="closed")
        board.refresh_from_db()
        self.assertTrue(board.closed_at)
        again = self.call(self.maya, "set_board_state", board=board.pk, state="on")
        self.assertTrue(self.failed(again))


class ScopeTests(Base):
    def test_no_new_tool_changes_anything_with_only_the_read_scope(self):
        listed = mcp.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, self.maya, {"read"}
        )
        names = {t["name"] for t in listed["result"]["tools"]}
        self.assertLessEqual({"list_follows", "whats_on"}, names)
        for name in (
            "start_group_trip", "change_group_stop", "manage_group_member", "leave_group_trip",
            "share_group_booking", "answer_group_proposal", "delete_group_message",
            "follow_someone", "set_follower_access", "remove_follow", "update_contact",
            "close_todo", "delete_trip", "change_option_stops", "set_decision_state",
            "set_board_state", "add_whats_on", "join_meetup", "remove_whats_on",
            "set_event_kinds",
        ):  # fmt: skip
            self.assertNotIn(name, names)
            self.assertIn(name, mcp.TOOLS)
        self.assertEqual(TripMember.objects.filter(trip=self.trip).count(), 3)

"""Group trips (H): every action for every kind of person, and what members
may and may not see. The rules themselves are in travel/group.py."""

import json
from datetime import date, timedelta
from decimal import Decimal

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import group, group_assistant, mcp, overlaps
from travel.models import Booking, Expense, Stay, Trip
from travel.models_group import (
    Block,
    MessageReport,
    TripIdea,
    TripMember,
    TripMessage,
    TripStop,
    TripTask,
)

from . import pages
from .factories import (
    follow,
    make_booking,
    make_group_trip,
    make_place,
    make_stay,
    make_stop,
    make_user,
)

ROLES = ("organiser", "member", "viewer", "invited", "left", "stranger")
OK, NO, GONE = "ok", 403, 404


class Base(TestCase):
    def setUp(self):
        self.maya = make_user("maya")
        self.ines = make_user("ines")
        self.tomas = make_user("tomas")
        self.vera = make_user("vera")  # view only
        self.ivan = make_user("ivan")  # invited, hasn't answered
        self.lena = make_user("lena")  # was a member, left
        self.sam = make_user("sam")  # nothing to do with the trip
        self.trip = make_group_trip(
            self.maya, members=[self.ines, self.tomas, self.lena], viewers=[self.vera]
        )
        TripMember.objects.filter(user=self.lena).update(status="left")
        self.invitation = TripMember.objects.create(
            trip=self.trip, user=self.ivan, role="member", status="invited", invited_by=self.maya
        )
        self.people = {
            "organiser": self.maya,
            "member": self.ines,
            "viewer": self.vera,
            "invited": self.ivan,
            "left": self.lena,
            "stranger": self.sam,
        }
        self.url = reverse("travel:group_trip", args=[self.trip.code])
        self.marrakesh = make_place("Marrakesh", 31.63, -7.98, "MA")

    def fresh(self):
        return Trip.objects.get(pk=self.trip.pk)

    def member(self, user):
        return TripMember.objects.get(trip=self.trip, user=user)

    def do(self, user, action, **data):
        self.client.force_login(user)
        return pages.post_page(self.client, self.url, {"do": action, **data})


class RoleTests(Base):
    def test_roles(self):
        expected = {
            "organiser": "organiser",
            "member": "member",
            "viewer": "viewer",
            "invited": None,
            "left": None,
            "stranger": None,
        }
        for who, role in expected.items():
            self.assertEqual(group.role(self.people[who], self.fresh()), role, who)

    def test_a_private_trip_has_no_roles(self):
        Trip.objects.filter(pk=self.trip.pk).update(shared=False)
        for who in ROLES:
            self.assertIsNone(group.role(self.people[who], self.fresh()), who)
            self.client.force_login(self.people[who])
            self.assertEqual(self.client.get(self.url).status_code, 404, who)

    def test_permission_functions(self):
        table = {
            # role: view, post, edit route, manage
            "organiser": (True, True, True, True),
            "member": (True, True, True, False),
            "viewer": (True, False, False, False),
            "invited": (False, False, False, False),
            "left": (False, False, False, False),
            "stranger": (False, False, False, False),
        }
        for who, want in table.items():
            user, trip = self.people[who], self.fresh()
            got = (
                group.can_view(user, trip),
                group.can_post(user, trip),
                group.can_edit_route(user, trip),
                group.can_manage(user, trip),
            )
            self.assertEqual(got, want, who)

    def test_pages_open_only_for_people_on_the_trip(self):
        stop = make_stop(self.trip, self.marrakesh, added_by=self.maya)
        task = TripTask.objects.create(trip=self.trip, title="Riad", created_by=self.maya)
        urls = {
            "trip": self.url,
            "people": reverse("travel:group_people", args=[self.trip.code]),
            "me": reverse("travel:group_me", args=[self.trip.code]),
            "stop": reverse("travel:group_stop_edit", args=[self.trip.code, stop.pk]),
            "task": reverse("travel:group_task_edit", args=[self.trip.code, task.pk]),
        }
        want = {
            "organiser": {"trip": 200, "people": 200, "me": 200, "stop": 200, "task": 200},
            "member": {"trip": 200, "people": 200, "me": 200, "stop": 302, "task": 302},
            "viewer": {"trip": 200, "people": 200, "me": 200, "stop": 302, "task": 302},
        }
        for who in ROLES:
            self.client.force_login(self.people[who])
            for name, url in urls.items():
                code = self.client.get(url).status_code
                self.assertEqual(code, want.get(who, {}).get(name, 404), f"{who} {name}")

    def test_numbers_in_links_do_not_work(self):
        self.client.force_login(self.maya)
        self.assertEqual(self.client.get(f"/trips/{self.trip.pk}/group/").status_code, 404)

    def test_signed_out_goes_to_sign_in(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)


class ActionMatrixTests(Base):
    """Every action on the trip page, tried by every kind of person."""

    def setUp(self):
        super().setUp()
        self.stop = make_stop(self.trip, self.marrakesh, added_by=self.ines)
        self.task = TripTask.objects.create(trip=self.trip, title="Riad", created_by=self.ines)
        self.idea = TripIdea.objects.create(
            trip=self.trip, title="Desert", place=self.marrakesh, added_by=self.ines
        )
        self.message = TripMessage.objects.create(trip=self.trip, author=self.ines, body="Hello")
        self.theirs = TripMessage.objects.create(trip=self.trip, author=self.tomas, body="Hi")
        self.place = {
            "stop-place_name": "Fes",
            "stop-place_lat": "34.02",
            "stop-place_lng": "-5.0",
            "stop-place_country": "MA",
        }

    def check(self, action, data, expected, after=None):
        """`expected` maps organiser, member, viewer to OK, NO or GONE; the
        other three must always get 404. `after(user)` says whether it took."""
        for who in ROLES:
            want = expected.get(who, GONE)
            with self.subTest(action=action, who=who):
                sid = self.transaction_savepoint()
                response = self.do(self.people[who], action, **(data() if callable(data) else data))
                if want == OK:
                    self.assertEqual(response.status_code, 302, response.content[:300])
                    if after:
                        self.assertTrue(after(self.people[who]))
                else:
                    self.assertEqual(response.status_code, want)
                    if after:
                        self.assertFalse(after(self.people[who]))
                self.transaction_rollback(sid)

    def transaction_savepoint(self):
        from django.db import transaction

        return transaction.savepoint()

    def transaction_rollback(self, sid):
        from django.db import transaction

        transaction.savepoint_rollback(sid)

    ALL = {"organiser": OK, "member": OK, "viewer": OK}
    TAKE_PART = {"organiser": OK, "member": OK, "viewer": NO}
    ORGANISER = {"organiser": OK, "member": NO, "viewer": NO}

    def test_stop_add(self):
        self.check(
            "stop_add",
            self.place,
            self.TAKE_PART,
            lambda u: TripStop.objects.filter(place__name="Fes", added_by=u).exists(),
        )

    def test_stop_delete(self):
        # ines added it: she and the organiser may; tomas (a member) may not.
        self.check(
            "stop_delete",
            {"id": self.stop.pk},
            self.TAKE_PART,
            lambda u: not TripStop.objects.filter(pk=self.stop.pk).exists(),
        )
        self.assertEqual(self.do(self.tomas, "stop_delete", id=self.stop.pk).status_code, 403)

    def test_stop_move(self):
        make_stop(self.trip, make_place("Fes", 34, -5, "MA"))
        self.check(
            "stop_move",
            {"id": self.stop.pk, "direction": "down"},
            self.ORGANISER,
            lambda u: TripStop.objects.get(pk=self.stop.pk).position == 1,
        )

    def test_stop_going(self):
        self.check(
            "stop_going",
            {"id": self.stop.pk, "going": "0"},
            self.TAKE_PART,
            lambda u: self.stop.people.exists(),
        )

    def test_stop_stay(self):
        self.check(
            "stop_stay",
            {"id": self.stop.pk},
            self.TAKE_PART,
            lambda u: Stay.objects.filter(trip_stop=self.stop, person__user=u).exists(),
        )

    def test_stop_link(self):
        stays = {u.pk: make_stay(u.person, self.marrakesh) for u in self.people.values()}
        for who in ROLES:
            user = self.people[who]
            response = self.do(user, "stop_link", id=self.stop.pk, stay=stays[user.pk].pk)
            want = self.TAKE_PART.get(who, GONE)
            self.assertEqual(response.status_code, 302 if want == OK else want, who)
            linked = Stay.objects.get(pk=stays[user.pk].pk).trip_stop_id == self.stop.pk
            self.assertEqual(linked, want == OK, who)
        # Nobody can link someone else's stay.
        response = self.do(self.maya, "stop_link", id=self.stop.pk, stay=stays[self.sam.pk].pk)
        self.assertEqual(response.status_code, 404)

    def test_task_add(self):
        self.check(
            "task_add",
            {"task-title": "Visas"},
            self.TAKE_PART,
            lambda u: TripTask.objects.filter(title="Visas", created_by=u).exists(),
        )

    def test_task_done(self):
        self.check(
            "task_done",
            {"id": self.task.pk},
            self.TAKE_PART,
            lambda u: TripTask.objects.get(pk=self.task.pk).done_at is not None,
        )

    def test_task_delete(self):
        self.check(
            "task_delete",
            {"id": self.task.pk},
            self.TAKE_PART,  # ines made it
            lambda u: not TripTask.objects.filter(pk=self.task.pk).exists(),
        )
        self.assertEqual(self.do(self.tomas, "task_delete", id=self.task.pk).status_code, 403)

    def test_idea_add(self):
        self.check(
            "idea_add",
            {"idea-title": "Hammam"},
            self.TAKE_PART,
            lambda u: TripIdea.objects.filter(title="Hammam", added_by=u).exists(),
        )

    def test_idea_vote(self):
        self.check(
            "idea_vote",
            {"id": self.idea.pk},
            self.TAKE_PART,
            lambda u: self.idea.voters.filter(pk=u.pk).exists(),
        )

    def test_idea_accept(self):
        self.check(
            "idea_accept",
            {"id": self.idea.pk},
            self.ORGANISER,
            lambda u: TripIdea.objects.get(pk=self.idea.pk).status == "accepted",
        )

    def test_idea_drop(self):
        self.check(
            "idea_drop",
            {"id": self.idea.pk},
            self.TAKE_PART,  # ines suggested it
            lambda u: TripIdea.objects.get(pk=self.idea.pk).status == "dropped",
        )
        self.assertEqual(self.do(self.tomas, "idea_drop", id=self.idea.pk).status_code, 403)

    def test_idea_reopen(self):
        TripIdea.objects.filter(pk=self.idea.pk).update(status="dropped")
        self.check(
            "idea_reopen",
            {"id": self.idea.pk},
            self.ORGANISER,
            lambda u: TripIdea.objects.get(pk=self.idea.pk).status == "open",
        )

    def test_post(self):
        self.check(
            "post",
            {"msg-body": "Shall we?"},
            self.TAKE_PART,
            lambda u: TripMessage.objects.filter(body="Shall we?", author=u).exists(),
        )

    def test_message_delete(self):
        # ines wrote it: she and the organiser may delete it.
        self.check(
            "message_delete",
            {"id": self.message.pk},
            self.TAKE_PART,
            lambda u: TripMessage.objects.get(pk=self.message.pk).deleted_at is not None,
        )
        self.assertEqual(self.do(self.tomas, "message_delete", id=self.message.pk).status_code, 403)

    def test_message_report(self):
        self.check(
            "message_report",
            {"id": self.theirs.pk, "reason": "Rude"},
            self.ALL,
            lambda u: MessageReport.objects.filter(message=self.theirs, reporter=u).exists(),
        )

    def test_block(self):
        self.check(
            "block",
            {"id": self.member(self.tomas).pk},
            self.ALL,
            lambda u: Block.objects.filter(blocker=u, blocked=self.tomas).exists(),
        )

    def test_mute(self):
        self.check(
            "mute",
            {},
            self.ALL,
            lambda u: TripMember.objects.filter(trip=self.trip, user=u, muted=True).exists(),
        )

    def test_booking_share(self):
        bookings = {u.pk: make_booking(u) for u in self.people.values()}
        for who in ROLES:
            user = self.people[who]
            response = self.do(user, "booking_share", id=bookings[user.pk].pk)
            want = self.TAKE_PART.get(who, GONE)
            self.assertEqual(response.status_code, 302 if want == OK else want, who)
            b = Booking.objects.get(pk=bookings[user.pk].pk)
            self.assertEqual(b.shared_with_group, want == OK, who)
            self.assertEqual(b.trip_id, self.trip.pk if want == OK else None, who)
        # Never someone else's booking.
        response = self.do(self.maya, "booking_share", id=bookings[self.sam.pk].pk)
        self.assertEqual(response.status_code, 404)

    def test_member_remove(self):
        self.check(
            "member_remove",
            {"id": self.member(self.tomas).pk},
            self.ORGANISER,
            lambda u: self.member(self.tomas).status == "left",
        )

    def test_member_role(self):
        self.check(
            "member_role",
            {"id": self.member(self.tomas).pk, "role": "viewer"},
            self.ORGANISER,
            lambda u: self.member(self.tomas).role == "viewer",
        )

    def test_member_cancel(self):
        self.check(
            "member_cancel",
            {"id": self.invitation.pk},
            self.ORGANISER,
            lambda u: not TripMember.objects.filter(pk=self.invitation.pk).exists(),
        )

    def test_hand_over(self):
        self.check(
            "hand_over",
            {"id": self.member(self.tomas).pk},
            self.ORGANISER,
            lambda u: self.fresh().owner_id == self.tomas.pk,
        )

    def test_stop_sharing(self):
        self.check("stop_sharing", {}, self.ORGANISER, lambda u: not self.fresh().shared)

    def test_leave(self):
        # The organiser can't walk away from a trip they own.
        for who in ROLES:
            user = self.people[who]
            response = self.do(user, "leave")
            if who in ("member", "viewer"):
                self.assertEqual(response.status_code, 302)
                self.assertEqual(self.member(user).status, "left", who)
            elif who == "organiser":
                self.assertEqual(response.status_code, 302)
                self.assertEqual(self.member(user).status, "joined")
            else:
                self.assertEqual(response.status_code, 404, who)

    def test_invite(self):
        url = reverse("travel:group_people", args=[self.trip.code])
        for who in ROLES:
            self.client.force_login(self.people[who])
            response = pages.post_page(
                self.client, url, {"invite-email": f"{who}@example.com", "invite-role": "member"}
            )
            want = {"organiser": 302, "member": 403, "viewer": 403}.get(who, 404)
            self.assertEqual(response.status_code, want, who)
            sent = TripMember.objects.filter(email=f"{who}@example.com").exists()
            self.assertEqual(sent, who == "organiser", who)

    def test_edit_forms(self):
        stop_url = reverse("travel:group_stop_edit", args=[self.trip.code, self.stop.pk])
        task_url = reverse("travel:group_task_edit", args=[self.trip.code, self.task.pk])
        for who in ROLES:
            user = self.people[who]
            self.client.force_login(user)
            want = 302 if who in ("organiser", "member") else 403 if who == "viewer" else 404
            data = {**self.place, "stop-notes": f"by {who}", "stop-place_id": self.marrakesh.pk}
            self.assertEqual(pages.post_page(self.client, stop_url, data).status_code, want, who)
            data = {"task-title": f"Riad {who}"}
            self.assertEqual(pages.post_page(self.client, task_url, data).status_code, want, who)
        # Another member, who didn't add them, can't.
        self.client.force_login(self.tomas)
        got = self.client.get(stop_url, follow=True)
        self.assertEqual(
            got.request["PATH_INFO"],
            reverse("travel:group_stop", args=[self.trip.code, self.stop.pk]),
        )
        self.assertContains(got, "can change this")
        self.assertEqual(
            pages.post_page(self.client, task_url, {"task-title": "x"}).status_code, 403
        )

    def test_me(self):
        url = reverse("travel:group_me", args=[self.trip.code])
        for who in ROLES:
            self.client.force_login(self.people[who])
            response = pages.post_page(self.client, url, {"me-budget_level": "middle"})
            want = 302 if who in ("organiser", "member", "viewer") else 404
            self.assertEqual(response.status_code, want, who)

    def test_unknown_action_and_other_trips_items(self):
        self.assertEqual(self.do(self.maya, "nonsense").status_code, 404)
        other = make_group_trip(self.sam, "Elsewhere")
        stop = make_stop(other, self.marrakesh)
        task = TripTask.objects.create(trip=other, title="Theirs")
        message = TripMessage.objects.create(trip=other, author=self.sam, body="Private")
        for action, pk in (
            ("stop_delete", stop.pk),
            ("task_delete", task.pk),
            ("task_done", task.pk),
            ("message_delete", message.pk),
            ("message_report", message.pk),
        ):
            self.assertEqual(self.do(self.maya, action, id=pk).status_code, 404, action)
        self.assertTrue(TripStop.objects.filter(pk=stop.pk).exists())
        # A reply can't hang off another trip's message.
        self.do(self.maya, "post", **{"msg-body": "x", "msg-parent": message.pk})
        self.assertFalse(TripMessage.objects.filter(parent=message).exists())


class StartAndInviteTests(Base):
    def setUp(self):
        super().setUp()
        self.private = Trip.objects.create(owner=self.maya, title="Lisbon", notes="my secret notes")
        self.start_url = reverse("travel:group_start", args=[self.private.code])

    def test_start_lists_what_members_see_and_needs_the_tick(self):
        self.client.force_login(self.maya)
        props = pages.props(self.client, self.start_url)
        self.assertEqual(props["sees"], group.MEMBERS_SEE)
        self.assertEqual(props["never"], group.MEMBERS_NEVER_SEE)
        response = pages.post_page(self.client, self.start_url, {"copy_stays": "on"})
        self.assertEqual(response.status_code, 422)
        self.assertFalse(Trip.objects.get(pk=self.private.pk).shared)

    def test_start_copies_stays_as_stops_and_makes_the_owner_organiser(self):
        stay = make_stay(self.maya.person, self.marrakesh, trip=self.private, notes="private")
        self.client.force_login(self.maya)
        response = pages.post_page(
            self.client, self.start_url, {"copy_stays": "on", "understood": "on"}
        )
        self.assertEqual(response.status_code, 302)
        trip = Trip.objects.get(pk=self.private.pk)
        self.assertTrue(trip.shared)
        self.assertEqual(group.role(self.maya, trip), "organiser")
        stop = trip.stops.get()
        self.assertEqual(
            (stop.place, stop.start_date, stop.notes), (stay.place, stay.start_date, "")
        )
        self.assertEqual(Stay.objects.get(pk=stay.pk).trip_stop, stop)

    def test_only_the_owner_can_start(self):
        for user in (self.ines, self.sam):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.start_url).status_code, 404)
            response = pages.post_page(self.client, self.start_url, {"understood": "on"})
            self.assertEqual(response.status_code, 404)
        self.assertFalse(Trip.objects.get(pk=self.private.pk).shared)

    @override_settings(BILLING_ENABLED=True)
    def test_starting_needs_plus_but_joining_does_not(self):
        self.client.force_login(self.maya)
        self.assertFalse(pages.props(self.client, self.start_url)["allowed"])
        response = pages.post_page(self.client, self.start_url, {"understood": "on"})
        self.assertRedirects(response, reverse("travel:pricing"), fetch_redirect_response=False)
        self.assertFalse(Trip.objects.get(pk=self.private.pk).shared)
        with self.assertRaises(group.Denied):
            group.start(self.maya, self.private)
        # ivan is on the free plan and can still accept.
        self.client.force_login(self.ivan)
        url = reverse("travel:group_join", args=[self.invitation.token])
        self.assertEqual(pages.post_page(self.client, url, {}).status_code, 302)
        self.assertEqual(group.role(self.ivan, self.fresh()), "member")

    def test_invite_someone_you_know(self):
        follow(self.sam, self.maya)  # sam follows maya
        self.client.force_login(self.maya)
        url = reverse("travel:group_people", args=[self.trip.code])
        form = pages.props(self.client, url)["form"]
        choices = [c[0] for c in form["fields"]["who"]["choices"]]
        self.assertEqual(choices, ["", str(self.sam.pk)])
        self.sam.email = "sam@example.com"
        self.sam.save()
        response = pages.post_page(
            self.client, url, {"invite-who": self.sam.pk, "invite-role": "viewer"}
        )
        self.assertEqual(response.status_code, 302)
        member = self.member(self.sam)
        self.assertEqual((member.status, member.role), ("invited", "viewer"))
        self.assertIn(member.token, mail.outbox[-1].body)
        self.assertEqual(mail.outbox[-1].to, ["sam@example.com"])
        self.assertIsNone(group.role(self.sam, self.fresh()))

    def test_cannot_invite_a_stranger_by_id(self):
        with self.assertRaises(group.GroupError):
            group.invite_user(self.maya, self.fresh(), self.sam)

    def test_someone_who_blocked_you_cannot_be_invited(self):
        follow(self.sam, self.maya)
        Block.objects.create(blocker=self.sam, blocked=self.maya)
        self.assertNotIn(self.sam, group.invitable(self.maya, self.fresh()))
        with self.assertRaises(group.GroupError):
            group.invite_user(self.maya, self.fresh(), self.sam)
        # And an emailed link from someone they blocked doesn't open.
        member = group.invite_email(self.maya, self.fresh(), "sam@example.com")
        self.client.force_login(self.sam)
        url = reverse("travel:group_join", args=[member.token])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_twelve_people_at_most(self):
        trip = self.fresh()
        used = TripMember.objects.filter(trip=trip).exclude(status="left").count()
        for n in range(group.MAX_MEMBERS - used):
            group.invite_email(self.maya, trip, f"p{n}@example.com")
        with self.assertRaises(group.GroupError):
            group.invite_email(self.maya, trip, "one-too-many@example.com")

    def test_email_link_joins_once(self):
        member = group.invite_email(self.maya, self.fresh(), "new@example.com", "member")
        self.assertIn(member.token, mail.outbox[-1].body)
        url = reverse("travel:group_join", args=[member.token])
        # Someone not signed in sees who invited them and where to sign up or in.
        guest = pages.page(self.client, url)
        self.assertEqual(guest["props"]["invitation"]["trip"], "Morocco")
        self.assertIn("/accounts/signup/?next=", guest["props"]["guest"]["signup"])
        self.assertIsNone(guest["shared"]["user"])
        self.assertEqual(self.client.post(url).status_code, 302)  # accepting needs an account
        self.assertEqual(group.role(self.sam, self.fresh()), None)
        self.client.force_login(self.sam)
        invitation = pages.props(self.client, url)["invitation"]
        self.assertEqual(invitation["trip"], "Morocco")
        self.assertEqual(invitation["by"], "maya")
        self.assertEqual(pages.post_page(self.client, url, {}).status_code, 302)
        self.assertEqual(group.role(self.sam, self.fresh()), "member")
        # The same link is dead now, for sam and for anyone else.
        self.client.force_login(self.lena)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(pages.post_page(self.client, url, {}).status_code, 404)

    @override_settings(SIGNUP_MODE="invite")
    def test_an_invitation_lets_a_newcomer_sign_up_and_lands_them_on_it(self):
        signup = reverse("account_signup")
        self.assertNotContains(self.client.get(signup), 'name="password1"')  # closed to passers-by
        member = group.invite_link(self.maya, self.fresh())  # a link passed on by hand
        url = reverse("travel:group_join", args=[member.token])
        self.assertIsNotNone(pages.props(self.client, url)["guest"])
        self.assertContains(self.client.get(signup), 'name="password1"')
        resp = self.client.post(
            signup,
            {
                "username": "nova",
                "email": "nova@example.com",
                "password1": "a-long-Pass-phrase-91",
                "password2": "a-long-Pass-phrase-91",
            },
        )
        self.assertRedirects(resp, url, fetch_redirect_response=False)
        self.assertIsNone(pages.props(self.client, url)["guest"])  # signed in now: can accept
        self.assertEqual(pages.post_page(self.client, url, {}).status_code, 302)
        nova = Trip.objects.get(pk=self.trip.pk).members.get(user__username="nova")
        self.assertEqual((nova.status, nova.role), ("joined", "member"))
        # Used up: the next visitor can't sign up with it.
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertNotContains(self.client.get(signup), 'name="password1"')

    def test_a_dead_or_personal_invitation_opens_nothing_for_a_guest(self):
        for token in ("nope", self.invitation.token):  # unknown; made for ivan's account
            resp = self.client.get(reverse("travel:group_join", args=[token]))
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/accounts/login/", resp["Location"])
        with override_settings(SIGNUP_MODE="invite"):
            self.assertNotContains(self.client.get(reverse("account_signup")), 'name="password1"')

    def test_only_the_organiser_makes_links_and_they_count_towards_the_limit(self):
        for user in (self.ines, self.vera, self.sam):
            with self.assertRaises(group.Denied):
                group.invite_link(user, self.fresh())
        self.do(self.maya, "member_link")
        link = self.fresh().members.filter(user__isnull=True, email="").get()
        self.client.force_login(self.maya)
        people = pages.props(self.client, reverse("travel:group_people", args=[self.trip.code]))
        self.assertIn(link.token, [p["link"] for p in people["pending"] if p["link"]][0])
        self.client.force_login(self.ines)  # members aren't shown who is invited, or links
        people = pages.props(self.client, reverse("travel:group_people", args=[self.trip.code]))
        self.assertIsNone(people["pending"])

    def test_a_test_account_is_told_why_it_gets_no_link(self):
        self.maya.profile.is_test = True
        self.maya.profile.save()
        answer = self.do(self.maya, "member_link")
        self.assertNotEqual(answer.status_code, 403)
        self.assertFalse(self.fresh().members.filter(user__isnull=True, email="").exists())
        # A reason for the page to show, not a refusal that reads as a broken page.
        with self.assertRaises(group.GroupError) as caught:
            group.invite_link(self.maya, self.fresh())
        self.assertNotIsInstance(caught.exception, group.Denied)
        self.assertIn("test account", str(caught.exception))

    def test_an_emailed_invitation_shows_up_once_the_address_is_confirmed(self):
        from allauth.account.models import EmailAddress

        group.invite_email(self.maya, self.fresh(), "sam@example.com")
        self.assertEqual(list(group.invitations(self.sam)), [])  # anyone can type an address
        EmailAddress.objects.create(user=self.sam, email="sam@example.com", verified=True)
        self.assertEqual([m.trip for m in group.invitations(self.sam)], [self.trip])

    def test_an_invitation_to_one_account_is_no_use_to_another(self):
        url = reverse("travel:group_join", args=[self.invitation.token])
        self.client.force_login(self.sam)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(pages.post_page(self.client, url, {}).status_code, 404)
        self.assertIsNone(group.role(self.sam, self.fresh()))

    def test_the_invitation_shows_nothing_of_the_trip(self):
        make_stop(self.trip, self.marrakesh, notes="Riad address")
        TripMessage.objects.create(trip=self.trip, author=self.maya, body="Feed secret")
        self.client.force_login(self.ivan)
        url = reverse("travel:group_join", args=[self.invitation.token])
        text = pages.text(pages.props(self.client, url))
        for hidden in ("Marrakesh", "Riad address", "Feed secret", "ines"):
            self.assertNotIn(hidden, text)

    def test_decline(self):
        self.client.force_login(self.ivan)
        url = reverse("travel:group_join", args=[self.invitation.token])
        pages.post_page(self.client, url, {"answer": "decline"})
        self.assertFalse(TripMember.objects.filter(pk=self.invitation.pk).exists())

    def test_someone_who_left_can_come_back_by_invitation(self):
        follow(self.lena, self.maya)
        member = group.invite_user(self.maya, self.fresh(), self.lena)
        self.assertEqual(TripMember.objects.filter(trip=self.trip, user=self.lena).count(), 1)
        group.accept(self.lena, member)
        self.assertEqual(group.role(self.lena, self.fresh()), "member")

    def test_invitations_show_on_the_trips_page(self):
        self.client.force_login(self.ivan)
        props = pages.props(self.client, reverse("travel:trips"))
        self.assertEqual([i["trip"] for i in props["invitations"]], ["Morocco"])
        self.assertEqual(props["group_trips"], [])
        self.client.force_login(self.ines)
        props = pages.props(self.client, reverse("travel:trips"))
        self.assertEqual([t["title"] for t in props["group_trips"]], ["Morocco"])


class LeavingTests(Base):
    def test_leaving_takes_your_private_things_with_you(self):
        stop = make_stop(self.trip, self.marrakesh)
        stay = make_stay(self.ines.person, self.marrakesh, trip_stop=stop)
        booking = make_booking(self.ines, self.trip, shared_with_group=True)
        booking.travellers.add(self.member(self.ines))
        stop.people.set([self.member(self.ines), self.member(self.tomas)])
        task = TripTask.objects.create(trip=self.trip, title="Trains", assignee=self.ines)
        TripMember.objects.filter(pk=self.member(self.ines).pk).update(
            budget_amount=900, budget_currency="EUR", budget_shared="amount"
        )
        group.leave(self.ines, self.fresh())
        self.assertIsNone(Stay.objects.get(pk=stay.pk).trip_stop)
        b = Booking.objects.get(pk=booking.pk)
        self.assertEqual((b.trip, b.shared_with_group, b.travellers.count()), (None, False, 0))
        self.assertIsNone(TripTask.objects.get(pk=task.pk).assignee)
        self.assertEqual(list(stop.people.all()), [self.member(self.tomas)])
        member = self.member(self.ines)
        self.assertEqual(
            (member.status, member.budget_amount, member.budget_shared), ("left", None, "")
        )
        self.client.force_login(self.ines)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_removed_member_loses_access_at_once(self):
        group.remove(self.maya, self.fresh(), self.member(self.tomas))
        self.client.force_login(self.tomas)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(
            self.do(self.tomas, "post", **{"msg-body": "still here?"}).status_code, 404
        )

    def test_the_organiser_cannot_be_removed_or_demoted(self):
        trip = self.fresh()
        with self.assertRaises(group.GroupError):
            group.remove(self.maya, trip, self.member(self.maya))
        with self.assertRaises(group.GroupError):
            group.set_role(self.maya, trip, self.member(self.maya), "viewer")
        with self.assertRaises(group.GroupError):
            group.set_role(self.maya, trip, self.member(self.ines), "organiser")

    def test_hand_over_moves_the_trip_and_keeps_private_things_private(self):
        Trip.objects.filter(pk=self.trip.pk).update(notes="maya's private notes")
        stay = make_stay(self.maya.person, self.marrakesh, trip=self.trip)
        expense = Expense.objects.create(
            owner=self.maya,
            trip=self.trip,
            description="Riad",
            date=date(2027, 3, 6),
            planned=Decimal("300"),
            currency="EUR",
        )
        private = make_booking(self.maya, self.trip, cost=120, currency="EUR")
        shared = make_booking(self.maya, self.trip, shared_with_group=True)
        group.hand_over(self.maya, self.fresh(), self.member(self.tomas))
        trip = self.fresh()
        self.assertEqual((trip.owner, trip.notes), (self.tomas, ""))
        self.assertEqual(group.role(self.tomas, trip), "organiser")
        self.assertEqual(group.role(self.maya, trip), "member")
        self.assertIsNone(Stay.objects.get(pk=stay.pk).trip)
        self.assertIsNone(Expense.objects.get(pk=expense.pk).trip)
        self.assertIsNone(Booking.objects.get(pk=private.pk).trip)
        self.assertEqual(Booking.objects.get(pk=shared.pk).trip, trip)
        # The new owner's private trip page shows nothing of maya's.
        self.client.force_login(self.tomas)
        text = pages.text(pages.props(self.client, reverse("travel:trip_detail", args=[trip.code])))
        self.assertNotIn("private notes", text)
        # And maya can leave now.
        group.leave(self.maya, trip)

    def test_ending_the_group_trip_closes_it_for_everyone_else(self):
        booking = make_booking(self.ines, self.trip, shared_with_group=True)
        group.stop_sharing(self.maya, self.fresh())
        for user in (self.ines, self.vera):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertIsNone(Booking.objects.get(pk=booking.pk).trip)
        self.client.force_login(self.maya)
        self.assertEqual(
            self.client.get(reverse("travel:trip_detail", args=[self.trip.code])).status_code, 200
        )


class PrivacyTests(Base):
    """What a member's page must never contain."""

    def setUp(self):
        super().setUp()
        Trip.objects.filter(pk=self.trip.pk).update(notes="OWNER-NOTES")
        make_stay(
            self.maya.person,
            make_place("Secretville", 1, 1, "PT"),
            trip=self.trip,
            notes="STAY-NOTES",
        )
        self.private = make_booking(
            self.maya,
            self.trip,
            title="PRIVATE-FLIGHT",
            reference="PRIV1",
            cost=55501,
            currency="EUR",
        )
        self.shared = make_booking(
            self.maya,
            self.trip,
            title="Riad Zellij",
            kind="lodging",
            reference="RDZ-1",
            cost=Decimal("64102.50"),
            currency="EUR",
            link="https://example.com/manage/SECRET-LINK",
            notes="BOOKING-NOTES",
            shared_with_group=True,
        )
        Expense.objects.create(
            owner=self.maya,
            trip=self.trip,
            description="EXPENSE-LINE",
            date=date(2027, 3, 6),
            planned=Decimal("77703"),
            currency="EUR",
        )

    def test_members_see_shared_bookings_without_cost_and_nothing_private(self):
        for user in (self.ines, self.vera):
            self.client.force_login(user)
            text = pages.text(pages.page(self.client, self.url))
            self.assertIn("Riad Zellij", text)
            self.assertIn("RDZ-1", text)
            for hidden in (
                "OWNER-NOTES",
                "Secretville",
                "STAY-NOTES",
                "PRIVATE-FLIGHT",
                "PRIV1",
                "55501",
                "64102",
                "SECRET-LINK",
                "BOOKING-NOTES",
                "EXPENSE-LINE",
                "77703",
            ):
                self.assertNotIn(hidden, text, f"{user}: {hidden}")

    def test_the_private_trip_page_is_still_the_owners_alone(self):
        url = reverse("travel:trip_detail", args=[self.trip.code])
        for user in (self.ines, self.vera, self.sam):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(
                self.client.get(reverse("travel:trip_edit", args=[self.trip.code])).status_code, 404
            )
            self.assertEqual(
                self.client.get(
                    reverse("travel:booking_edit", args=[self.shared.code])
                ).status_code,
                404,
            )

    def test_unsharing_hides_a_booking_again(self):
        self.assertEqual(self.do(self.ines, "booking_unshare", id=self.shared.pk).status_code, 404)
        self.assertEqual(self.do(self.maya, "booking_unshare", id=self.shared.pk).status_code, 302)
        self.client.force_login(self.ines)
        self.assertNotIn("Riad Zellij", pages.text(pages.props(self.client, self.url)))

    def test_who_still_has_no_flight_or_bed(self):
        self.shared.travellers.set([self.member(self.maya), self.member(self.ines)])
        flight = make_booking(self.tomas, self.trip, shared_with_group=True)  # for everyone
        lacking = group.missing(self.fresh())
        self.assertEqual([m.user for m in lacking["bed"]], [self.tomas])
        self.assertEqual(lacking["transport"], [])
        flight.travellers.set([self.member(self.tomas)])
        lacking = group.missing(self.fresh())
        self.assertEqual({m.user for m in lacking["transport"]}, {self.maya, self.ines})

    def test_budgets_are_private_unless_shared(self):
        def budget(user, amount, shared=""):
            TripMember.objects.filter(trip=self.trip, user=user).update(
                budget_amount=amount, budget_currency="EUR", budget_shared=shared
            )

        budget(self.maya, 1500)
        budget(self.ines, 801)
        self.client.force_login(self.tomas)
        budgets = pages.props(self.client, self.url)["budgets"]
        # Two private amounts: no range, or tomas could work out who set what.
        self.assertIsNone(budgets["range"])
        self.assertEqual(budgets["shared"], [])
        self.assertFalse(pages.mentions(pages.props(self.client, self.url), "801"))
        budget(self.tomas, 1200)
        budgets = pages.props(self.client, self.url)["budgets"]
        self.assertEqual(budgets["range"]["low"], "801")
        self.assertEqual(budgets["range"]["typical"], "1,200")
        self.assertEqual(budgets["shared"], [])  # the lowest isn't named
        budget(self.maya, 1500, "amount")
        budgets = pages.props(self.client, self.url)["budgets"]
        self.assertEqual(budgets["shared"], [{"name": "maya", "text": "1,500 EUR"}])

    def test_me_form_saves_only_my_own_row(self):
        self.client.force_login(self.ines)
        url = reverse("travel:group_me", args=[self.trip.code])
        response = pages.post_page(
            self.client,
            url,
            {"me-budget_amount": "900", "me-budget_currency": "eur", "me-budget_shared": "amount"},
        )
        self.assertEqual(response.status_code, 302)
        member = self.member(self.ines)
        self.assertEqual((member.budget_amount, member.budget_currency), (Decimal("900"), "EUR"))
        self.assertIsNone(self.member(self.maya).budget_amount)
        response = pages.post_page(self.client, url, {"me-budget_amount": "900"})
        self.assertEqual(response.status_code, 422)

    def test_booking_form_offers_sharing_only_on_a_group_trip(self):
        self.client.force_login(self.ines)
        mine = make_booking(self.ines)
        url = reverse("travel:booking_edit", args=[mine.code])
        form = pages.props(self.client, url)["form"]
        self.assertNotIn("shared_with_group", form["fields"])
        self.assertIn(str(self.trip.pk), [c[0] for c in form["fields"]["trip"]["choices"]])
        Booking.objects.filter(pk=mine.pk).update(trip=self.trip)
        form = pages.props(self.client, url)["form"]
        self.assertIn("shared_with_group", form["fields"])
        names = [c[1] for c in form["fields"]["travellers"]["choices"]]
        self.assertEqual(sorted(names), ["ines", "maya", "tomas"])
        # A viewer isn't offered the trip at all.
        self.client.force_login(self.vera)
        theirs = make_booking(self.vera)
        form = pages.props(self.client, reverse("travel:booking_edit", args=[theirs.code]))["form"]
        self.assertNotIn(str(self.trip.pk), [c[0] for c in form["fields"]["trip"]["choices"]])


class RouteTests(Base):
    def test_joining_part_of_the_route(self):
        stop = make_stop(self.trip, self.marrakesh)
        trip = self.fresh()
        self.assertEqual(len(group.going(stop)), 3)
        group.set_going(self.tomas, stop, False)
        self.assertEqual({m.user for m in group.going(stop)}, {self.maya, self.ines})
        group.set_going(self.tomas, stop, True)
        self.assertFalse(stop.people.exists())  # everyone again
        self.client.force_login(self.tomas)
        row = pages.props(self.client, self.url)["stops"][0]
        self.assertTrue(row["everyone"] and row["me_going"])
        self.assertEqual(trip.pk, self.trip.pk)

    def test_my_own_stay_from_a_stop_is_mine_and_private(self):
        stop = make_stop(self.trip, self.marrakesh, date_precision="about")
        self.do(self.ines, "stop_stay", id=stop.pk)
        stay = Stay.objects.get(person=self.ines.person)
        self.assertEqual(
            (stay.place, stay.start_date, stay.end_date),
            (self.marrakesh, stop.start_date, stop.end_date),
        )
        self.assertEqual(
            (stay.visibility, stay.date_precision, stay.trip_stop), ("private", "about", stop)
        )
        self.assertIsNone(stay.trip)
        row = pages.props(self.client, self.url)["stops"][0]
        self.assertEqual(row["my_stay"]["label"], "Marrakesh")
        # Others don't see my stay through the trip.
        self.client.force_login(self.tomas)
        self.assertIsNone(pages.props(self.client, self.url)["stops"][0]["my_stay"])

    def test_linked_stays_do_not_count_as_new_overlaps(self):
        stop = make_stop(
            self.trip,
            self.marrakesh,
            timezone.localdate() + timedelta(days=20),
            timezone.localdate() + timedelta(days=25),
        )
        follow(self.ines, self.maya, "details")
        mine = make_stay(self.ines.person, self.marrakesh, stop.start_date, stop.end_date)
        theirs = make_stay(
            self.maya.person, self.marrakesh, stop.start_date, stop.end_date, visibility="friends"
        )
        found = overlaps.find_overlaps(self.ines)
        self.assertEqual([f.together for f in found], [False])
        Stay.objects.filter(pk__in=[mine.pk, theirs.pk]).update(trip_stop=stop)
        found = overlaps.find_overlaps(self.ines)
        self.assertEqual([f.together for f in found], [True])
        overlaps.sync(self.ines)
        self.assertEqual(overlaps.new_count(self.ines), 0)

    def test_idea_becomes_a_stop(self):
        idea = TripIdea.objects.create(
            trip=self.trip, title="Desert night", place=self.marrakesh, added_by=self.ines
        )
        self.do(self.maya, "idea_accept", id=idea.pk)
        self.assertEqual(self.trip.stops.get().place, self.marrakesh)
        placeless = TripIdea.objects.create(trip=self.trip, title="Cooking class")
        self.do(self.maya, "idea_accept", id=placeless.pk)
        self.assertEqual(TripIdea.objects.get(pk=placeless.pk).status, "open")

    def test_invalid_stop_shows_the_form_again(self):
        response = self.do(self.ines, "stop_add", **{"stop-notes": "no place"})
        self.assertEqual(response.status_code, 422)
        data = response.json()
        self.assertEqual(data["props"]["tab"], "route")
        self.assertTrue(data["props"]["forms"]["stop"]["errors"])


class TaskTests(Base):
    def test_assigned_tasks_show_on_my_to_do_page(self):
        TripTask.objects.create(
            trip=self.trip, title="Book trains", assignee=self.ines, due=date(2027, 2, 1)
        )
        TripTask.objects.create(trip=self.trip, title="Not mine", assignee=self.tomas)
        TripTask.objects.create(
            trip=self.trip, title="Done already", assignee=self.ines, done_at=timezone.now()
        )
        self.client.force_login(self.ines)
        rows = pages.props(self.client, reverse("travel:todo"))["group_tasks"]
        self.assertEqual([(r["title"], r["trip"]) for r in rows], [("Book trains", "Morocco")])
        group.leave(self.ines, self.fresh())
        TripTask.objects.filter(title="Book trains").update(assignee=self.ines)
        self.assertEqual(pages.props(self.client, reverse("travel:todo"))["group_tasks"], [])

    def test_only_people_who_travel_can_be_given_a_task(self):
        for user, ok in ((self.tomas, True), (self.vera, False), (self.sam, False)):
            response = self.do(
                self.maya, "task_add", **{"task-title": f"For {user}", "task-assignee": user.pk}
            )
            self.assertEqual(response.status_code, 302 if ok else 422, user)

    def test_done_and_undo(self):
        task = TripTask.objects.create(trip=self.trip, title="Riad", created_by=self.maya)
        self.do(self.tomas, "task_done", id=task.pk)
        task.refresh_from_db()
        self.assertEqual(task.done_by, self.tomas)
        self.do(self.tomas, "task_done", id=task.pk, done="0")
        task.refresh_from_db()
        self.assertIsNone(task.done_at)


class FeedTests(Base):
    def setUp(self):
        super().setUp()
        for user in (self.maya, self.ines, self.tomas):
            user.email = f"{user.username}@example.com"
            user.save()

    def feed(self, user):
        self.client.force_login(user)
        return pages.props(self.client, self.url)["feed"]["messages"]

    def test_change_notes_and_messages_in_one_stream(self):
        self.do(self.maya, "task_add", **{"task-title": "Visas"})
        self.do(self.ines, "post", **{"msg-body": "On it"})
        rows = self.feed(self.vera)
        self.assertEqual(
            [(r["kind"], r["body"]) for r in rows],
            [("change", "added a task: Visas"), ("message", "On it")],
        )

    def test_replies_are_one_level(self):
        first = group.post(self.maya, self.fresh(), "Thursday?")
        reply = group.post(self.ines, self.fresh(), "Yes", first)
        deeper = group.post(self.tomas, self.fresh(), "Me too", reply)
        self.assertEqual(deeper.parent, first)
        rows = self.feed(self.maya)
        self.assertEqual([r["body"] for r in rows[0]["replies"]], ["Yes", "Me too"])

    def test_mention_emails_the_person_unless_muted(self):
        group.post(self.maya, self.fresh(), "@ines can you book the train? and @TOMAS the car")
        self.assertEqual(
            sorted(m.to[0] for m in mail.outbox), ["ines@example.com", "tomas@example.com"]
        )
        self.assertIn("book the train", mail.outbox[0].body)
        mail.outbox.clear()
        group.set_muted(self.ines, self.fresh(), True)
        message = group.post(
            self.maya, self.fresh(), "@ines again, and @sam who isn't here, and me@maya.com"
        )
        self.assertEqual(mail.outbox, [])
        self.assertEqual(list(message.mentions.all()), [self.ines])

    def test_no_mention_email_to_someone_who_blocked_the_writer(self):
        Block.objects.create(blocker=self.ines, blocked=self.maya)
        group.post(self.maya, self.fresh(), "@ines hello")
        self.assertEqual(mail.outbox, [])

    def test_blocking_hides_their_messages_from_me_only(self):
        said = group.post(self.tomas, self.fresh(), "Something rude")
        group.post(self.ines, self.fresh(), "A reply", said)
        mine = group.post(self.ines, self.fresh(), "Mine")
        group.post(self.tomas, self.fresh(), "Rude reply", mine)
        self.do(self.ines, "block", message=said.pk)
        rows = self.feed(self.ines)
        self.assertEqual([r["body"] for r in rows], ["Mine"])
        self.assertEqual(rows[0]["replies"], [])
        self.assertEqual(group.unread(self.ines, self.fresh()), 0)
        self.assertEqual(len(self.feed(self.maya)), 2)
        # In the connector too.
        data = group.trip_dict(self.ines, self.fresh())
        self.assertNotIn("rude", json.dumps(data).lower())
        self.do(self.ines, "block", id=self.member(self.tomas).pk, on="0")
        self.assertEqual(len(self.feed(self.ines)), 2)

    def test_deleted_message_loses_its_text_but_keeps_replies(self):
        said = group.post(self.ines, self.fresh(), "Oops, wrong chat")
        group.post(self.maya, self.fresh(), "No worries", said)
        self.do(self.ines, "message_delete", id=said.pk)
        row = self.feed(self.maya)[0]
        self.assertTrue(row["deleted"])
        self.assertEqual((row["body"], len(row["replies"])), ("", 1))
        self.assertEqual(TripMessage.objects.get(pk=said.pk).body, "")

    def test_report_is_stored_once(self):
        said = group.post(self.tomas, self.fresh(), "Spam")
        self.do(self.ines, "message_report", id=said.pk, reason="Spam")
        self.do(self.ines, "message_report", id=said.pk, reason="Again")
        report = MessageReport.objects.get()
        self.assertEqual((report.reporter, report.reason), (self.ines, "Spam"))
        row = next(r for r in self.feed(self.ines) if r["id"] == said.pk)
        self.assertTrue(row["reported"])
        self.assertFalse(row["can_report"])

    def test_unread_count_and_opening_the_feed(self):
        group.post(self.maya, self.fresh(), "One")
        group.post(self.maya, self.fresh(), "Two")
        self.assertEqual(group.unread(self.ines, self.fresh()), 2)
        self.client.force_login(self.ines)
        self.client.get(self.url + "?tab=feed")
        self.assertEqual(group.unread(self.ines, self.fresh()), 0)

    def test_empty_and_too_long(self):
        self.assertEqual(self.do(self.ines, "post", **{"msg-body": "  "}).status_code, 422)
        self.assertEqual(self.do(self.ines, "post", **{"msg-body": "x" * 4001}).status_code, 422)


class ConnectorAndExportTests(Base):
    def call(self, user, name, **arguments):
        return mcp.TOOLS[name].run(user, arguments)

    def test_list_and_get_at_my_role(self):
        make_stop(self.trip, self.marrakesh)
        booking = make_booking(
            self.maya,
            self.trip,
            reference="AB12",
            cost=30019,
            currency="EUR",
            shared_with_group=True,
        )
        TripMember.objects.filter(user=self.maya).update(budget_amount=20017, budget_currency="EUR")
        listed = self.call(self.vera, "list_group_trips")["group_trips"]
        self.assertEqual([(t["title"], t["your_role"]) for t in listed], [("Morocco", "viewer")])
        data = self.call(self.vera, "get_group_trip", code=self.trip.code)
        self.assertEqual(data["your_role"], "viewer")
        self.assertEqual(data["route"][0]["place"], str(self.marrakesh))
        self.assertEqual(data["shared_bookings"][0]["reference"], "AB12")
        text = json.dumps(data, default=str)
        self.assertNotIn("30019", text)
        self.assertNotIn("20017", text)
        self.assertIsNone(data["invited"])  # who is invited is the organiser's business
        self.assertIsNotNone(booking)

    def test_not_for_people_off_the_trip(self):
        for user in (self.ivan, self.lena, self.sam):
            self.assertEqual(self.call(user, "list_group_trips")["group_trips"], [])
            with self.assertRaises(mcp.RpcError):
                self.call(user, "get_group_trip", code=self.trip.code)
        invitations = self.call(self.ivan, "list_group_trips")["invitations"]
        self.assertEqual([i["trip"] for i in invitations], ["Morocco"])

    def test_export_holds_my_part_only(self):
        group.post(self.ines, self.fresh(), "Mine to keep")
        group.post(self.maya, self.fresh(), "Maya's words")
        TripTask.objects.create(trip=self.trip, title="Trains", assignee=self.ines)
        data = group.export_for(self.ines)
        self.assertEqual([m["trip"] for m in data["memberships"]], ["Morocco"])
        self.assertEqual([m["body"] for m in data["messages"]], ["Mine to keep"])
        self.assertEqual([t["title"] for t in data["tasks"]], ["Trains"])
        self.assertNotIn("Maya's words", json.dumps(data, default=str))

    def test_deleting_a_member_account_leaves_the_trip_standing(self):
        said = group.post(self.ines, self.fresh(), "Hello")
        self.ines.delete()
        self.assertTrue(Trip.objects.filter(pk=self.trip.pk).exists())
        self.assertIsNone(TripMessage.objects.get(pk=said.pk).author)
        self.client.force_login(self.maya)
        rows = pages.props(self.client, self.url)["feed"]["messages"]
        self.assertIsNone(rows[-1]["author"])

    def test_seed_demo_runs_twice(self):
        Trip.objects.all().delete()
        trip = group.seed_demo()
        self.assertEqual(group.seed_demo(), trip)
        self.assertEqual(trip.stops.count(), 3)
        self.assertEqual(group.joined(trip).count(), 3)
        self.client.force_login(self.tomas)
        props = pages.props(self.client, reverse("travel:group_trip", args=[trip.code]))
        self.assertEqual(len(props["stops"]), 3)
        self.assertFalse(pages.mentions(props, "640"))


class CoOrganiserTests(Base):
    """Tomas runs the trip with Maya, whose trip it is."""

    def setUp(self):
        super().setUp()
        self.tomas.email = "tomas@example.com"
        self.tomas.save()
        with self.captureOnCommitCallbacks(execute=True):
            group.set_role(self.maya, self.trip, self.member(self.tomas), "co_organiser")
        self.stop = make_stop(self.trip, self.marrakesh, added_by=self.ines)

    def role(self, user):
        return group.role(user, self.fresh())

    def test_they_are_told_and_the_list_says_so(self):
        [letter] = mail.outbox
        self.assertEqual(letter.to, ["tomas@example.com"])
        self.assertIn("made you a co-organiser", letter.subject)
        self.assertTrue(self.trip.messages.filter(body__contains="a co-organiser").exists())
        self.client.force_login(self.vera)
        people = pages.props(self.client, reverse("travel:group_people", args=[self.trip.code]))
        roles = {m["handle"]: m["role_label"] for m in people["members"]}
        self.assertEqual((roles["maya"], roles["tomas"]), ("Organiser", "Co-organiser"))

    def test_they_run_it_as_the_organiser_does(self):
        idea = TripIdea.objects.create(trip=self.trip, title="Fes", place=self.marrakesh)
        task = TripTask.objects.create(trip=self.trip, title="Riad", created_by=self.ines)
        for action, data in (
            ("idea_accept", {"id": idea.pk}),
            ("task_delete", {"id": task.pk}),
            ("member_link", {}),
            ("member_cancel", {"id": self.invitation.pk}),
            ("member_role", {"id": self.member(self.vera).pk, "role": "member"}),
            ("member_remove", {"id": self.member(self.ines).pk}),
            ("stop_delete", {"id": self.stop.pk}),
        ):
            response = self.do(self.tomas, action, **data)
            self.assertIn(response.status_code, (200, 302), action)
        trip = self.fresh()
        self.assertFalse(trip.tasks.exists())
        self.assertEqual([s.added_by for s in trip.stops.all()], [self.tomas])
        self.assertEqual((self.role(self.vera), self.role(self.ines)), ("member", None))
        self.assertFalse(TripMember.objects.filter(pk=self.invitation.pk).exists())
        self.assertTrue(trip.members.filter(user=None, invited_by=self.tomas).exists())

    def test_what_makes_it_the_owners_stays_with_the_owner(self):
        group.set_role(self.maya, self.fresh(), self.member(self.ines), "co_organiser")
        trip, ines, maya = self.fresh(), self.member(self.ines), self.member(self.maya)
        for refused in (
            lambda u: group.stop_sharing(u, trip),
            lambda u: group.hand_over(u, trip, self.member(self.vera)),
            lambda u: group.set_role(u, trip, self.member(self.vera), "co_organiser"),
            lambda u: group.set_role(u, trip, ines, "member"),
            lambda u: group.remove(u, trip, ines),
            lambda u: group_assistant.set_on(u, trip, True),
        ):
            with self.assertRaises(group.Denied):
                refused(self.tomas)
        for refused in (group.remove, lambda *a: group.set_role(*a, "member")):
            with self.assertRaises(group.GroupError):
                refused(self.tomas, trip, maya)
        self.assertEqual(self.role(self.maya), "organiser")

    def test_nobody_else_can_make_one(self):
        vera = self.member(self.vera)
        for who in ("member", "viewer", "invited", "left", "stranger"):
            with self.assertRaises(group.Denied):
                group.set_role(self.people[who], self.fresh(), vera, "co_organiser")
        with self.assertRaises(group.GroupError):  # not before they join
            group.set_role(self.maya, self.fresh(), self.invitation, "co_organiser")
        with self.assertRaises(group.GroupError):  # and never by an invitation
            group.invite_link(self.maya, self.fresh(), "co_organiser")
        self.client.logout()
        self.assertEqual(
            self.client.post(self.url, {"do": "member_role", "id": vera.pk}).status_code, 302
        )
        self.assertEqual(self.role(self.vera), "viewer")

    def test_it_ends_at_once(self):
        group.set_role(self.maya, self.fresh(), self.member(self.tomas), "member")
        self.assertFalse(group.can_manage(self.tomas, self.fresh()))
        self.assertFalse(group.can_change_stop(self.tomas, TripStop.objects.get(pk=self.stop.pk)))

    def test_they_see_no_more_than_a_member(self):
        make_booking(self.maya, self.trip, title="PRIVATE-FLIGHT", cost=55501)
        Trip.objects.filter(pk=self.trip.pk).update(notes="OWNER-NOTES")
        self.client.force_login(self.tomas)
        self.assertEqual(
            self.client.get(reverse("travel:trip_detail", args=[self.trip.code])).status_code, 404
        )
        page = pages.text(pages.props(self.client, self.url))
        said = json.dumps(group.trip_dict(self.tomas, self.fresh()), default=str)
        for hidden in ("PRIVATE-FLIGHT", "55501", "OWNER-NOTES"):
            self.assertNotIn(hidden, page)
            self.assertNotIn(hidden, said)

    def test_someone_with_a_block_from_the_owner_cant_be_picked(self):
        follow(self.tomas, self.sam)
        self.assertIn(self.sam, group.invitable(self.tomas, self.fresh()))
        group.block(self.sam, self.maya)
        self.assertNotIn(self.sam, group.invitable(self.tomas, self.fresh()))

    def test_the_trip_passes_to_them_first(self):
        from travel import account_data

        account_data.delete_account(self.maya)  # ines joined before tomas
        trip = self.fresh()
        self.assertEqual((trip.owner, self.role(self.tomas)), (self.tomas, "organiser"))

    def test_through_the_connector(self):
        def call(user, **arguments):
            return mcp.handle(
                {
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {
                        "name": "manage_group_member",
                        "arguments": {"code": self.trip.code, **arguments},
                    },
                },
                user,
                {"read", "write"},
                "mcp:Claude",
            )  # fmt: skip

        made = {"username": "ines", "action": "make_co_organiser"}
        self.assertIn("co-organiser", str(call(self.maya, **made, dry_run=True)))
        self.assertEqual(self.role(self.ines), "member")
        call(self.tomas, **made)
        call(self.sam, **made)
        self.assertEqual(self.role(self.ines), "member")
        call(self.maya, **made)
        self.assertEqual(self.role(self.ines), "co_organiser")
        self.assertEqual(group.trip_dict(self.ines, self.fresh())["your_role"], "co_organiser")
        call(self.tomas, username="ines", action="remove")
        call(self.tomas, username="vera", action="remove")
        self.assertEqual((self.role(self.ines), self.role(self.vera)), ("co_organiser", None))


class AccountDataTests(TestCase):
    """What leaving the site does to a group trip, and what the export holds."""

    def setUp(self):
        self.maya, self.ines, self.tomas = make_user("maya"), make_user("ines"), make_user("tomas")
        self.trip = make_group_trip(self.maya, members=[self.ines, self.tomas])
        group.post(self.ines, self.trip, "See you there")

    def test_deleting_the_organiser_hands_the_trip_on(self):
        from travel import account_data

        account_data.delete_account(self.maya)
        trip = Trip.objects.get(pk=self.trip.pk)
        self.assertEqual(trip.owner, self.ines)  # joined first
        self.assertEqual(group.role(self.ines, trip), "organiser")
        self.assertTrue(group.can_view(self.tomas, trip))
        self.assertTrue(trip.messages.filter(body="See you there").exists())

    def test_a_trip_with_nobody_else_goes_with_its_owner(self):
        from travel import account_data

        alone = make_group_trip(self.tomas, title="Solo")
        account_data.delete_account(self.tomas)
        self.assertFalse(Trip.objects.filter(pk=alone.pk).exists())
        self.assertTrue(Trip.objects.filter(pk=self.trip.pk).exists())

    def test_export_has_my_part_only(self):
        from travel import account_data

        group.post(self.maya, self.trip, "A private-ish thought from Maya")
        mine = json.dumps(account_data.export(self.ines)["group_trips"], default=str)
        self.assertIn("See you there", mine)
        self.assertNotIn("thought from Maya", mine)

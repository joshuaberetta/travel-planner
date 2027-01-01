"""Shared lists of adventures: who is on one and sees it, what each may do on
it, what a copied adventure carries, and the connector. Everyone here is made up."""

import json
from unittest import mock

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from travel import account_data, group, lists, mcp, services
from travel.models import Block, Trip, TripMember
from travel.models_bucket import Adventure
from travel.models_lists import AdventureList, ListComment, ListIdea, ListMember, ListVote

from . import pages
from .factories import follow, make_place, make_user


class Base(TestCase):
    def setUp(self):
        self.ana, self.ben, self.kit, self.sam = (
            make_user(n) for n in ("ana", "ben", "kit", "sam")
        )
        follow(self.ben, self.ana)
        follow(self.ana, self.kit)
        self.list = lists.create(self.ana, "Weekends out", "Short ones")
        mail.outbox.clear()

    def join(self, user):
        lists.invite(self.ana, self.list, user)
        return lists.answer(user, self.list.pk, True)

    def idea(self, user, title="Sleep on the ridge", **more):
        return lists.add_idea(user, self.list, {"title": title, **more})

    def call(self, tool, /, user=None, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            user or self.ana,
            {"read", "write"},
        )
        if "error" in reply:
            return reply["error"]
        result = reply["result"]
        if result.get("isError"):
            return {"error": result["content"][0]["text"]}
        return result["structuredContent"]

    def page(self, user, code=None, expect=200):
        self.client.force_login(user)
        response = self.client.get(reverse("travel:adventure_list", args=[code or self.list.code]))
        self.assertEqual(response.status_code, expect)
        return response


class WhoSeesTests(Base):
    def test_only_the_owner_and_people_on_it_open_a_list(self):
        self.join(self.ben)
        self.page(self.ana)
        self.page(self.ben)
        # A follower at any level, someone followed, and a stranger: all the
        # same answer as for a list that isn't there.
        follow(self.sam, self.ana, level="full")
        for outsider in (self.kit, self.sam):
            self.page(outsider, expect=404)
            self.page(outsider, code="nosuch00", expect=404)
            with self.assertRaises(services.NotFound):
                lists.get(outsider, self.list.code)
            self.assertEqual(list(lists.mine(outsider)), [])

    def test_signed_out_goes_to_sign_in(self):
        for name, args in (
            ("adventure_lists", []),
            ("adventure_list", [self.list.code]),
        ):
            response = self.client.get(reverse(f"travel:{name}", args=args))
            self.assertEqual(response.status_code, 302)
            self.assertIn("/accounts/login/", response["Location"])

    def test_someone_asked_sees_the_name_and_who_asked_and_nothing_else(self):
        self.idea(self.ana, "A secret plan")
        lists.invite(self.ana, self.list, self.ben)
        self.page(self.ben, expect=404)
        props = pages.props(self.client, reverse("travel:adventure_lists"))
        self.assertEqual(props["lists"], [])
        self.assertEqual(
            props["invitations"], [{"id": self.list.pk, "name": "Weekends out", "by": "ana"}]
        )
        self.assertNotIn("secret", json.dumps(props))
        with self.assertRaises(services.NotFound):
            lists.add_idea(self.ben, self.list, {"title": "Too early"})
        # Saying no takes the invitation away; yes opens the list.
        lists.answer(self.ben, self.list.pk, False)
        self.assertFalse(ListMember.objects.exists())
        self.join(self.ben)
        self.assertIn("A secret plan", self.page(self.ben).content.decode())

    def test_only_connected_people_can_be_asked_and_only_by_the_owner(self):
        self.assertEqual({u.username for u in lists.invitable(self.ana, self.list)}, {"ben", "kit"})
        with self.assertRaises(lists.ListError):
            lists.invite(self.ana, self.list, self.sam)
        self.join(self.ben)
        with self.assertRaises(services.NotFound):
            lists.invite(self.ben, self.list, self.kit)
        with self.assertRaises(lists.ListError):  # twice
            lists.invite(self.ana, self.list, self.ben)
        Block.objects.create(blocker=self.kit, blocked=self.ana)
        with self.assertRaises(lists.ListError):
            lists.invite(self.ana, self.list, self.kit)

    def test_the_page_invites_with_one_email_that_carries_only_the_name(self):
        self.idea(self.ana, "A secret plan")
        self.client.force_login(self.ana)
        self.ben.email = "ben@example.com"
        self.ben.save()
        self.client.post(
            reverse("travel:adventure_list", args=[self.list.code]),
            {"do": "invite", "username": "ben"},
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Weekends out", mail.outbox[0].body)
        self.assertNotIn("secret", mail.outbox[0].body)
        # Nothing is emailed for an idea, a vote or a comment.
        lists.answer(self.ben, self.list.pk, True)
        mail.outbox.clear()
        url = reverse("travel:adventure_list", args=[self.list.code])
        self.client.post(url, {"do": "add", "title": "Canoe the canal"})
        idea = ListIdea.objects.get(title="Canoe the canal")
        self.client.post(url, {"do": "vote", "idea": idea.pk})
        self.client.post(url, {"do": "comment", "idea": idea.pk, "text": "Yes"})
        self.assertEqual((idea.votes.count(), idea.comments.count()), (1, 1))
        self.assertEqual(mail.outbox, [])

    def test_blocked_people_dont_see_each_other_on_a_list(self):
        self.join(self.ben)
        self.join(self.kit)
        theirs = self.idea(self.kit, "Kit's idea")
        lists.comment(self.kit, self.idea(self.ana, "Ana's idea"), "Kit says hi")
        Block.objects.create(blocker=self.ben, blocked=self.kit)
        html = self.page(self.ben).content.decode()
        self.assertNotIn("Kit", html)
        self.assertIn("Ana&#x27;s idea", html.replace("'", "&#x27;"))
        with self.assertRaises(services.NotFound):
            lists.get_idea(self.ben, theirs.pk)
        # And the owner's list is gone for someone who blocks the owner.
        Block.objects.create(blocker=self.ben, blocked=self.ana)
        self.page(self.ben, expect=404)

    def test_the_link_lets_someone_signed_in_join_until_it_is_turned_off(self):
        token = lists.share_link(self.ana, self.list)
        url = reverse("travel:adventure_list_join", args=[token])
        self.client.force_login(self.sam)
        props = pages.props(self.client, url)
        self.assertEqual(props["invitation"], {"name": "Weekends out", "by": "ana"})
        self.client.post(url, {"answer": "accept"})
        self.assertTrue(lists.is_on(self.sam, self.list))
        lists.stop_link(self.ana, self.list)
        self.client.force_login(self.kit)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertFalse(lists.is_on(self.kit, self.list))
        with self.assertRaises(services.NotFound):
            lists.share_link(self.sam, self.list)  # the owner's to make


class LinkTests(Base):
    def setUp(self):
        super().setUp()
        self.token = lists.share_link(self.ana, self.list)
        self.url = reverse("travel:adventure_list_join", args=[self.token])
        self.ana.email = "ana@example.com"
        self.ana.save()

    def join(self, user):
        self.client.force_login(user)
        return self.client.post(self.url, {"answer": "accept"})

    def test_someone_taken_off_cannot_come_back_with_the_link(self):
        self.join(self.sam)
        self.assertTrue(lists.is_on(self.sam, self.list))
        lists.add_idea(self.sam, self.list, {"title": "Sam's idea"})
        lists.remove_person(self.ana, self.list, self.sam.pk)
        self.assertFalse(lists.is_on(self.sam, self.list))
        self.assertFalse(ListIdea.objects.exists())
        # The same link: not open to them, and pressing join does nothing.
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.join(self.sam).status_code, 404)
        with self.assertRaises(services.NotFound):
            lists.join_by_link(self.sam, self.list)
        self.assertFalse(lists.is_on(self.sam, self.list))
        self.page(self.sam, expect=404)
        self.assertEqual(list(lists.invitations(self.sam)), [])
        # Not a new link either.
        lists.stop_link(self.ana, self.list)
        again = reverse("travel:adventure_list_join", args=[lists.share_link(self.ana, self.list)])
        self.assertEqual(self.client.get(again).status_code, 404)
        # The owner no longer lists them, and the download says how it ended.
        self.assertEqual([p["user"] for p in lists.people(self.list, self.ana)], [self.ana])
        mine = account_data.export(self.sam)["shared_adventure_lists"]["on_lists"]
        self.assertEqual([row["status"] for row in mine], ["removed"])

    def test_the_owner_can_ask_someone_taken_off_back_by_name(self):
        follow(self.sam, self.ana)
        self.join(self.sam)
        lists.remove_person(self.ana, self.list, self.sam.pk)
        self.assertIn(self.sam, lists.invitable(self.ana, self.list))
        lists.invite(self.ana, self.list, self.sam)
        lists.answer(self.sam, self.list.pk, True)
        self.assertTrue(lists.is_on(self.sam, self.list))
        self.assertEqual(ListMember.objects.filter(user=self.sam).count(), 1)

    def test_someone_who_came_by_link_can_be_asked_back_without_a_follow(self):
        # Sam and Ana don't follow each other: Sam came with the link.
        self.join(self.sam)
        self.assertNotIn(self.sam, lists.invitable(self.ana, self.list))
        lists.remove_person(self.ana, self.list, self.sam.pk)
        self.client.force_login(self.ana)
        page = pages.props(self.client, reverse("travel:adventure_list", args=[self.list.code]))
        self.assertIn("sam", [p["username"] for p in page["invitable"]])
        lists.invite(self.ana, self.list, self.sam)
        self.assertEqual([r.shared_list for r in lists.invitations(self.sam)], [self.list])
        lists.answer(self.sam, self.list.pk, True)
        self.assertTrue(lists.is_on(self.sam, self.list))
        # Not someone who has blocked the owner since, or another list's people.
        lists.remove_person(self.ana, self.list, self.sam.pk)
        other = lists.create(self.ana, "Another one")
        self.assertNotIn(self.sam, lists.invitable(self.ana, other))
        group.block(self.sam, self.ana)
        self.assertNotIn(self.sam, lists.invitable(self.ana, self.list))

    def test_an_invitation_taken_back_leaves_them_taken_off(self):
        self.join(self.sam)
        lists.remove_person(self.ana, self.list, self.sam.pk)
        lists.invite(self.ana, self.list, self.sam)
        lists.remove_person(self.ana, self.list, self.sam.pk)  # the invitation, taken back
        self.assertEqual(list(lists.invitations(self.sam)), [])
        self.assertEqual(self.join(self.sam).status_code, 404)
        self.assertFalse(lists.is_on(self.sam, self.list))
        # The same when they say no themselves.
        lists.invite(self.ana, self.list, self.sam)
        lists.answer(self.sam, self.list.pk, False)
        self.assertEqual(self.join(self.sam).status_code, 404)
        self.assertFalse(lists.is_on(self.sam, self.list))
        # Asked again and saying yes, they are on it like anyone: leaving
        # later leaves the link open to them.
        lists.invite(self.ana, self.list, self.sam)
        lists.answer(self.sam, self.list.pk, True)
        lists.leave(self.sam, self.list)
        self.assertEqual(self.join(self.sam).status_code, 302)
        self.assertTrue(lists.is_on(self.sam, self.list))

    def test_someone_who_left_or_whose_invitation_was_taken_back_can_use_the_link(self):
        self.join(self.sam)
        lists.leave(self.sam, self.list)
        self.join(self.sam)
        self.assertTrue(lists.is_on(self.sam, self.list))
        lists.invite(self.ana, self.list, self.ben)
        lists.remove_person(self.ana, self.list, self.ben.pk)
        self.assertFalse(ListMember.objects.filter(user=self.ben).exists())
        self.join(self.ben)
        self.assertTrue(lists.is_on(self.ben, self.list))

    def test_the_owner_hears_once_when_someone_joins_by_link(self):
        self.join(self.sam)
        self.assertEqual([m.to for m in mail.outbox], [["ana@example.com"]])
        self.assertIn("sam", mail.outbox[0].subject)
        self.assertIn("Weekends out", mail.outbox[0].body)
        self.join(self.sam)
        self.assertEqual(len(mail.outbox), 1)

    def test_a_guest_sees_who_asks_and_the_name_and_is_sent_to_sign_in(self):
        self.idea(self.ana, "A secret plan")
        props = pages.props(self.client, self.url)
        self.assertEqual(props["invitation"], {"name": "Weekends out", "by": "ana"})
        self.assertIn("/accounts/signup/", props["guest"]["signup"])
        self.assertNotIn("secret", json.dumps(props))
        self.assertEqual(self.client.session[lists.SESSION_KEY], self.token)
        answer = self.client.post(self.url, {"answer": "accept"})
        self.assertEqual(answer.status_code, 302)
        self.assertIn("/accounts/login/", answer["Location"])
        self.assertFalse(ListMember.objects.exists())

    @override_settings(SIGNUP_MODE="invite")
    def test_the_link_opens_signing_up_only_while_it_is_on(self):
        signup = reverse("account_signup")
        self.assertNotContains(self.client.get(signup), 'name="password1"')
        self.client.get(self.url)
        self.assertContains(self.client.get(signup), 'name="password1"')
        lists.stop_link(self.ana, self.list)
        self.assertNotContains(self.client.get(signup), 'name="password1"')
        self.assertEqual(self.client.get(self.url).status_code, 404)

    @override_settings(SIGNUP_MODE="invite")
    def test_someone_new_signs_up_and_lands_on_the_join_page(self):
        self.client.get(self.url)
        done = self.client.post(
            reverse("account_signup"),
            {
                "username": "newfay",
                "email": "fay@example.com",
                "password1": "a-long-pass-481",
                "password2": "a-long-pass-481",
            },
        )
        self.assertEqual(done.status_code, 302, getattr(done, "content", b"")[:300])
        self.assertEqual(done["Location"], self.url)
        from django.contrib.auth import get_user_model

        fay = get_user_model().objects.get(username="newfay")
        self.assertEqual(fay.profile.joined_via, "list")
        self.assertFalse(lists.is_on(fay, self.list))  # joining is still their press


class IdeaTests(Base):
    def setUp(self):
        super().setUp()
        self.join(self.ben)

    def test_everyone_on_it_adds_and_one_vote_each(self):
        idea = self.idea(self.ben, months=["6", "7", "13", "x"], days="2", size="micro")
        self.assertEqual((idea.month_list, idea.days, idea.size), ([6, 7], 2, "micro"))
        self.assertTrue(lists.vote(self.ana, idea, True))
        self.assertFalse(lists.vote(self.ana, idea, True))
        lists.vote(self.ben, idea, True)
        self.assertEqual(idea.votes.count(), 2)
        self.assertTrue(lists.vote(self.ana, idea, False))
        self.assertEqual([v.user for v in idea.votes.all()], [self.ben])

    def test_what_an_idea_refuses(self):
        for bad in (
            {"title": " "},
            {"title": "x", "days": "soon"},
            {"title": "x", "size": "huge"},
            {"title": "x", "link": "javascript:alert(1)"},
        ):
            with self.subTest(bad), self.assertRaises(lists.ListError):
                lists.add_idea(self.ana, self.list, bad)

    def test_adding_your_own_adventure_copies_six_things_and_no_more(self):
        adventure = Adventure.objects.create(
            owner=self.ben,
            title="Walk the coast path",
            notes="Private thoughts about money",
            tags="with-kit,cheap",
            months="5,6",
            days=4,
            size="grand",
            link="https://example.com/path",
            place=make_place("Porto", 41.15, -8.61, "PT"),
        )
        idea = lists.add_adventure(self.ben, self.list, adventure, "Who's in?")
        self.assertEqual(
            (idea.title, idea.where, idea.month_list, idea.days, idea.size, idea.link, idea.note),
            (
                "Walk the coast path",
                "Porto",
                [5, 6],
                4,
                "grand",
                "https://example.com/path",
                "Who's in?",
            ),
        )
        seen = self.page(self.ana).content.decode()
        for private in ("Private thoughts", "with-kit", "cheap", adventure.code):
            self.assertNotIn(private, seen)
        # The adventure itself is shown to nobody new, and isn't changed.
        self.client.force_login(self.ana)
        detail = self.client.get(reverse("travel:adventure_detail", args=[adventure.code]))
        self.assertEqual(detail.status_code, 404)
        self.assertEqual(Adventure.objects.get(pk=adventure.pk).openness, adventure.openness)
        with self.assertRaises(lists.ListError):
            lists.add_adventure(self.ben, self.list, adventure)  # once
        with self.assertRaises(services.NotFound):
            lists.add_adventure(self.ana, self.list, adventure)  # not hers
        # Deleting the adventure leaves the idea on the list.
        adventure.delete()
        self.assertTrue(ListIdea.objects.filter(pk=idea.pk).exists())

    def test_who_changes_and_removes_what(self):
        bens, anas = self.idea(self.ben, "Ben's"), self.idea(self.ana, "Ana's")
        with self.assertRaises(lists.ListError):
            lists.change_idea(self.ana, bens, {"title": "Mine now"})
        with self.assertRaises(lists.ListError):
            lists.remove_idea(self.ben, anas)
        note = lists.comment(self.ana, anas, "Ana wrote this")
        with self.assertRaises(services.NotFound):
            lists.remove_comment(self.ben, anas, note.pk)
        own = lists.comment(self.ben, anas, "Ben wrote this")
        lists.remove_comment(self.ben, anas, own.pk)
        lists.remove_comment(self.ana, anas, note.pk)
        lists.remove_idea(self.ana, bens)  # the owner may
        self.assertEqual([i.title for i in self.list.ideas.all()], ["Ana's"])
        with self.assertRaises(lists.ListError):
            lists.comment(self.ben, anas, "   ")

    def test_leaving_or_being_taken_off_takes_your_part_along(self):
        bens, anas = self.idea(self.ben, "Ben's"), self.idea(self.ana, "Ana's")
        lists.vote(self.ben, anas, True)
        lists.comment(self.ben, anas, "Count me in")
        lists.vote(self.ana, bens, True)
        lists.leave(self.ben, self.list)
        self.assertFalse(ListIdea.objects.filter(pk=bens.pk).exists())
        self.assertFalse(ListVote.objects.filter(user=self.ben).exists())
        self.assertFalse(ListComment.objects.filter(user=self.ben).exists())
        self.page(self.ben, expect=404)
        with self.assertRaises(services.NotFound):
            lists.get_idea(self.ben, anas.pk)
        with self.assertRaises(services.NotFound):
            lists.add_idea(self.ben, self.list, {"title": "Back again"})
        # The same when the owner takes someone off; only the owner can.
        self.join(self.kit)
        self.idea(self.kit, "Kit's")
        with self.assertRaises(services.NotFound):
            lists.remove_person(self.kit, self.list, self.ana.pk)
        lists.remove_person(self.ana, self.list, self.kit.pk)
        self.assertEqual([i.title for i in self.list.ideas.all()], ["Ana's"])
        self.page(self.kit, expect=404)
        with self.assertRaises(lists.ListError):
            lists.leave(self.ana, self.list)

    def test_a_refused_idea_comes_back_with_what_was_typed(self):
        self.client.force_login(self.ben)
        url = reverse("travel:adventure_list", args=[self.list.code])
        typed = {"do": "add", "title": "Canoe the canal", "where": "Old canal", "months": ["6"],
                 "link": "javascript:alert(1)", "note": "By train"}  # fmt: skip
        response = self.client.post(url, typed, headers={"X-Page": "1"})
        self.assertEqual(response.status_code, 422)
        draft = response.json()["props"]["draft"]
        self.assertEqual(
            (
                draft["title"],
                draft["where"],
                draft["months"],
                draft["note"],
                draft["field"],
                draft["idea"],
            ),
            ("Canoe the canal", "Old canal", [6], "By train", "link", None),
        )
        self.assertIn("https://", draft["error"])
        self.assertFalse(ListIdea.objects.exists())

    def test_whoever_added_an_idea_edits_it_on_the_page(self):
        idea = self.idea(self.ben, "Canoe the canal", days="2")
        lists.vote(self.ana, idea, True)
        url = reverse("travel:adventure_list", args=[self.list.code])
        change = {"do": "edit", "idea": idea.pk, "title": "Canoe the old canal", "days": "3"}
        self.client.force_login(self.ana)
        self.client.post(url, change)
        idea.refresh_from_db()
        self.assertEqual(idea.title, "Canoe the canal")  # not hers
        self.client.force_login(self.ben)
        self.client.post(url, change)
        idea.refresh_from_db()
        self.assertEqual((idea.title, idea.days, idea.votes.count()), ("Canoe the old canal", 3, 1))
        bad = self.client.post(url, {**change, "title": " "}, headers={"X-Page": "1"})
        self.assertEqual((bad.status_code, bad.json()["props"]["draft"]["idea"]), (422, idea.pk))

    def test_blocking_takes_the_member_off_the_owners_list(self):
        from travel import group

        self.join(self.kit)
        self.idea(self.kit, "Kit's idea")
        self.idea(self.ben, "Ben's idea")
        group.block(self.ana, self.kit)  # the owner blocks a member
        self.assertFalse(lists.is_on(self.kit, self.list))
        self.assertEqual([i.title for i in self.list.ideas.all()], ["Ben's idea"])
        group.block(self.ben, self.ana)  # a member blocks the owner
        self.assertFalse(self.list.ideas.exists())
        self.assertFalse(ListMember.objects.filter(status="in").exists())
        # Two members blocking each other both stay.
        other = lists.create(self.kit, "Kit's list")
        for user in (self.ana, self.ben):
            ListMember.objects.create(shared_list=other, user=user, status="in")
        group.block(self.ana, self.ben)
        self.assertEqual(ListMember.objects.filter(shared_list=other, status="in").count(), 2)

    def test_only_the_owner_renames_and_deletes(self):
        with self.assertRaises(services.NotFound):
            lists.rename(self.ben, self.list, "Ben's list")
        with self.assertRaises(services.NotFound):
            lists.delete(self.ben, self.list)
        self.client.force_login(self.ben)
        url = reverse("travel:adventure_list", args=[self.list.code])
        self.assertEqual(self.client.post(url, {"do": "delete"}).status_code, 404)
        self.assertTrue(AdventureList.objects.filter(pk=self.list.pk).exists())
        lists.delete(self.ana, self.list)
        self.assertFalse(ListMember.objects.exists())


class PlanTests(Base):
    def setUp(self):
        super().setUp()
        self.join(self.ben)
        self.join(self.kit)
        self.ben.email = "ben@example.com"
        self.ben.save()
        mail.outbox.clear()

    def test_an_idea_becomes_a_group_trip_with_the_people_chosen(self):
        idea = self.idea(self.ana, "Hut weekend", where="The hills", note="Bring boots")
        trip, asked, left_out = lists.plan(self.ana, idea, ["ben"])
        self.assertTrue(trip.shared)
        self.assertEqual((trip.owner, trip.title), (self.ana, "Hut weekend"))
        self.assertEqual(([u.username for u in asked], left_out), (["ben"], []))
        self.assertEqual(len(mail.outbox), 1)
        self.assertFalse(TripMember.objects.filter(trip=trip, user=self.kit).exists())
        idea.refresh_from_db()
        self.assertEqual(idea.trip, trip)
        # What the list showed goes where the group reads it, not into the
        # organiser's own notes.
        self.assertEqual(trip.notes, "")
        said = trip.messages.exclude(body="").order_by("pk").last().body
        for part in ("Weekends out", "Hut weekend", "The hills", "Bring boots"):
            self.assertIn(part, said)
        # Someone invited is told so, with the way to answer.
        self.client.force_login(self.ben)
        row = pages.props(self.client, reverse("travel:adventure_list", args=[self.list.code]))
        token = TripMember.objects.get(trip=trip, user=self.ben).token
        self.assertEqual(row["ideas"][0]["trip"], None)
        self.assertIn(token, row["ideas"][0]["invitation"])
        with self.assertRaises(lists.ListError):
            lists.plan(self.ben, idea)  # once
        # Someone on the list but not on the trip hears that it happened, and no more.
        self.client.force_login(self.kit)
        row = pages.props(self.client, reverse("travel:adventure_list", args=[self.list.code]))
        self.assertEqual((row["ideas"][0]["became_trip"], row["ideas"][0]["trip"]), (True, None))
        self.client.force_login(self.ana)
        row = pages.props(self.client, reverse("travel:adventure_list", args=[self.list.code]))
        self.assertEqual(row["ideas"][0]["trip"]["title"], "Hut weekend")

    def test_only_people_on_the_list_and_connected_to_the_organiser_are_asked(self):
        idea = self.idea(self.ana)
        with self.assertRaises(lists.ListError):
            lists.plan(self.ana, idea, ["sam"])  # not on the list
        self.assertFalse(Trip.objects.exists())
        # Ben and Kit are on the list but don't follow each other.
        self.assertEqual(lists.askable(self.ben, idea), [self.ana])
        trip, asked, left_out = lists.plan(self.ben, idea, ["ana", "kit"])
        self.assertEqual(([u.username for u in asked], left_out), (["ana"], ["kit"]))

    def test_the_plan_rule_for_starting_a_group_trip_is_the_same(self):
        idea = self.idea(self.ana)
        with (
            mock.patch("travel.billing.has_feature", return_value=False),
            self.assertRaises(lists.ListError) as caught,
        ):
            lists.plan(self.ana, idea, ["ben"])
        self.assertIn("Plus", str(caught.exception))
        self.assertFalse(Trip.objects.exists())

    def test_a_copied_adventures_places_become_stops_for_its_owner_only(self):
        adventure = Adventure.objects.create(
            owner=self.ben,
            title="Walk the coast path",
            place=make_place("Porto", 41.15, -8.61, "PT"),
        )
        idea = lists.add_adventure(self.ben, self.list, adventure)
        trip, _asked, _left = lists.plan(self.ana, idea)
        self.assertEqual(trip.stops.count(), 0)
        idea.trip = None
        idea.save()
        trip, _asked, _left = lists.plan(self.ben, idea)
        self.assertEqual([s.place.name for s in trip.stops.all()], ["Porto"])


class ConnectorTests(Base):
    def test_a_list_from_start_to_group_trip(self):
        made = self.call("save_adventure_list", name="Family trips")["list"]
        self.assertEqual((made["name"], made["yours"]), ("Family trips", True))
        code = made["id"]
        dry = self.call("invite_to_adventure_list", list=code, username="ben", dry_run=True)
        self.assertTrue(dry["dry_run"])
        self.assertFalse(ListMember.objects.exists())
        self.assertEqual(mail.outbox, [])
        self.ben.email = "ben@example.com"
        self.ben.save()
        self.call("invite_to_adventure_list", list=code, username="ben")
        self.assertEqual(len(mail.outbox), 1)
        waiting = self.call("list_adventure_lists", user=self.ben)
        self.assertEqual(
            (waiting["lists"], waiting["invitations"][0]["name"]), ([], "Family trips")
        )
        self.assertIn("error", self.call("get_adventure_list", user=self.ben, list=code))
        pk = waiting["invitations"][0]["invitation"]
        self.assertTrue(
            self.call("answer_list_invitation", user=self.ben, invitation=pk, join=True)["joined"]
        )
        idea = self.call(
            "save_list_idea", user=self.ben, list=code, title="Canoe the canal",
            best_months=["jun", "jul"], days=2, kind="micro",
        )["idea"]  # fmt: skip
        self.assertEqual(
            (idea["best_months"], idea["kind"], idea["yours"]), (["jun", "jul"], "micro", True)
        )
        changed = self.call("save_list_idea", user=self.ben, idea=idea["id"], note="By train")[
            "idea"
        ]
        self.assertEqual(
            (changed["title"], changed["days"], changed["note"]), ("Canoe the canal", 2, "By train")
        )
        self.assertIn("error", self.call("save_list_idea", idea=idea["id"], title="Mine"))
        self.call("vote_list_idea", idea=idea["id"])
        self.call("vote_list_idea", idea=idea["id"])
        seen = self.call("comment_on_list_idea", idea=idea["id"], text="Yes please")["idea"]
        self.assertEqual((seen["votes"], seen["comments"][0]["text"]), (["ana"], "Yes please"))
        self.assertEqual(
            self.call("vote_list_idea", idea=idea["id"], vote=False)["idea"]["votes"], []
        )
        full = self.call("get_adventure_list", list=code)["list"]
        self.assertEqual([p["username"] for p in full["people"]], ["ana", "ben"])
        mail.outbox.clear()
        dry = self.call("plan_list_idea", idea=idea["id"], invite=["ben", "kit"], dry_run=True)
        self.assertEqual((dry["would_invite"], dry["cannot_invite"]), (["ben"], ["kit"]))
        self.assertFalse(Trip.objects.exists())
        self.assertEqual(mail.outbox, [])
        done = self.call("plan_list_idea", idea=idea["id"], invite=["ben"])
        self.assertEqual((done["trip"]["group"], done["invited"]), (True, ["ben"]))
        self.assertEqual(len(mail.outbox), 1)

    def test_an_outsider_gets_nothing_through_the_connector(self):
        idea = self.idea(self.ana, "A secret plan")
        for tool, args in (
            ("get_adventure_list", {"list": self.list.code}),
            ("save_list_idea", {"list": self.list.code, "title": "Hello"}),
            ("vote_list_idea", {"idea": idea.pk}),
            ("comment_on_list_idea", {"idea": idea.pk, "text": "Hello"}),
            ("plan_list_idea", {"idea": idea.pk}),
            ("remove_from_adventure_list", {"what": "idea", "idea": idea.pk}),
            ("remove_from_adventure_list", {"what": "list", "list": self.list.code}),
            ("invite_to_adventure_list", {"list": self.list.code, "username": "kit"}),
        ):
            with self.subTest(tool):
                out = self.call(tool, user=self.sam, **args)
                self.assertIn("error", out)
                self.assertNotIn("secret", json.dumps(out))
        self.assertEqual(self.call("list_adventure_lists", user=self.sam)["lists"], [])
        self.assertEqual(
            (idea.votes.count(), idea.comments.count(), self.list.ideas.count()), (0, 0, 1)
        )

    def test_removing_shows_first_what_would_go(self):
        self.join(self.ben)
        idea = self.idea(self.ben, "Ben's")
        lists.vote(self.ana, idea, True)
        dry = self.call(
            "remove_from_adventure_list",
            what="person",
            list=self.list.code,
            username="ben",
            dry_run=True,
        )
        self.assertEqual((dry["dry_run"], dry["ideas_lost"]), (True, 1))
        self.assertTrue(lists.is_on(self.ben, self.list))
        dry = self.call("remove_from_adventure_list", what="idea", idea=idea.pk, dry_run=True)
        self.assertEqual((dry["votes_lost"], ListIdea.objects.count()), (1, 1))
        self.call("remove_from_adventure_list", user=self.ben, what="me", list=self.list.code)
        self.assertFalse(ListIdea.objects.exists())
        self.call("remove_from_adventure_list", what="list", list=self.list.code)
        self.assertFalse(AdventureList.objects.exists())

    def test_adding_one_of_your_own_adventures(self):
        adventure = Adventure.objects.create(
            owner=self.ana, title="Ride the pass", notes="Private", tags="solo"
        )
        out = self.call("save_list_idea", list=self.list.code, adventure=adventure.code)
        self.assertEqual(out["idea"]["title"], "Ride the pass")
        self.assertNotIn("Private", json.dumps(out))
        theirs = Adventure.objects.create(owner=self.ben, title="Ben's own")
        self.assertIn(
            "error", self.call("save_list_idea", list=self.list.code, adventure=theirs.code)
        )


class ExportTests(Base):
    def test_each_person_downloads_their_own_part(self):
        self.join(self.ben)
        idea = self.idea(self.ben, "Ben's idea")
        lists.vote(self.ana, idea, True)
        lists.comment(self.ana, idea, "Ana's words")
        anas = account_data.export(self.ana)["shared_adventure_lists"]
        bens = account_data.export(self.ben)["shared_adventure_lists"]
        self.assertEqual([row["name"] for row in anas["lists"]], ["Weekends out"])
        self.assertEqual((anas["ideas"], anas["comments"][0]["text"]), ([], "Ana's words"))
        self.assertEqual(len(anas["votes"]), 1)
        self.assertEqual([row["title"] for row in bens["ideas"]], ["Ben's idea"])
        self.assertEqual(
            (bens["lists"], bens["comments"], bens["on_lists"][0]["status"]), ([], [], "in")
        )

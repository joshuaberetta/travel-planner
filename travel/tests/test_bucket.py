"""The bucket list: adventures for someday. Mostly: who may see what, where
one fits in a year's plans, and turning one into a trip."""

from datetime import date, timedelta

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from travel import account_data, bucket, mcp, services
from travel.models import Stay, Trip
from travel.models_bucket import Adventure, AdventureInterest
from travel.models_group import Block, TripMember

from . import pages
from .factories import follow, make_place, make_stay, make_user


class Base(TestCase):
    def setUp(self):
        self.jody, self.lian, self.sam = make_user("jody"), make_user("lian"), make_user("sam")
        for user in (self.jody, self.lian, self.sam):
            user.email = f"{user.username}@example.com"
            user.save()
        self.morocco = make_place("Merzouga", 31.1, -4.0, "MA")

    def adventure(self, owner=None, **kw):
        kw.setdefault("title", "Motorbike through the Sahara")
        return Adventure.objects.create(owner=owner or self.jody, **kw)


class SeeingTests(Base):
    def test_private_until_opened_and_then_by_level(self):
        a = self.adventure()
        follow(self.lian, self.jody, level="location")
        follow(self.sam, self.jody, level="busy")
        self.assertFalse(bucket.can_see(self.lian, a))
        a.openness = Adventure.Openness.FRIENDS
        a.save()
        self.assertTrue(bucket.can_see(self.lian, a))
        self.assertFalse(bucket.can_see(self.sam, a))  # busy-only followers don't
        self.assertEqual(bucket.audience(self.jody), 1)
        with self.assertRaises(services.NotFound):
            bucket.get(self.sam, a.code)
        with self.assertRaises(services.NotFound):
            bucket.get_mine(self.lian, a.code)

    def test_following_someone_doesnt_show_them_yours(self):
        a = self.adventure(openness="friends")
        follow(self.jody, self.lian, level="full")  # jody follows lian, not the reverse
        self.assertFalse(bucket.can_see(self.lian, a))

    def test_an_invitation_shows_a_private_one(self):
        a = self.adventure()
        follow(self.jody, self.lian)
        with self.assertRaises(bucket.BucketError):
            bucket.invite(self.jody, a, self.sam)  # a stranger
        bucket.invite(self.jody, a, self.lian)
        self.assertTrue(bucket.can_see(self.lian, a))
        self.assertEqual(list(bucket.invitations(self.lian)), [a])
        with self.assertRaises(bucket.BucketError):
            bucket.invite(self.jody, a, self.lian)  # already asked
        bucket.remove_person(self.jody, a, self.lian.pk)
        self.assertFalse(bucket.can_see(self.lian, a))

    def test_blocked_people_see_nothing_and_cant_be_asked(self):
        a = self.adventure(openness="friends")
        follow(self.lian, self.jody, level="details")
        Block.objects.create(blocker=self.lian, blocked=self.jody)
        self.assertFalse(bucket.can_see(self.lian, a))
        self.assertEqual(bucket.audience(self.jody), 0)
        with self.assertRaises(bucket.BucketError):
            bucket.invite(self.jody, a, self.lian)

    def test_done_ones_leave_friends_lists(self):
        a = self.adventure(openness="friends")
        follow(self.lian, self.jody, level="location")
        bucket.set_done(self.jody, a, True)
        self.assertFalse(bucket.can_see(self.lian, a))
        bucket.set_done(self.jody, a, False)
        self.assertEqual(Adventure.objects.get(pk=a.pk).status, "someday")


class AnswerTests(Base):
    def setUp(self):
        super().setUp()
        self.a = self.adventure(openness="friends")
        follow(self.lian, self.jody, level="location")
        follow(self.sam, self.jody, level="location")

    def test_joining_tells_the_owner_once(self):
        row, tell = bucket.answer(self.lian, self.a, True, "  only   after June ")
        self.assertEqual((row.status, row.note, tell), ("in", "only after June", True))
        _row, tell = bucket.answer(self.lian, self.a, True, "any time")
        self.assertFalse(tell)
        # Others who see it see who would join; the owner sees it too.
        self.assertEqual([i.user for i in bucket.people(self.a, self.sam)], [self.lian])
        self.assertEqual([i.user for i in bucket.people(self.a, self.jody)], [self.lian])

    def test_taking_an_offer_back_and_declining_an_invitation(self):
        bucket.answer(self.lian, self.a, True)
        self.assertEqual(bucket.answer(self.lian, self.a, False), (None, False))
        self.assertFalse(self.a.interests.exists())
        follow(self.jody, self.sam)
        bucket.invite(self.jody, self.a, self.sam)
        row, _tell = bucket.answer(self.sam, self.a, False)
        self.assertEqual(row.status, "declined")
        # A declined invitation isn't shown to the owner as someone on it,
        # and can't be sent again.
        self.assertEqual(bucket.people(self.a, self.jody), [])
        self.assertFalse(bucket.invitable(self.jody, self.a).filter(pk=self.sam.pk).exists())

    def test_not_your_own_and_not_one_you_cant_see(self):
        with self.assertRaises(bucket.BucketError):
            bucket.answer(self.jody, self.a, True)
        hidden = self.adventure(title="Private")
        with self.assertRaises(services.NotFound):
            bucket.answer(self.lian, hidden, True)


class FitsTests(Base):
    TODAY = date(2027, 1, 1)

    def test_free_stretches_in_the_right_months(self):
        lisbon = make_place("Lisbon", 38.7, -9.1, "PT")
        make_stay(self.jody.person, lisbon, date(2027, 2, 1), date(2027, 3, 10))
        make_stay(self.jody.person, self.morocco, date(2027, 4, 20), date(2027, 11, 5))
        # An idea doesn't take up room.
        make_stay(self.jody.person, lisbon, date(2027, 3, 12), date(2027, 4, 18), status="idea")
        a = self.adventure(months="3,4,11", days=14)
        found = bucket.fits(self.jody, a, self.TODAY)
        self.assertEqual(
            [(f["start"], f["end"], f["after"], f["before"]) for f in found],
            [
                (date(2027, 3, 10), date(2027, 4, 20), "Lisbon", "Merzouga"),
                (date(2027, 11, 5), date(2027, 11, 30), "Merzouga", ""),
                (date(2028, 3, 1), date(2028, 4, 30), "", ""),
            ],
        )
        a.days = 30
        self.assertEqual(len(bucket.fits(self.jody, a, self.TODAY)), 2)
        a.year = 2028
        self.assertEqual([f["start"].year for f in bucket.fits(self.jody, a, self.TODAY)], [2028])
        a.year = 2020
        self.assertEqual(bucket.fits(self.jody, a, self.TODAY), [])

    def test_any_month_and_someone_elses_calendar(self):
        make_stay(self.jody.person, self.morocco, date(2027, 1, 10), date(2027, 6, 1))
        a = self.adventure(days=7)
        self.assertEqual(bucket.fits(self.jody, a, self.TODAY)[0]["start"], date(2027, 6, 1))
        # Lian has nothing planned: his first fit starts two weeks out.
        self.assertEqual(
            bucket.fits(self.lian, a, self.TODAY)[0]["start"], self.TODAY + timedelta(14)
        )


class PlanTests(Base):
    def test_a_private_trip_with_a_first_stay(self):
        a = self.adventure(place=self.morocco, notes="Dunes at dawn")
        trip, invited = bucket.plan(self.jody, a, date(2027, 3, 1), date(2027, 3, 20))
        a.refresh_from_db()
        self.assertEqual((a.status, a.trip, invited), ("planned", trip, []))
        self.assertEqual((trip.title, trip.notes, trip.shared), (a.title, "Dunes at dawn", False))
        stay = Stay.objects.get(trip=trip)
        self.assertEqual(
            (stay.place, stay.status, stay.date_precision, stay.visibility),
            (self.morocco, "tentative", "about", "private"),
        )
        with self.assertRaises(bucket.BucketError):
            bucket.plan(self.jody, a)  # already a trip

    def test_dates_need_a_place_and_both_ends(self):
        a = self.adventure()
        with self.assertRaises(bucket.BucketError):
            bucket.plan(self.jody, a, date(2027, 3, 1), date(2027, 3, 20))
        with self.assertRaises(bucket.BucketError):
            bucket.plan(self.jody, a, date(2027, 3, 1))
        self.assertEqual(Trip.objects.count(), 0)
        with self.assertRaises(services.NotFound):
            bucket.plan(self.lian, a)

    def test_a_group_trip_invites_those_who_would_join(self):
        a = self.adventure(place=self.morocco, openness="friends")
        follow(self.lian, self.jody, level="location")
        follow(self.sam, self.jody, level="location")
        bucket.answer(self.lian, a, True)
        mail.outbox.clear()
        trip, invited = bucket.plan(self.jody, a, together=True)
        self.assertTrue(trip.shared)
        self.assertEqual(invited, [self.lian])
        self.assertEqual([s.place for s in trip.stops.all()], [self.morocco])
        member = TripMember.objects.get(trip=trip, user=self.lian)
        self.assertEqual(member.status, "invited")
        self.assertEqual([m.to for m in mail.outbox], [["lian@example.com"]])
        # Deleting the adventure leaves the trip.
        a.delete()
        self.assertTrue(Trip.objects.filter(pk=trip.pk).exists())


class PageTests(Base):
    def setUp(self):
        super().setUp()
        follow(self.lian, self.jody, level="location")
        follow(self.jody, self.lian, level="location")

    def test_add_edit_and_delete(self):
        self.client.force_login(self.jody)
        new = reverse("travel:adventure_create")
        self.assertEqual(
            pages.post_page(self.client, new, {"openness": "private"}).status_code, 422
        )
        response = self.client.post(
            new,
            {
                "title": "Karakoram Highway by motorbike",
                "months": ["5", "6", "9"],
                "days": "21",
                "openness": "friends",
                "place_name": "Hunza",
                "place_country": "PK",
                "place_lat": "36.3",
                "place_lng": "74.6",
            },
        )
        a = Adventure.objects.get()
        self.assertRedirects(
            response,
            reverse("travel:adventure_detail", args=[a.code]),
            fetch_redirect_response=False,
        )
        self.assertEqual((a.month_list, a.days, a.place.name), ([5, 6, 9], 21, "Hunza"))
        props = pages.props(self.client, reverse("travel:bucket"))
        self.assertEqual([c["title"] for c in props["mine"]], [a.title])
        self.assertTrue(props["mine"][0]["fits"])
        self.assertEqual(props["audience"], 1)
        edit = reverse("travel:adventure_edit", args=[a.code])
        form = pages.props(self.client, edit)["form"]
        self.assertEqual(form["place"]["display"], "Hunza, PK")
        self.client.post(edit, {"title": "KKH", "openness": "private"})
        a.refresh_from_db()
        self.assertEqual((a.title, a.place, a.months), ("KKH", None, ""))
        self.client.post(reverse("travel:adventure_delete", args=[a.code]))
        self.assertFalse(Adventure.objects.exists())

    def test_a_friend_joins_from_the_list_and_the_owner_plans_it(self):
        a = self.adventure(openness="friends", place=self.morocco)
        hidden = self.adventure(title="Just for me")
        self.client.force_login(self.lian)
        props = pages.props(self.client, reverse("travel:bucket"))
        self.assertEqual([c["title"] for c in props["friends"]], [a.title])
        self.assertIsNone(props["friends"][0]["trip"])
        self.assertEqual(
            self.client.get(reverse("travel:adventure_detail", args=[hidden.code])).status_code, 404
        )
        self.assertEqual(
            self.client.get(reverse("travel:adventure_edit", args=[a.code])).status_code, 404
        )
        detail = reverse("travel:adventure_detail", args=[a.code])
        self.assertEqual(self.client.post(detail, {"do": "plan"}).status_code, 404)
        self.client.post(reverse("travel:bucket"), {"do": "join", "code": a.code, "note": "Yes!"})
        self.assertEqual(mail.outbox[-1].to, ["jody@example.com"])
        self.assertIn("Yes!", mail.outbox[-1].body)
        self.assertEqual(pages.props(self.client, detail)["adventure"]["answer"], "in")

        self.client.force_login(self.jody)
        props = pages.props(self.client, detail)
        self.assertEqual([p["name"] for p in props["adventure"]["people"]], ["lian"])
        response = self.client.post(
            detail, {"do": "plan", "start": "2027-10-01", "end": "2027-10-20", "together": "1"}
        )
        trip = Trip.objects.get()
        self.assertRedirects(
            response, reverse("travel:group_trip", args=[trip.code]), fetch_redirect_response=False
        )
        self.assertEqual(pages.props(self.client, detail)["adventure"]["trip"]["title"], a.title)
        self.client.post(detail, {"do": "done"})
        self.assertEqual(
            [c["title"] for c in pages.props(self.client, reverse("travel:bucket"))["done"]],
            [a.title],
        )

    def test_an_invitation_is_emailed_and_counted_in_the_menu(self):
        a = self.adventure()
        self.client.force_login(self.jody)
        detail = reverse("travel:adventure_detail", args=[a.code])
        self.assertEqual(
            [p["username"] for p in pages.props(self.client, detail)["invitable"]], ["lian"]
        )
        self.client.post(detail, {"do": "invite", "username": "lian"})
        self.assertEqual(mail.outbox[-1].to, ["lian@example.com"])
        self.assertIn(a.title, mail.outbox[-1].subject)
        self.client.force_login(self.lian)
        page = pages.page(self.client, reverse("travel:bucket"))
        item = next(i for i in page["shared"]["nav"]["items"] if i["key"] == "bucket")
        self.assertEqual(item["count"], 1)
        self.assertEqual(page["props"]["friends"][0]["answer"], "invited")
        self.client.post(detail, {"do": "leave"})
        self.assertEqual(AdventureInterest.objects.get().status, "declined")
        self.assertEqual(pages.props(self.client, reverse("travel:bucket"))["friends"], [])

    def test_the_map_has_those_with_a_place_and_lists_the_rest(self):
        self.adventure(place=self.morocco)
        self.adventure(title="Bikepacking, anywhere")
        self.adventure(owner=self.lian, title="Sail", place=self.morocco, openness="friends")
        self.adventure(title="Old one", place=self.morocco, status="done")
        self.client.force_login(self.jody)
        page = pages.page(self.client, reverse("travel:bucket_map"))
        props = page["props"]
        self.assertEqual(
            sorted(c["title"] for c in props["placed"]), ["Motorbike through the Sahara", "Sail"]
        )
        self.assertEqual(props["placed"][0]["place"]["country_name"], "Morocco")
        self.assertEqual([c["title"] for c in props["unplaced"]], ["Bikepacking, anywhere"])
        self.assertEqual(
            [t["label"] for t in page["shared"]["nav"]["tabs"]],
            ["Bucket list", "Map", "Ask for ideas", "Community"],
        )

    def test_export(self):
        a = self.adventure(months="3,4")
        bucket.invite(self.jody, a, self.lian)
        data = account_data.export(self.jody)["bucket_list"]
        self.assertEqual(data["adventures"][0]["months"], [3, 4])
        self.assertEqual(data["adventures"][0]["people"][0]["user"], "lian")
        theirs = account_data.export(self.lian)["bucket_list"]
        self.assertEqual(theirs["would_join"][0]["of"], "jody")


class ConnectorTests(Base):
    def setUp(self):
        super().setUp()
        follow(self.lian, self.jody, level="location")

    def call(self, user, name, scopes=("read", "write"), **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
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
        return bool(reply.get("code") or reply.get("error"))

    def test_add_change_and_delete(self):
        new = {"title": "Sahara by motorbike", "best_months": ["oct", "Nov"], "days": 14}
        self.assertTrue(self.call(self.jody, "save_adventure", dry_run=True, **new)["dry_run"])
        self.assertFalse(Adventure.objects.exists())
        self.assertTrue(
            self.failed(self.call(self.jody, "save_adventure", scopes=("read",), **new))
        )
        made = self.call(self.jody, "save_adventure", **new)["adventure"]
        self.assertEqual((made["best_months"], made["open_to_friends"]), (["oct", "nov"], False))
        self.assertTrue(made["fits_your_plans"])
        changed = self.call(
            self.jody, "save_adventure", id=made["id"], place="Merzouga", open_to_friends=True
        )["adventure"]
        self.assertEqual(
            (changed["title"], changed["days"], changed["best_months"], changed["open_to_friends"]),
            ("Sahara by motorbike", 14, ["oct", "nov"], True),
        )
        self.assertIn("Merzouga", changed["place"])
        cleared = self.call(self.jody, "save_adventure", id=made["id"], place="", done=True)
        self.assertEqual(
            (cleared["adventure"]["place"], cleared["adventure"]["status"]), ("", "done")
        )
        self.assertTrue(
            self.failed(self.call(self.lian, "save_adventure", id=made["id"], title="x"))
        )
        self.assertTrue(self.failed(self.call(self.lian, "delete_adventure", id=made["id"])))
        self.assertTrue(
            self.call(self.jody, "delete_adventure", id=made["id"], dry_run=True)["dry_run"]
        )
        self.call(self.jody, "delete_adventure", id=made["id"])
        self.assertFalse(Adventure.objects.exists())

    def test_invite_answer_and_plan(self):
        a = self.adventure(place=self.morocco)
        listed = self.call(self.lian, "list_bucket_list", scopes=("read",))
        self.assertEqual(listed["from_friends"], [])
        ask = {"id": a.code, "username": "lian"}
        self.assertTrue(self.call(self.jody, "invite_to_adventure", dry_run=True, **ask)["dry_run"])
        self.assertEqual((AdventureInterest.objects.count(), mail.outbox), (0, []))
        self.call(self.jody, "invite_to_adventure", **ask)
        self.assertEqual(len(mail.outbox), 1)
        listed = self.call(self.lian, "list_bucket_list")["from_friends"]
        self.assertEqual(
            (listed[0]["your_answer"], listed[0]["by"]["username"]), ("invited", "jody")
        )
        self.assertNotIn("trip", listed[0])
        self.assertEqual(
            self.call(self.lian, "answer_adventure", id=a.code, join=True, note="In!")[
                "your_answer"
            ],
            "in",
        )
        self.assertEqual(mail.outbox[-1].to, ["jody@example.com"])
        self.assertTrue(self.failed(self.call(self.sam, "answer_adventure", id=a.code, join=True)))
        self.assertTrue(self.failed(self.call(self.lian, "plan_adventure", id=a.code)))
        sent = len(mail.outbox)
        dry = self.call(self.jody, "plan_adventure", id=a.code, group_trip=True, dry_run=True)
        self.assertEqual(dry["would_invite"], ["lian"])
        self.assertEqual((Trip.objects.count(), len(mail.outbox)), (0, sent))
        planned = self.call(
            self.jody,
            "plan_adventure",
            id=a.code,
            start="2027-10-01",
            end="2027-10-15",
            group_trip=True,
        )
        self.assertEqual((planned["invited"], planned["trip"]["group"]), (["lian"], True))
        self.assertEqual(planned["adventure"]["status"], "planned")
        self.assertTrue(self.failed(self.call(self.jody, "plan_adventure", id=a.code)))


class LinkTests(Base):
    """An invite link for a chat: open to whoever has it, until it's turned off."""

    def setUp(self):
        super().setUp()
        self.a = self.adventure(place=self.morocco, months="3,4", days=10)
        self.token = bucket.share_link(self.jody, self.a)
        self.url = reverse("travel:adventure_join", args=[self.token])

    def test_only_the_owner_makes_it_and_it_stays_the_same(self):
        self.assertEqual(bucket.share_link(self.jody, self.a), self.token)
        with self.assertRaises(services.NotFound):
            bucket.share_link(self.lian, self.a)

    def test_a_guest_sees_it_and_is_sent_to_sign_in_to_join(self):
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Motorbike through the Sahara")
        self.assertEqual(self.client.session[bucket.SESSION_KEY], self.token)
        answer = self.client.post(self.url, {"answer": "accept"})
        self.assertEqual(answer.status_code, 302)
        self.assertIn("/accounts/login/", answer["Location"])
        self.assertFalse(self.a.interests.exists())

    @override_settings(SIGNUP_MODE="invite")
    def test_the_link_opens_signing_up_while_it_is_on(self):
        signup = reverse("account_signup")
        self.assertNotContains(self.client.get(signup), 'name="password1"')
        self.client.get(self.url)
        self.assertContains(self.client.get(signup), 'name="password1"')
        bucket.stop_link(self.jody, self.a)
        self.assertNotContains(self.client.get(signup), 'name="password1"')

    def test_a_stranger_joins_then_sees_it_and_the_owner_hears(self):
        self.assertFalse(bucket.can_see(self.sam, self.a))
        self.client.force_login(self.sam)
        answer = self.client.post(self.url, {"answer": "accept", "note": "after June"})
        self.assertRedirects(answer, reverse("travel:adventure_detail", args=[self.a.code]))
        row = self.a.interests.get(user=self.sam)
        self.assertEqual((row.status, row.note, row.invited_by), ("in", "after June", self.jody))
        self.assertTrue(bucket.can_see(self.sam, self.a))
        self.assertEqual([m.to for m in mail.outbox], [["jody@example.com"]])
        # Opening it again goes straight to the adventure.
        self.assertRedirects(self.client.get(self.url), answer["Location"])

    def test_no_thanks_leaves_nothing(self):
        self.client.force_login(self.sam)
        self.client.post(self.url, {"answer": "decline"})
        self.assertFalse(self.a.interests.exists())
        self.assertFalse(bucket.can_see(self.sam, self.a))

    def test_off_done_and_blocked_are_all_not_found(self):
        self.client.force_login(self.sam)
        Block.objects.create(blocker=self.jody, blocked=self.sam)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        Block.objects.all().delete()
        bucket.set_done(self.jody, self.a, True)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        bucket.set_done(self.jody, self.a, False)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        bucket.stop_link(self.jody, self.a)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertNotEqual(bucket.share_link(self.jody, self.a), self.token)

    def test_the_owner_turns_it_on_and_off_from_the_page(self):
        other = self.adventure(title="Patagonia")
        page = reverse("travel:adventure_detail", args=[other.code])
        self.client.force_login(self.jody)
        self.client.post(page, {"do": "link"})
        other.refresh_from_db()
        self.assertTrue(other.share_token)
        self.client.post(page, {"do": "unlink"})
        other.refresh_from_db()
        self.assertIsNone(other.share_token)
        self.client.force_login(self.lian)
        self.assertEqual(self.client.post(page, {"do": "link"}).status_code, 404)


class CommunityTests(Base):
    """Adventures shared with everyone signed in: found, copied, reported."""

    def setUp(self):
        super().setUp()
        self.a = self.adventure(
            place=self.morocco, months="3,4", days=10, notes="Dunes at dawn", community=True
        )
        self.private = self.adventure(title="Patagonia on foot")
        self.url = reverse("travel:bucket_community")

    def found(self, user, **kw):
        return [a.title for a in bucket.community(user, **kw)]

    def test_only_shared_ones_and_never_your_own(self):
        self.assertEqual(self.found(self.lian), ["Motorbike through the Sahara"])
        self.assertEqual(self.found(self.jody), [])

    def test_search_by_words_country_and_month(self):
        self.assertEqual(len(self.found(self.lian, q="sahara motorbike")), 1)
        self.assertEqual(len(self.found(self.lian, q="morocco")), 1)
        self.assertEqual(len(self.found(self.lian, q="dunes")), 1)
        self.assertEqual(self.found(self.lian, q="iceland"), [])
        self.assertEqual(len(self.found(self.lian, month=3)), 1)
        self.assertEqual(self.found(self.lian, month=8), [])

    def test_blocked_people_and_blocked_adventures_are_left_out(self):
        Block.objects.create(blocker=self.jody, blocked=self.lian)
        self.assertEqual(self.found(self.lian), [])
        self.assertEqual(len(self.found(self.sam)), 1)
        Adventure.objects.filter(pk=self.a.pk).update(community_blocked=True)
        self.assertEqual(self.found(self.sam), [])

    def test_a_copy_is_private_yours_and_made_once(self):
        self.client.force_login(self.lian)
        self.client.post(self.url, {"do": "add", "code": self.a.code})
        self.client.post(self.url, {"do": "add", "code": self.a.code})
        mine = Adventure.objects.get(owner=self.lian)
        self.assertEqual(
            (mine.title, mine.notes, mine.place, mine.months, mine.days),
            ("Motorbike through the Sahara", "Dunes at dawn", self.morocco, "3,4", 10),
        )
        self.assertEqual(
            (mine.openness, mine.community, mine.copied_from), ("private", False, self.a)
        )
        # It gives no way into the original, or to its people.
        self.assertFalse(bucket.can_see(self.lian, self.a))
        self.assertEqual(bucket.community(self.sam)[0].taken, 1)
        self.assertTrue(pages.props(self.client, self.url)["found"][0]["mine"])

    def test_what_is_not_shared_cannot_be_copied_or_reported(self):
        self.client.force_login(self.lian)
        for do in ("add", "report"):
            answer = self.client.post(self.url, {"do": do, "code": self.private.code})
            self.assertEqual(answer.status_code, 404)
        self.assertFalse(Adventure.objects.filter(owner=self.lian).exists())

    def test_a_report_is_kept_once(self):
        self.client.force_login(self.lian)
        self.client.post(self.url, {"do": "report", "code": self.a.code, "reason": "spam"})
        self.client.post(self.url, {"do": "report", "code": self.a.code})
        self.assertEqual([r.reason for r in self.a.reports.all()], ["spam"])

    def test_the_page_shows_what_was_written_and_the_owners_name_only(self):
        follow(self.sam, self.jody, level="location")
        self.client.force_login(self.lian)
        found = pages.props(self.client, self.url + "?q=sahara")["found"]
        self.assertEqual(
            set(found[0]),
            {
                "code",
                "title",
                "notes",
                "place",
                "months",
                "season",
                "days",
                "days_max",
                "done",
                "by",
                "taken",
                "mine",
            },
        )
        self.assertEqual(found[0]["by"], self.jody.person.name)

    def test_sharing_is_a_tick_on_the_form(self):
        self.client.force_login(self.jody)
        edit = reverse("travel:adventure_edit", args=[self.private.code])
        self.client.post(
            edit, {"title": "Patagonia on foot", "openness": "private", "community": "on"}
        )
        self.private.refresh_from_db()
        self.assertTrue(self.private.community)

"""The wall between made-up test accounts and real people: neither finds,
follows, invites, sees, mails or is counted with the other."""

from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.http import HttpResponse
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import (
    agent,
    billing,
    bucket,
    business,
    contacts,
    follow_link,
    group,
    invites,
    leaderboard,
    mcp,
    notes,
    office,
    pots,
    wall,
)
from travel.models import Follow, Person, Place, Stay, TestSwitch, VisitedCountry

User = get_user_model()
LOCMEM = "django.core.mail.backends.locmem.EmailBackend"


def rpc(user, method: str, **params):
    reply = mcp.handle(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        user,
        {"read", "write", "budget"},
    )
    return reply.get("result", reply)


def mcp_call(user, tool: str, **arguments):
    return rpc(user, "tools/call", name=tool, arguments=arguments)


def person(name: str, test: bool = False):
    address = f"{name}@{wall.TEST_DOMAIN}" if test else f"{name}@example.com"
    user = User.objects.create_user(name, address, "pw-for-tests-1")
    if test:
        user.profile.is_test = True
        user.profile.save(update_fields=["is_test"])
    return user


class WallBase(TestCase):
    def setUp(self):
        self.robin = person("robin")  # real
        self.sam = person("sam")  # real
        self.ana = person("test-ana", test=True)
        self.bo = person("test-bo", test=True)
        # Switched on: while it is off a test account is signed out at once
        # (test_testset), and there would be nothing to keep apart.
        TestSwitch.objects.create(pk=1, on=True)


class SidesTests(WallBase):
    def test_who_is_on_which_side(self):
        self.assertTrue(wall.is_test(self.ana))
        self.assertFalse(wall.is_test(self.robin))
        self.assertFalse(wall.is_test(None))  # a visitor is a real person
        self.assertTrue(wall.same_side(self.ana, self.bo))
        self.assertTrue(wall.same_side(self.robin, self.sam))
        self.assertFalse(wall.same_side(self.ana, self.robin))
        self.assertFalse(wall.same_side(self.ana, None))
        self.assertEqual(wall.other_side_ids(self.robin), {self.ana.pk, self.bo.pk})
        self.assertEqual(wall.other_side_ids(self.ana), {self.robin.pk, self.sam.pk})
        self.assertEqual(
            set(User.objects.filter(wall.real()).values_list("pk", flat=True)),
            {self.robin.pk, self.sam.pk},
        )


class FollowTests(WallBase):
    def test_no_follow_can_join_the_two_sides_whoever_asks(self):
        for a, b in ((self.ana, self.robin), (self.robin, self.ana)):
            with self.assertRaises(wall.Apart):
                Follow.objects.create(follower=a, followed=b)
            with self.assertRaises(wall.Apart):
                Follow.objects.get_or_create(follower=a, followed=b)
        Follow.objects.create(follower=self.ana, followed=self.bo)
        Follow.objects.create(follower=self.robin, followed=self.sam)
        self.assertEqual(Follow.objects.count(), 2)

    def test_asking_by_name_on_the_website_reads_as_nobody_there(self):
        for me, them in ((self.ana, self.robin), (self.robin, self.ana)):
            self.client.force_login(me)
            for who in (them.username, them.email):
                self.client.post(reverse("travel:follow_request"), {"who": who})
        self.assertEqual(Follow.objects.count(), 0)
        self.assertEqual(invites.Invite.objects.count(), 0)
        self.assertEqual(mail.outbox, [])

    def test_asking_by_name_through_the_connector_reads_as_nobody_there(self):
        for me, them in ((self.ana, self.robin), (self.robin, self.ana)):
            mcp_call(me, "follow_someone", who=them.username)
        self.assertEqual(Follow.objects.count(), 0)
        self.assertEqual(mail.outbox, [])

    def test_a_follow_link_does_not_cross(self):
        token = follow_link.link(self.ana)
        here = reverse("travel:follow_join", args=[token])
        self.assertEqual(self.client.get(here).status_code, 404)  # a visitor is real
        self.client.force_login(self.robin)
        self.assertEqual(self.client.get(here).status_code, 404)
        self.client.post(here)
        self.assertEqual(Follow.objects.count(), 0)
        self.client.force_login(self.bo)
        self.assertEqual(self.client.get(here).status_code, 200)


class InviteTests(WallBase):
    def test_a_test_account_invites_nobody_by_email(self):
        self.assertEqual(invites.create(self.ana, "someone@example.com"), (None, None))
        self.assertEqual(invites.create(self.robin, f"x@{wall.TEST_DOMAIN}"), (None, None))

    def test_group_invitations_stay_on_one_side(self):
        trip = pots.create(self.ana, "Made-up pot")
        with self.assertRaises(group.GroupError):
            group.invite_email(self.ana, trip, "someone@example.com")
        with self.assertRaises(group.GroupError):
            group.invite_link(self.ana, trip)
        with self.assertRaises(group.GroupError):
            group.invite_user(self.ana, trip, self.robin)
        Follow.objects.create(follower=self.bo, followed=self.ana, status=Follow.Status.APPROVED)
        member = group.invite_user(self.ana, trip, self.bo)
        # The token in the wrong hands opens nothing.
        self.assertIsNone(group.find_invitation(self.robin, member.token))
        self.assertIsNotNone(group.find_invitation(self.bo, member.token))
        real = pots.create(self.robin, "Real pot")
        link = group.invite_link(self.robin, real)
        self.assertIsNone(group.find_invitation(self.ana, link.token))
        self.assertIsNotNone(group.find_invitation(self.sam, link.token))
        # The one email was to the invited test account: an address the mail
        # wall drops (MailTests), and none went to anyone real.
        self.assertEqual([m.to for m in mail.outbox], [[self.bo.email]])

    def test_a_pot_through_the_connector_does_not_find_the_other_side(self):
        reply = mcp_call(self.ana, "create_pot", name="Made-up pot", invite=[self.robin.username])
        self.assertIn("No account", str(reply))

    def test_travel_notes_are_closed_to_test_accounts(self):
        with self.assertRaises(notes.NoteError):
            notes.add(self.ana, "Someone", "someone@example.com")
        with self.assertRaises(notes.NoteError):
            notes.add(self.robin, "Ana", self.ana.email)

    def test_a_contact_is_not_linked_across(self):
        contact = Person.objects.create(owner=self.robin, name="Made-up friend")
        with self.assertRaises(contacts.LinkError):
            contacts.link(contact, self.ana)


class SharedPagesTests(WallBase):
    def adventure(self, owner, title):
        return bucket.Adventure.objects.create(owner=owner, title=title, community=True)

    def test_community_adventures_are_two_separate_lists(self):
        self.adventure(self.ana, "Made-up ridge walk")
        self.adventure(self.sam, "Real coast path")
        self.assertEqual([a.title for a in bucket.community(self.robin)], ["Real coast path"])
        self.assertEqual([a.title for a in bucket.community(self.bo)], ["Made-up ridge walk"])

    def test_an_adventure_link_does_not_cross(self):
        made = self.adventure(self.ana, "Made-up ridge walk")
        made.share_token = "t" * 30
        made.save(update_fields=["share_token"])
        self.assertIsNone(bucket.link_for(None, made.share_token))
        self.assertIsNone(bucket.link_for(self.robin, made.share_token))
        self.assertEqual(bucket.link_for(self.bo, made.share_token), made)
        with self.assertRaises(Exception):  # noqa: B017 - not found, whatever its class
            bucket.join_by_link(self.robin, made)

    def test_each_side_is_ranked_among_its_own(self):
        for user, codes in ((self.ana, "FR ES IT PT DE"), (self.robin, "FR"), (self.sam, "FR ES")):
            for code in codes.split():
                VisitedCountry.objects.create(user=user, country=code)
        leaderboard.everyone(fresh=True)
        with mock.patch.object(leaderboard, "MIN_FIELD", 1):
            robin = {m["key"]: m for m in leaderboard.board(self.robin)["metrics"]}
            ana = {m["key"]: m for m in leaderboard.board(self.ana)["metrics"]}
        # Robin is ranked with Sam alone: Ana's five countries are not in the field.
        self.assertEqual(robin["countries"]["all"], {"position": 2, "of": 2})
        self.assertEqual(ana["countries"]["all"], {"position": 1, "of": 1})


class MoneyAndCountsTests(WallBase):
    def test_test_accounts_spend_nothing_and_run_nothing(self):
        self.assertTrue(agent.over_limit(self.ana))
        self.assertEqual(billing.checkout_ref(self.ana), "")
        self.ana.is_staff = self.ana.is_superuser = True
        self.ana.save()
        self.assertFalse(office.allowed(self.ana))
        self.assertNotEqual(billing.plan(self.ana), billing.MAX)

    def test_a_test_account_with_rights_is_signed_out(self):
        self.ana.is_staff = True
        self.ana.save()
        self.client.force_login(self.ana)
        self.client.get(reverse("travel:money"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_a_test_account_cannot_reach_the_sign_in_settings(self):
        self.client.force_login(self.ana)
        for name in ("account_email", "account_change_password", "account_set_password"):
            self.assertRedirects(self.client.get(reverse(name)), "/", fetch_redirect_response=False)
        self.client.force_login(self.robin)
        self.assertEqual(self.client.get(reverse("account_email")).status_code, 200)

    def test_the_figures_leave_test_accounts_out(self):
        before = business.metrics()
        place = Place.objects.create(name="Madeupville", country="FR", lat=1, lng=1)
        for user in (self.ana, self.bo):
            Stay.objects.create(
                person=user.person,
                place=place,
                start_date=timezone.localdate(),
                end_date=timezone.localdate() + timedelta(days=3),
            )
        Follow.objects.create(follower=self.ana, followed=self.bo)
        after = business.metrics()
        self.assertEqual(before["accounts"], 2)
        for key in ("accounts", "new_week", "stays_month", "follows_month"):
            self.assertEqual(after[key], before[key], key)

    def test_shared_notes_are_not_a_test_accounts_to_write(self):
        names = {t["name"] for t in rpc(self.ana, "tools/list")["tools"]}
        self.assertFalse(names & mcp.NOT_FOR_TEST_ACCOUNTS)
        self.assertTrue(mcp.NOT_FOR_TEST_ACCOUNTS <= set(mcp.TOOLS))
        mine = {t["name"] for t in rpc(self.robin, "tools/list")["tools"]}
        self.assertTrue(mcp.NOT_FOR_TEST_ACCOUNTS <= mine)
        refused = rpc(self.ana, "tools/call", name="save_place_brief", arguments={})
        self.assertIn("Unknown tool", str(refused))


@override_settings(EMAIL_BACKEND="travel.wall.Mail", WALLED_EMAIL_BACKEND=LOCMEM)
class MailTests(WallBase):
    def send(self, *to):
        return mail.send_mail("Made-up subject", "Body", "from@example.com", list(to))

    def test_mail_to_a_test_address_is_dropped(self):
        self.assertEqual(self.send(self.ana.email), 0)
        self.assertEqual(mail.outbox, [])
        self.assertEqual(self.send(self.ana.email, f"Robin <{self.robin.email}>"), 1)
        self.assertEqual(mail.outbox[0].to, [f"Robin <{self.robin.email}>"])

    def test_nothing_leaves_while_a_test_account_acts(self):
        with wall.acting(self.ana):
            self.assertEqual(self.send(self.robin.email), 0)
        self.assertEqual(mail.outbox, [])
        with wall.acting(self.robin):
            self.assertEqual(self.send(self.sam.email), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_a_request_by_a_test_account_is_marked(self):
        seen = []
        self.client.force_login(self.ana)
        with mock.patch(
            "travel.views_money.render_page",
            side_effect=lambda *a, **k: seen.append(wall.acting_as_test()) or HttpResponse(""),
        ):
            self.client.get(reverse("travel:money"))
        self.assertEqual(seen, [True])
        self.assertFalse(wall.acting_as_test())

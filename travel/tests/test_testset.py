"""The made-up test accounts: the switch, the reset and the one-time link."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import mcp, testset, wall
from travel.models import Follow, Stay, TestSignIn, Trip
from travel.tests import pages

User = get_user_model()


def rpc(user, method: str, scopes=("read", "write", "budget"), **params):
    reply = mcp.handle(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, user, set(scopes)
    )
    return reply.get("result", reply)


def tool(user, name: str, **arguments):
    result = rpc(user, "tools/call", name=name, arguments=arguments)
    return result.get("structuredContent", result)


def token_of(link: str) -> str:
    return link.rstrip("/").rsplit("/", 1)[-1]


class Base(TestCase):
    def setUp(self):
        self.owner = User.objects.create_superuser("owner", "owner@example.com", "pw-for-tests-1")
        self.robin = User.objects.create_user("robin", "robin@example.com", "pw-for-tests-1")
        # Staff who run the back office, but are not the owner.
        self.staff = User.objects.create_user(
            "staff", "staff@example.com", "pw-for-tests-1", is_staff=True
        )
        self.staff.user_permissions.add(Permission.objects.get(codename="change_proposal"))

    def on(self):
        testset.turn(self.owner, True)
        return {u.username: u for u in testset.users()}


class SwitchTests(Base):
    def test_it_is_off_until_the_owner_turns_it_on(self):
        self.assertFalse(testset.is_on())
        self.assertEqual(testset.users().count(), 0)
        for other in (self.robin, self.staff):
            with self.assertRaises(testset.TestSetError):
                testset.turn(other, True)
        self.assertFalse(testset.is_on())
        testset.turn(self.owner, True)
        self.assertTrue(testset.is_on())
        self.assertEqual(testset.users().count(), len(testset.PEOPLE))

    def test_no_link_while_it_is_off(self):
        people = self.on()
        testset.turn(self.owner, False)
        with self.assertRaises(testset.TestSetError):
            testset.link(self.owner, "test-ana")
        self.assertEqual(TestSignIn.objects.count(), 0)
        self.assertEqual(len(people), len(testset.PEOPLE))  # still there, just shut

    def test_turning_it_off_kills_links_and_signs_test_accounts_out(self):
        self.on()
        link = testset.link(self.owner, "test-ana")
        self.client.get(reverse("travel:test_sign_in", args=[token_of(link)]))
        self.assertEqual(self.client.get(reverse("travel:money")).status_code, 200)
        unused = testset.link(self.owner, "test-bo")
        testset.turn(self.owner, False)
        self.client.get(reverse("travel:money"))
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(
            self.client.get(reverse("travel:test_sign_in", args=[token_of(unused)])).status_code,
            404,
        )
        testset.turn(self.owner, True)  # and a link from before stays dead
        self.assertEqual(
            self.client.get(reverse("travel:test_sign_in", args=[token_of(unused)])).status_code,
            404,
        )


class PeopleTests(Base):
    def test_the_set_is_as_described(self):
        people = self.on()
        self.assertEqual(sorted(people), sorted(p[0] for p in testset.PEOPLE))
        for user in people.values():
            self.assertTrue(wall.is_test(user))
            self.assertFalse(user.has_usable_password())
            self.assertTrue(wall.test_address(user.email))
            self.assertFalse(user.is_staff or user.is_superuser)
        self.assertEqual(len({u.profile.home_currency for u in people.values()}), 6)
        self.assertGreaterEqual(len({u.profile.language for u in people.values()}), 4)
        fay = people["test-fay"]
        self.assertFalse(fay.profile.complimentary)  # the free plan
        self.assertFalse(Follow.objects.filter(follower=fay).exists())
        self.assertFalse(Follow.objects.filter(followed=fay).exists())
        approved = Follow.Status.APPROVED
        ana, bo, chidi, dara = (people[f"test-{n}"] for n in ("ana", "bo", "chidi", "dara"))
        both = Follow.objects.filter(status=approved)
        self.assertTrue(both.filter(follower=ana, followed=bo).exists())
        self.assertTrue(both.filter(follower=bo, followed=ana).exists())
        self.assertTrue(both.filter(follower=chidi, followed=ana).exists())  # one way
        self.assertFalse(Follow.objects.filter(follower=ana, followed=chidi).exists())
        self.assertEqual(
            Follow.objects.get(follower=dara, followed=bo).status, Follow.Status.REQUESTED
        )
        pot = Trip.objects.get(title=testset.POT)
        self.assertEqual(pot.members.filter(status="joined").count(), 3)
        self.assertEqual(pot.costs.count(), 3)
        trip = Trip.objects.get(title=testset.TRIP)
        self.assertEqual(trip.members.filter(status="joined").count(), 3)
        self.assertEqual(trip.members.filter(status="invited").count(), 1)
        self.assertGreaterEqual(Stay.objects.filter(person__user__in=people.values()).count(), 6)
        # Shared with followers, so overlaps between them show.
        self.assertFalse(
            Stay.objects.filter(person__user__in=people.values(), visibility="private").exists()
        )
        # Building it wrote to nobody.
        self.assertEqual([m for m in mail.outbox if not wall.test_address(m.to[0])], [])

    def test_reset_goes_back_to_the_start_and_touches_nobody_real(self):
        people = self.on()
        ana = people["test-ana"]
        Stay.objects.filter(person=ana.person).delete()
        Trip.objects.create(owner=ana, title="Made during a test")
        mine = Trip.objects.create(owner=self.robin, title="Robin's own trip")
        testset.reset(self.owner)
        self.assertFalse(Trip.objects.filter(title="Made during a test").exists())
        self.assertTrue(Trip.objects.filter(pk=mine.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.robin.pk).exists())
        again = {u.username: u for u in testset.users()}
        self.assertEqual(sorted(again), sorted(people))
        self.assertTrue(Stay.objects.filter(person=again["test-ana"].person).exists())
        with self.assertRaises(testset.TestSetError):
            testset.reset(self.staff)

    def test_reset_deletes_nothing_that_does_not_look_like_a_test_account(self):
        self.on()
        # A real account that somehow carried the mark is never deleted.
        self.robin.profile.is_test = True
        self.robin.profile.save()
        with self.assertRaises(testset.TestSetError):
            testset.reset(self.owner)
        self.assertTrue(User.objects.filter(pk=self.robin.pk).exists())
        self.assertEqual(testset.users().count(), len(testset.PEOPLE) + 1)  # nothing half done

    def test_a_real_account_with_a_test_name_is_left_alone(self):
        taken = User.objects.create_user("test-ana", "someone@example.com", "pw-for-tests-1")
        with self.assertRaises(testset.TestSetError):
            testset.turn(self.owner, True)
        self.assertFalse(testset.is_on())  # nothing half done
        self.assertFalse(wall.is_test(User.objects.get(pk=taken.pk)))


class LinkTests(Base):
    def test_a_link_signs_in_once(self):
        self.on()
        link = testset.link(self.owner, "test-ana")
        here = reverse("travel:test_sign_in", args=[token_of(link)])
        self.assertTrue(link.endswith(here))
        self.assertRedirects(
            self.client.get(here), reverse("travel:timeline"), fetch_redirect_response=False
        )
        signed_in = User.objects.get(pk=self.client.session["_auth_user_id"])
        self.assertEqual(signed_in.username, "test-ana")
        self.client.logout()
        self.assertEqual(self.client.get(here).status_code, 404)  # used

    def test_a_link_expires(self):
        self.on()
        link = testset.link(self.owner, "test-ana")
        TestSignIn.objects.update(created=timezone.now() - timedelta(minutes=testset.MINUTES + 1))
        here = reverse("travel:test_sign_in", args=[token_of(link)])
        self.assertEqual(self.client.get(here).status_code, 404)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_only_the_token_s_hash_is_kept(self):
        self.on()
        token = token_of(testset.link(self.owner, "test-ana"))
        row = TestSignIn.objects.get()
        self.assertNotIn(token, row.token_hash)
        self.assertEqual(len(row.token_hash), 64)

    def test_a_link_never_opens_a_real_or_an_owner_s_account(self):
        self.on()
        for name in ("robin", "owner", "staff", "nobody-at-all", ""):
            with self.assertRaises(testset.TestSetError) as real:
                testset.link(self.owner, name)
            # A real account and no account read the same.
            self.assertIn("No test account", str(real.exception))
        self.assertEqual(TestSignIn.objects.count(), 0)

    def test_a_link_for_an_account_that_gained_rights_or_lost_its_mark_opens_nothing(self):
        people = self.on()
        for change in ("staff", "superuser", "real", "inactive"):
            user = people["test-bo"]
            link = testset.link(self.owner, "test-bo")
            if change == "staff":
                User.objects.filter(pk=user.pk).update(is_staff=True)
            elif change == "superuser":
                User.objects.filter(pk=user.pk).update(is_superuser=True)
            elif change == "inactive":
                User.objects.filter(pk=user.pk).update(is_active=False)
            else:
                user.profile.is_test = False
                user.profile.save()
            here = reverse("travel:test_sign_in", args=[token_of(link)])
            self.assertEqual(self.client.get(here).status_code, 404, change)
            self.assertNotIn("_auth_user_id", self.client.session)
            User.objects.filter(pk=user.pk).update(
                is_staff=False, is_superuser=False, is_active=True
            )
            user.profile.is_test = True
            user.profile.save()

    def test_a_row_pointed_at_a_real_account_opens_nothing(self):
        # Even if a row for a real account existed, the link would not open it.
        self.on()
        token = token_of(testset.link(self.owner, "test-ana"))
        TestSignIn.objects.update(user=self.owner)
        here = reverse("travel:test_sign_in", args=[token])
        self.assertEqual(self.client.get(here).status_code, 404)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_only_the_owner_makes_links(self):
        self.on()
        for other in (self.robin, self.staff, testset.users().first()):
            with self.assertRaises(testset.TestSetError):
                testset.link(other, "test-ana")

    def test_signing_in_replaces_whoever_was_signed_in(self):
        self.on()
        self.client.force_login(self.owner)
        link = testset.link(self.owner, "test-ana")
        self.client.get(reverse("travel:test_sign_in", args=[token_of(link)]))
        signed_in = User.objects.get(pk=self.client.session["_auth_user_id"])
        self.assertEqual(signed_in.username, "test-ana")
        self.assertEqual(self.client.get(reverse("travel:office")).status_code, 404)


class OfficeAndConnectorTests(Base):
    def test_the_back_office_switches_resets_and_shows_a_link_once(self):
        self.client.force_login(self.owner)
        office = reverse("travel:office")
        self.assertFalse(pages.props(self.client, office)["test_accounts"]["on"])
        self.client.post(office, {"do": "test_on"})
        shown = pages.props(self.client, office)["test_accounts"]
        self.assertTrue(shown["on"])
        self.assertEqual(len(shown["people"]), len(testset.PEOPLE))
        self.assertIsNone(shown["link"])
        self.client.post(office, {"do": "test_link", "username": "test-ana"})
        link = pages.props(self.client, office)["test_accounts"]["link"]
        self.assertEqual(link["username"], "test-ana")
        self.assertIn("/test/in/", link["url"])
        self.assertIsNone(pages.props(self.client, office)["test_accounts"]["link"])  # once
        self.client.post(office, {"do": "test_reset"})
        self.client.post(office, {"do": "test_off"})
        self.assertFalse(testset.is_on())

    def test_staff_who_are_not_the_owner_see_none_of_it(self):
        self.client.force_login(self.staff)
        office = reverse("travel:office")
        self.assertIsNone(pages.props(self.client, office)["test_accounts"])
        self.client.post(office, {"do": "test_on"})
        self.assertFalse(testset.is_on())

    def test_the_tools_are_the_owner_s_alone(self):
        names = {"list_test_accounts", "get_test_sign_in_link", "reset_test_accounts"}
        listed = {t["name"] for t in rpc(self.owner, "tools/list")["tools"]}
        self.assertTrue(names <= listed)
        self.on()
        for other in (self.robin, self.staff, testset.users().first()):
            self.assertFalse(names & {t["name"] for t in rpc(other, "tools/list")["tools"]})
            for name in names:
                self.assertIn("Unknown tool", str(tool(other, name, username="test-ana")))
        self.assertEqual(TestSignIn.objects.count(), 0)

    def test_the_owner_gets_a_link_through_the_connector(self):
        self.assertIn("off", str(tool(self.owner, "get_test_sign_in_link", username="test-ana")))
        self.on()
        state = tool(self.owner, "list_test_accounts")
        self.assertTrue(state["on"])
        self.assertEqual(len(state["people"]), len(testset.PEOPLE))
        got = tool(self.owner, "get_test_sign_in_link", username="test-chidi")
        self.client.get(reverse("travel:test_sign_in", args=[token_of(got["link"])]))
        signed_in = User.objects.get(pk=self.client.session["_auth_user_id"])
        self.assertEqual(signed_in.username, "test-chidi")
        self.assertIn(
            "No test account", str(tool(self.owner, "get_test_sign_in_link", username="robin"))
        )
        would = tool(self.owner, "reset_test_accounts", dry_run=True)
        self.assertTrue(would["dry_run"])
        self.assertIn("back to their start", tool(self.owner, "reset_test_accounts")["done"])

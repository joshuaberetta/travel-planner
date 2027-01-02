"""One switch per feature: the short menu of a new account, the unchanged one
of an account from before, and features open only by invitation."""

import importlib
import json
from datetime import date

from django.apps import apps
from django.test import TestCase, override_settings
from django.urls import reverse

from travel import account_data, board, bucket, claims, mcp, switches, testset
from travel.models import Adventure, Expense, Profile
from travel.models_board import Board

from . import pages
from .factories import follow, full_menu, invite_to, make_user

CLAIM_PAGES = ("claims", "policy_edit", "claim_create")
TODAY = date(2026, 12, 20)
BOARD_PAGES = ("boards", "threads")


class Base(TestCase):
    def setUp(self):
        self.kit, self.robin = make_user("kit"), make_user("robin")
        self.client.force_login(self.kit)

    def nav(self, name="stay_list"):
        return pages.page(self.client, reverse(f"travel:{name}"))["shared"]["nav"]

    def keys(self, name="stay_list"):
        return [i["key"] for i in self.nav(name)["items"]]

    def tabs(self, name):
        return [t["label"] for t in self.nav(name)["tabs"]]

    def fresh(self, user):
        return Profile.objects.get(user=user)

    def call(self, user, tool, /, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            user,
            {"read", "write", "budget"},
            "mcp:Claude",
        )
        return reply.get("error") or reply["result"]

    def tools(self, user):
        reply = mcp.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, user, {"read", "write", "budget"}
        )
        return {t["name"] for t in reply["result"]["tools"]}


class MenuTests(Base):
    SHORT = ["dashboard", "plans", "trips", "bookings", "todo", "overlaps", "people"]

    def test_a_new_account_has_the_short_menu(self):
        self.assertEqual(self.keys(), self.SHORT)
        self.assertEqual(self.tabs("stay_list"), ["Timeline", "Map", "List", "Decide"])
        with override_settings(AGENT_ENABLED=True):
            self.assertEqual(self.keys(), ["dashboard", "assistant", *self.SHORT[1:]])
            self.assertIn("Guides", self.tabs("todo"))

    def test_something_in_it_brings_a_feature_in_until_the_person_chooses(self):
        Expense.objects.create(
            owner=self.kit, description="Tea", category="food", actual=3, currency="EUR", date=TODAY
        )
        self.assertIn("money", self.keys())
        self.client.post(reverse("travel:menu_switch"), {"key": "money", "on": ""})
        self.assertEqual(self.keys(), self.SHORT)
        self.client.post(reverse("travel:menu_switch"), {"key": "lines", "on": "1"})
        self.assertIn("Lines", self.tabs("stay_list"))
        self.assertEqual(self.fresh(self.kit).menu, {"money": False, "lines": True})

    def test_left_out_of_the_menu_a_page_still_opens_with_its_tabs(self):
        for name in ("money", "bucket", "starred", "history", "lines", "ideas", "whats_on"):
            self.assertEqual(self.client.get(reverse(f"travel:{name}")).status_code, 200, name)
        self.assertEqual(self.tabs("history_together"), ["You", "Together", "Friends"])
        self.assertIn("Lines", self.tabs("lines"))
        self.assertIn("add_expense", self.tools(self.kit))

    def test_home_leaves_out_what_is_not_in_the_menu(self):
        home = reverse("travel:dashboard")
        self.assertIsNone(pages.props(self.client, home)["totals"])
        self.assertEqual(pages.props(self.client, home)["bookings"], [])
        switches.choose(self.kit, {"money": True})
        self.assertIsNotNone(pages.props(self.client, home)["totals"])

    def test_an_invitation_opens_with_the_bucket_list_off(self):
        follow(self.kit, self.robin)
        follow(self.robin, self.kit)
        adventure = Adventure.objects.create(owner=self.robin, title="Walk the made-up ridge")
        switches.choose(self.kit, {"bucket": False})
        bucket.invite(self.robin, adventure, self.kit)
        page = self.client.get(reverse("travel:adventure_detail", args=[adventure.code]))
        self.assertEqual(page.status_code, 200)
        self.assertNotIn("bucket", self.keys())

    def test_profile_lists_the_choices_and_never_the_invited(self):
        listed = pages.props(self.client, reverse("travel:profile"))
        self.assertEqual([f["key"] for f in listed["menu"]], list(switches.CHOICES))
        self.assertEqual(listed["boards_url"], "")
        self.assertNotIn("claims", json.dumps(listed["push"]))
        answer = self.client.post(reverse("travel:menu_switch"), {"key": "claims", "on": "1"})
        self.assertEqual(answer.status_code, 404)

    def test_the_connector_shows_and_changes_the_choices_only(self):
        got = self.call(self.kit, "get_settings")["structuredContent"]["settings"]
        menu = {s["setting"]: s["value"] for s in got if s["setting"].startswith("menu_")}
        self.assertEqual(menu, {f"menu_{k}": False for k in switches.CHOICES})
        dry = self.call(self.kit, "update_settings", settings={"menu_lines": True}, dry_run=True)
        self.assertEqual(
            dry["structuredContent"]["changed"], {"menu_lines": {"was": False, "now": True}}
        )
        self.assertEqual(self.fresh(self.kit).menu, {})
        self.call(self.kit, "update_settings", settings={"menu_lines": True})
        self.assertEqual(self.fresh(self.kit).menu, {"lines": True})
        for key in ("invited", "menu_claims"):
            self.assertIn(
                "Nothing was done",
                json.dumps(self.call(self.kit, "update_settings", settings={key: True})),
            )


class MigrationTests(Base):
    def run_it(self):
        importlib.import_module("travel.migrations.0104_feature_switches").keep_as_it_is(apps, None)

    def test_accounts_from_before_keep_their_menu_and_what_they_use(self):
        owner = make_user("owner")
        owner.is_superuser = True
        owner.save()
        lian, bo = make_user("lian"), make_user("bo")
        claims.save_policy(lian, {"insurer": "Sample Travel Cover"})
        bo.profile.claims_connector = True
        bo.profile.save()
        Board.objects.create(owner=self.robin, name="Spring")
        switches.choose(self.kit, {"money": False})
        for _again in range(2):
            self.run_it()
            held = {p.user.username: p.invited for p in Profile.objects.all()}
            self.assertEqual(
                held,
                {
                    "kit": [],
                    "robin": ["boards"],
                    "lian": ["claims"],
                    "bo": ["claims"],
                    "owner": ["boards", "claims"],
                },
            )
            # Packing lists came later, and are off until someone turns them on.
            before = [k for k in switches.CHOICES if k != "packing"]
            self.assertEqual(self.fresh(lian).menu, dict.fromkeys(before, True))
            self.assertFalse(self.fresh(self.kit).menu["money"])  # their own word stands
        self.client.force_login(lian)
        self.assertEqual(
            self.keys(),
            [
                *("dashboard", "plans", "trips", "bookings", "todo", "money", "whats_on", "ideas"),
                *("overlaps", "people", "history"),
            ],
        )
        self.assertEqual(self.tabs("money"), ["Spending", "Insurance claims"])
        self.assertEqual(
            self.tabs("stay_list"), ["Timeline", "Lines", "Map", "List", "Decide", "Where next"]
        )


class InvitedTests(Base):
    def test_pages_and_tools_only_for_who_was_invited(self):
        for u in (self.kit, self.robin):
            u.profile.claims_connector = True
            u.profile.save()
        invite_to(self.robin, "claims", "boards")
        both = switches.tools("claims") | switches.tools("boards")
        for user, status in ((self.kit, 404), (self.robin, 200)):
            self.client.force_login(user)
            for name in CLAIM_PAGES + BOARD_PAGES:
                got = self.client.get(reverse(f"travel:{name}")).status_code
                self.assertEqual(got, status, (user, name))
        self.assertFalse(both & self.tools(self.kit))
        self.assertLessEqual(both, self.tools(self.robin))
        self.assertIn("Unknown tool", json.dumps(self.call(self.kit, "list_boards")))
        self.assertIn("Unknown tool", json.dumps(self.call(self.kit, "list_policies")))
        for user in (self.kit, self.robin):  # the instructions name neither, to anyone
            said = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, user, {"read"})
            for word in ("board", "claim"):
                self.assertNotIn(word, said["result"]["instructions"].lower())
        # The claims switch for assistants still applies on top.
        self.robin.profile.claims_connector = False
        self.robin.profile.save()
        self.assertFalse(switches.tools("claims") & self.tools(self.robin))

    def test_a_visitor_is_asked_to_sign_in(self):
        self.client.logout()
        for name in ("claims", "boards"):
            self.assertEqual(self.client.get(reverse(f"travel:{name}")).status_code, 302)

    def test_claims_stand_by_themselves_without_money(self):
        invite_to(self.kit, "claims")
        nav = self.nav("claims")
        self.assertEqual(nav["items"][-1]["key"], "claims")
        self.assertEqual([i["key"] for i in nav["items"] if i["active"]], ["claims"])
        self.assertEqual(nav["tabs"], [])
        full_menu(self.kit)
        self.assertNotIn("claims", self.keys())
        self.assertEqual(self.tabs("claims"), ["Spending", "Insurance claims"])

    def test_the_agents_link_works_whatever_the_owners_switch_says(self):
        _board, token = board.create(self.kit, "Made-up trip", "Concierge", 7)
        self.assertNotIn("boards", self.fresh(self.kit).invited)
        self.client.logout()
        address = reverse("travel:board_link", args=[token])
        self.assertContains(self.client.get(address), "Made-up trip")
        sent = self.client.post(address, {"do": "add", "title": "A room", "waiting_on": "owner"})
        self.assertContains(sent, "Added card")

    def test_everything_off_the_export_still_has_it_all(self):
        claims.save_policy(self.kit, {"insurer": "Sample Travel Cover"})
        Expense.objects.create(
            owner=self.kit, description="Tea", category="food", actual=3, currency="EUR", date=TODAY
        )
        switches.choose(self.kit, dict.fromkeys(switches.CHOICES, False))
        said = json.dumps(account_data.export(self.kit), default=str)
        self.assertIn("Sample Travel Cover", said)
        self.assertIn("Tea", said)

    def test_a_hidden_kind_of_notification_keeps_its_setting(self):
        from travel import push

        push.set_kinds(self.kit, [])
        self.assertNotIn("claims", self.fresh(self.kit).push_off)
        invite_to(self.kit, "claims")
        push.set_kinds(self.kit, [])
        self.assertIn("claims", self.fresh(self.kit).push_off)


class OwnerTests(Base):
    def setUp(self):
        super().setUp()
        self.owner = make_user("owner")
        self.owner.is_staff = self.owner.is_superuser = True
        self.owner.save()

    def test_the_back_office_invites_and_takes_it_back(self):
        self.client.force_login(self.owner)
        office = reverse("travel:office")
        [row] = pages.props(self.client, office + "?q=robin")["accounts"]
        self.assertEqual(
            [(f["key"], f["on"]) for f in row["invited"]], [("claims", False), ("boards", False)]
        )
        post = {"do": "invite", "username": "robin", "feature": "boards"}
        with self.assertLogs("travel.switches", "INFO"):
            self.client.post(office, post)
        self.assertEqual(self.fresh(self.robin).invited, ["boards"])
        self.client.post(office, {**post, "feature": "money"})
        self.client.post(office, {**post, "do": "uninvite"})
        self.assertEqual(self.fresh(self.robin).invited, [])

    def test_only_the_owner(self):
        from django.contrib.auth.models import Permission

        self.kit.is_staff = True
        self.kit.save()
        self.kit.user_permissions.add(Permission.objects.get(codename="change_proposal"))
        office = reverse("travel:office")
        [row] = pages.props(self.client, office + "?q=robin")["accounts"]
        self.assertEqual(row["invited"], [])
        self.client.post(office, {"do": "invite", "username": "robin", "feature": "boards"})
        self.assertEqual(self.fresh(self.robin).invited, [])
        self.assertNotIn("set_invited_feature", self.tools(self.kit))

    def test_the_owners_tool(self):
        ask = {"who": "robin", "feature": "claims", "on": True}
        dry = self.call(self.owner, "set_invited_feature", dry_run=True, **ask)
        self.assertEqual(dry["structuredContent"]["invited"], ["claims"])
        self.assertEqual(self.fresh(self.robin).invited, [])
        self.call(self.owner, "set_invited_feature", **ask)
        self.assertEqual(self.fresh(self.robin).invited, ["claims"])
        bad = self.call(self.owner, "set_invited_feature", who="robin", feature="money", on=True)
        self.assertIn("feature is one of", json.dumps(bad))

    def test_the_test_accounts(self):
        testset.reset(self.owner)
        ana, fay = (Profile.objects.get(user__username=f"test-{n}") for n in ("ana", "fay"))
        self.assertEqual(ana.menu, dict.fromkeys(switches.CHOICES, True))
        self.assertEqual(ana.invited, ["claims", "boards"])
        self.assertEqual((fay.menu, fay.invited), ({}, []))

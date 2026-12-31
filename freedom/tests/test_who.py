"""Who can open it. The addresses and tools are read from the app's own lists,
so a new one can't be forgotten here."""

import re

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import get_resolver

from freedom import tools, urls, worth
from freedom.models import Holding
from travel import assistant, office, plug, switches, testset
from travel.tests import pages
from travel.tests.factories import follow, invite_to, make_group_trip

from .base import SCOPES, Base

NAMES = {t.name for t in tools.TOOLS}


def addresses(code="k3x9qa"):
    """Every address of the app, with a code where one belongs."""
    out = []
    for pattern in urls.urlpatterns:
        out.append("/" + re.sub(r"<[^>]+>", code, str(pattern.pattern)))
    assert len(out) == len(urls.urlpatterns)
    return out


class WhoTests(Base):
    def everywhere(self, status, code="k3x9qa"):
        for address in addresses(code):
            for method in (self.client.get, self.client.post):
                for extra in ({}, {"HTTP_X_PAGE": "1"}):
                    with self.subTest(address=address, method=method.__name__):
                        self.assertEqual(method(address, **extra).status_code, status)

    def test_nobody_else_finds_it(self):
        account = worth.save(self.robin, name="Zumbrax Broker", code="")
        follow(self.kit, self.robin, "full")
        pot = make_group_trip(self.robin, members=[self.kit])
        pot.pot = True
        pot.save()
        make_group_trip(self.robin, members=[self.kit])
        self.client.force_login(self.kit)
        self.everywhere(404, account.code)
        self.client.logout()
        self.everywhere(404, account.code)
        self.assertIn("/worth", addresses())  # no redirect to give it away

    def test_the_answer_is_that_of_a_page_that_is_not_there(self):
        self.client.force_login(self.kit)
        here, nowhere = self.client.get("/worth/"), self.client.get("/no-such-page/")
        strip = lambda r: re.sub(rb"/worth/|/no-such-page/", b"", r.content)  # noqa: E731
        strip_token = lambda b: re.sub(rb'value="[A-Za-z0-9]{64}"', b"", b)  # noqa: E731
        self.assertEqual(strip_token(strip(here)), strip_token(strip(nowhere)))
        self.assertEqual(set(here.headers), set(nowhere.headers))

    def test_every_tool_is_unknown_to_everyone_else(self):
        self.assertTrue(NAMES)
        self.assertLessEqual(NAMES, self.tools(self.robin))
        for user, scopes in ((self.kit, SCOPES), (self.robin, {"read", "write", "budget"})):
            self.assertEqual(self.tools(user, scopes) & NAMES, set())
            for name in NAMES:
                self.assertIn("Unknown tool", self.call(user, name, scopes)["message"])
        self.assertEqual({t.scope for t in tools.TOOLS}, {"private_money"})

    def test_it_is_mentioned_to_nobody_else(self):
        for url in ("/", "/profile/", "/plans/", "/money/", "/search/?q=worth", "/apps/"):
            self.client.force_login(self.kit)
            page = self.client.get(url, follow=True)
            for word in ("/worth", "Net worth", "freedom"):
                self.assertNotContains(page, word, status_code=page.status_code)

    def test_an_invited_person_has_it_in_the_menu(self):
        shared = pages.page(self.client, "/worth/")["shared"]
        mine = shared["nav"]["items"][-1]
        self.assertEqual((mine["key"], mine["url"], mine["active"]), ("freedom", "/worth/", True))
        self.assertEqual(self.client.get("/worth").status_code, 200)
        self.assertEqual(self.client.get("/worth/")["Cache-Control"], "private, no-store")

    def test_taking_the_invitation_away_closes_it_and_keeps_what_is_there(self):
        worth.save(self.robin, name="Zumbrax Broker")
        self.robin.profile.invited = []
        self.robin.profile.save()
        self.everywhere(404)
        self.assertEqual(self.tools(self.robin) & NAMES, set())
        self.assertEqual(Holding.objects.count(), 1)

    @override_settings(PRIVATE_MONEY_KEY="")
    def test_without_a_key_it_is_not_there_for_the_invited_either(self):
        self.everywhere(404)
        self.assertEqual(self.tools(self.robin) & NAMES, set())
        self.assertNotContains(self.client.get("/"), "/worth")
        self.assertEqual(plug.scopes(self.robin), {})
        self.assertNotIn("freedom", switches.invitable())

    @override_settings(PRIVATE_MONEY_KEY="not a key")
    def test_a_mistyped_key_is_no_key(self):
        self.everywhere(404)

    def test_two_invited_people_see_their_own(self):
        account = worth.save(self.robin, name="Zumbrax Broker")
        invite_to(self.kit, "freedom")
        self.client.force_login(self.kit)
        self.assertEqual(pages.props(self.client, "/worth/")["holdings"], [])
        self.client.post("/worth/account/", {"do": "remove", "code": account.code})
        self.client.post("/worth/account/", {"code": account.code, "name": "Mine now"})
        self.assertEqual([h.name for h in worth.holdings(self.robin)], ["Zumbrax Broker"])
        self.assertTrue(
            self.call(self.kit, "save_net_worth_account", code=account.code, name="x")["isError"]
        )


class InvitingTests(Base):
    def setUp(self):
        super().setUp()
        self.owner = get_user_model().objects.create_superuser("owner", "o@example.org", "pw-1")

    def test_only_the_back_office_page_invites(self):
        reply = self.call(self.owner, "set_invited_feature", who="kit", feature="freedom", on=True)
        self.assertIn("feature is one of", reply["message"])
        self.assertNotIn("freedom", str(self.rpc(self.owner, "tools/list")))
        office.invite(self.owner, self.kit, "freedom", True)
        self.assertEqual(switches.invited(self.kit), {"freedom"})
        with self.assertRaises(office.ServiceError):
            office.invite(self.robin, self.kit, "freedom", False)

    def test_an_invitation_outlives_a_key_that_is_missing_for_a_while(self):
        with override_settings(PRIVATE_MONEY_KEY=""):
            office.invite(self.owner, self.robin, "boards", True)
        self.assertEqual(switches.invited(self.robin), {"freedom", "boards"})

    def test_the_back_office_says_only_whether_it_is_on(self):
        worth.save(self.robin, name="Zumbrax Broker")
        row = office.accounts("robin", by=self.owner)[0]
        self.assertIn(
            {"key": "freedom", "label": "Net worth and freedom goal", "on": True}, row["invited"]
        )
        self.assertNotIn("Zumbrax", str(row))

    def test_of_the_made_up_accounts_only_the_one_with_everything_has_it(self):
        testset.turn(self.owner, True)
        for _ in range(2):  # as first built, and again after a reset
            self.assertEqual(testset.users().count(), len(testset.PEOPLE))
            for user in testset.users():
                has = user.username == testset.ALL_ON
                self.client.force_login(user)
                for address in ("/worth", "/worth/"):
                    with self.subTest(user=user.username, address=address):
                        answer = self.client.get(address)
                        self.assertEqual(answer.status_code, 200 if has else 404)
                self.assertEqual("freedom" in user.profile.invited, has)
                self.assertEqual(self.tools(user) & NAMES, NAMES if has else set())
                # Not by invitation: open to them all, as to everyone, with the key.
                self.assertEqual(self.client.get("/vaccinations/").status_code, 200)
            testset.reset(self.owner)

    def test_without_a_key_no_made_up_account_has_it(self):
        with override_settings(PRIVATE_MONEY_KEY=""):
            testset.turn(self.owner, True)
            for user in testset.users():
                self.assertNotIn("freedom", user.profile.invited)
                self.client.force_login(user)
                self.assertEqual(self.client.get("/worth/").status_code, 404)


class NoStrayAddressTests(Base):
    def test_the_list_of_addresses_is_the_whole_list(self):
        mine = [p for p in get_resolver().url_patterns if getattr(p, "app_name", "") == "freedom"]
        self.assertEqual(sum(len(p.url_patterns) for p in mine), len(urls.urlpatterns))


class VeeTests(Base):
    def test_vee_has_no_tool_for_it_and_knows_to_say_so(self):
        self.assertIn("You can't see it", assistant.system(self.robin))
        self.assertNotIn("worth", assistant.system(self.kit).lower())
        self.assertNotIn("private_money", assistant._scopes(self.robin))
        offered = {t.get("name") for t in assistant.tools(self.robin)}
        self.assertEqual(offered & NAMES, set())

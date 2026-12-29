"""The user's own default for the timeline, lines, map and list
(travel/plans_view.py). Everyone here is made up."""

import json

from django.test import TestCase

from travel import mcp, plans_view
from travel.models import Follow

from .factories import follow, make_contact, make_user
from .pages import props

PAGES = ("/", "/map/", "/lines/", "/stays/")


class PlansViewTests(TestCase):
    def setUp(self):
        self.kit = make_user("kit")
        self.ana = make_user("ana")
        self.bo = make_contact(self.kit, "Bo")
        self.client.force_login(self.kit)

    def saved(self, url="/"):
        got = props(self.client, url)
        return (got.get("feed") or got)["saved"]

    def keep(self, **view):
        return self.client.post("/plans-default/", {"view": json.dumps(view), "next": "/map/"})

    def tool(self, user, name, **arguments):
        user = type(user).objects.get(pk=user.pk)  # as a new request would
        out = mcp._tools_call(user, {"read", "write"}, {"name": name, "arguments": arguments}, "t")
        text = out["content"][0]["text"]
        return text if out.get("isError") else json.loads(text)

    def test_there_is_none_until_one_is_kept_and_every_page_opens_with_it(self):
        for url in PAGES:
            self.assertIsNone(self.saved(url), url)
        view = {
            "people": [self.kit.person.pk, self.bo.pk],
            "ideas": True,
            "past": False,
            "category": ["work"],
            "status": [],
        }
        self.assertRedirects(self.keep(**view), "/map/", fetch_redirect_response=False)
        for url in PAGES:
            self.assertEqual(self.saved(url), view, url)
        self.client.post("/plans-default/", {"do": "forget"})
        self.assertIsNone(self.saved())

    def test_what_makes_no_sense_changes_nothing(self):
        self.keep(people="near")
        for bad in (
            {"people": "nobody"},
            {"people": []},
            {"people": [self.ana.person.pk]},  # not someone kit follows
            {"ideas": "yes"},
            {"category": ["fun"]},
        ):
            self.keep(**bad)
            self.assertEqual(self.saved()["people"], "near", bad)
            self.assertIs(self.saved()["ideas"], False)
        for raw in ("nonsense", "[]", "3"):
            self.assertEqual(
                self.client.post("/plans-default/", {"view": raw}).status_code, 302, raw
            )
        self.assertEqual(self.client.get("/plans-default/").status_code, 405)

    def test_someone_who_is_gone_drops_out_and_with_nobody_left_it_is_only_the_user(self):
        follow(self.kit, self.ana, "details")
        self.keep(people=[self.ana.person.pk, self.bo.pk])
        Follow.objects.all().delete()
        self.assertEqual(self.saved()["people"], [self.bo.pk])
        self.bo.delete()
        self.assertEqual(self.saved()["people"], "me")

    def test_the_connector_reads_and_changes_the_same_default(self):
        self.tool(
            self.kit,
            "update_settings",
            settings={"timeline_people": [self.bo.pk], "timeline_ideas": True},
        )
        self.assertEqual(self.saved()["people"], [self.bo.pk])
        self.assertIs(self.saved()["ideas"], True)
        self.keep(people="everyone", past=True)
        by = {s["setting"]: s for s in self.tool(self.kit, "get_settings")["settings"]}
        self.assertEqual(by["timeline_people"]["value"], "everyone")
        self.assertIs(by["timeline_past"]["value"], True)
        with self.assertRaises(mcp.RpcError):
            self.tool(self.kit, "update_settings", settings={"timeline_people": [987654]})
        done = self.tool(
            self.kit, "update_settings", settings={"timeline_past": False}, dry_run=True
        )
        self.assertEqual(done["changed"]["timeline_past"], {"was": True, "now": False})
        self.assertIs(self.saved()["past"], True)

    def test_nobody_else_can_read_it_and_the_connector_still_tells_of_everything(self):
        follow(self.ana, self.kit, "full")
        self.keep(people=[self.bo.pk])
        self.client.force_login(self.ana)
        for url in PAGES:
            self.assertIsNone(self.saved(url), url)
        self.assertNotIn("plans_view", json.dumps(self.tool(self.ana, "list_people")))
        self.assertIsNone(plans_view.saved(self.ana))

"""Packing lists: made, filled, ticked and copied, and seen by their maker alone."""

import json

from django.test import TestCase, override_settings
from django.urls import reverse

from travel import account_data, assistant, mcp, packing, services, switches
from travel.models import Change, PackingItem, PackingList, Trip

from . import pages
from .factories import follow, make_contact, make_group_trip, make_stay, make_user


class Base(TestCase):
    def setUp(self):
        self.kit, self.robin = make_user("kit"), make_user("robin")
        switches.choose(self.kit, {"packing": True})
        self.client.force_login(self.kit)
        self.trip = Trip.objects.create(owner=self.kit, title="Made-up coast")
        self.stay = make_stay(self.kit.person)

    def make(self, user=None, **kw):
        user = user or self.kit
        made = packing.create(user, kw.pop("name", "Coast"), **kw)
        packing.add(
            user, made.code, [{"name": "Socks", "quantity": 3, "group": "clothes"}, {"name": "Map"}]
        )
        return made

    def rows(self, made, user=None):
        return packing.full(user or self.kit, made.code)["rows"]

    def post(self, made, **data):
        return self.client.post(reverse("travel:packing_list", args=[made.code]), data)

    def call(self, user, tool, /, **arguments):
        reply = mcp.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": tool, "arguments": arguments}},
            user, {"read", "write"}, "mcp:Claude",
        )  # fmt: skip
        return reply.get("error") or reply["result"]

    def ok(self, tool, **arguments):
        result = self.call(self.kit, tool, **arguments)
        self.assertFalse(result.get("isError"), result)
        return result["structuredContent"]


class SwitchTests(Base):
    def menu(self):
        nav = pages.page(self.client, reverse("travel:stay_list"))["shared"]["nav"]
        return [i["key"] for i in nav["items"]]

    def places(self):
        trip = pages.props(self.client, reverse("travel:trip_detail", args=[self.trip.code]))
        stay = pages.props(self.client, reverse("travel:stay_detail", args=[self.stay.code]))
        group = make_group_trip(self.kit)
        page = pages.props(self.client, reverse("travel:group_trip", args=[group.code]))
        return [trip.get("packing"), stay.get("packing"), page["packing"]]

    def test_off_until_someone_turns_it_on_and_off_deletes_nothing(self):
        self.assertFalse(switches.choices(self.robin)["packing"])
        made = self.make(trip=self.trip.pk)
        self.assertIn("packing", self.menu())
        self.assertNotIn(None, self.places())
        self.client.post(reverse("travel:menu_switch"), {"key": "packing", "on": ""})
        self.assertNotIn("packing", self.menu())
        self.assertEqual(self.places(), [None, None, None])
        self.assertEqual(len(self.rows(made)), 2)

    def test_the_connector_has_the_switch_and_says_when_it_is_off(self):
        self.ok("update_settings", settings={"menu_packing": False})
        self.assertIn("menu_packing", self.ok("save_packing_list", name="Bag")["note"])
        self.assertNotIn("packing", self.menu())  # a list alone doesn't turn it on
        self.ok("update_settings", settings={"menu_packing": True})
        self.assertNotIn("note", self.ok("save_packing_list", name="Bag 2"))


class PageTests(Base):
    def test_a_list_is_made_for_a_trip_and_named_after_it(self):
        self.client.post(
            reverse("travel:packing"), {"for": f"trip:{self.trip.pk}", "start": "basics"}
        )
        made = PackingList.objects.get()
        self.assertEqual(
            (made.name, made.trip, made.items.count()), ("Made-up coast", self.trip, 12)
        )
        found = pages.props(self.client, reverse("travel:trip_detail", args=[self.trip.code]))
        self.assertEqual([x["items"] for x in found["packing"]["lists"]], [12])
        # Nothing is added that wasn't chosen.
        self.client.post(reverse("travel:packing"), {"for": f"stay:{self.stay.pk}"})
        self.assertEqual(PackingList.objects.get(stay=self.stay).items.count(), 0)

    def test_add_tick_change_and_remove_in_place(self):
        made = packing.create(self.kit, "Coast")
        row = self.post(made, do="add", name="Shirts x4", group="clothes").json()["rows"][0]
        self.assertEqual((row["name"], row["quantity"], row["packed"]), ("Shirts", 4, False))
        row = self.post(made, do="tick", item=row["id"], packed="1").json()["rows"][0]
        self.assertTrue(row["packed"])
        self.assertEqual(packing.heads(self.kit)[0]["packed"], 1)
        edited = {"name": "Shirt", "quantity": "", "group": "other"}
        row = self.post(made, do="edit", item=row["id"], **edited).json()["rows"][0]
        self.assertEqual((row["name"], row["quantity"], row["group"], row["packed"]),
                         ("Shirt", None, "other", True))  # fmt: skip
        self.assertEqual(self.post(made, do="untick_all").json()["rows"][0]["packed"], False)
        self.assertEqual(self.post(made, do="remove", item=row["id"]).json()["rows"], [])
        gone = self.post(made, do="tick", item=row["id"], packed="1")
        self.assertEqual((gone.status_code, gone.json()["rows"]), (400, []))
        self.assertEqual(self.post(made, do="add", name="  ", group="other").status_code, 400)

    def test_how_many_is_read_from_one_line_only_when_it_is_plain(self):
        for typed, name, many in (
            ("Socks x3", "Socks", 3),
            ("Socks ×3", "Socks", 3),
            ("Socks x 3", "Socks", 3),
            ("2 in 1 shampoo", "2 in 1 shampoo", None),
            ("Spax4", "Spax4", None),
            ("Film x0", "Film x0", None),
        ):
            got = packing.in_one_line(typed)
            self.assertEqual((got["name"], got.get("quantity")), (name, many), typed)

    def test_a_copy_and_a_template_start_unticked(self):
        made = self.make(trip=self.trip.pk)
        packing.tick(self.kit, made.code, [r["id"] for r in self.rows(made)], True)
        self.client.post(
            reverse("travel:packing"), {"start": made.code, "for": f"stay:{self.stay.pk}"}
        )
        copy = PackingList.objects.get(stay=self.stay)
        self.assertEqual([(r["name"], r["quantity"], r["packed"]) for r in self.rows(copy)],
                         [("Socks", 3, False), ("Map", None, False)])  # fmt: skip
        self.post(made, do="template")
        template = PackingList.objects.get(template=True)
        self.assertIsNone(template.trip)
        self.assertEqual([r["packed"] for r in self.rows(template)], [False, False])
        self.assertEqual([r["packed"] for r in self.rows(made)], [True, True])
        item = self.rows(template)[0]["id"]
        self.assertEqual(self.post(template, do="tick", item=item, packed="1").status_code, 400)

    def test_a_list_outlives_its_trip_and_a_stay_brought_back_has_it_again(self):
        on_trip, on_stay = self.make(trip=self.trip.pk), self.make(stay=self.stay.pk)
        self.trip.delete()
        services.delete(self.kit, self.stay)
        self.assertEqual([h["for"] for h in packing.heads(self.kit)], [None, None])
        services.undo(self.kit, Change.objects.latest("pk"))
        on_stay.refresh_from_db()
        on_trip.refresh_from_db()
        self.assertTrue(on_stay.stay and on_trip.trip is None)

    def test_rename_delete_and_an_unknown_action(self):
        made = self.make()
        self.post(made, do="rename", name="Hills")
        self.assertEqual(packing.get(self.kit, made.code).name, "Hills")
        self.assertEqual(self.post(made, do="sing").status_code, 404)
        self.post(made, do="delete")
        self.assertFalse(PackingItem.objects.exists())


class PrivateTests(Base):
    def test_nobody_else_reads_or_changes_a_list(self):
        made, item = self.make(), PackingItem.objects.first()
        follow(self.robin, self.kit, "full")
        self.client.force_login(self.robin)
        here = reverse("travel:packing_list", args=[made.code])
        self.assertEqual(self.client.get(here).status_code, 404)
        for do in ("add", "tick", "edit", "remove", "untick_all", "rename", "template", "delete"):
            sent = {"do": do, "item": item.pk, "name": "X", "group": "other", "packed": "1"}
            self.assertEqual(self.client.post(here, sent).status_code, 404, do)
        copied = self.client.post(reverse("travel:packing"), {"start": made.code, "name": "Mine"})
        self.assertEqual(copied.status_code, 404)
        for tool, given in (
            ("list_packing_lists", {"list": made.code}),
            ("save_packing_list", {"list": made.code, "name": "X"}),
            ("save_packing_list", {"start_from": made.code}),
            ("change_packing_items", {"list": made.code, "tick": [item.pk]}),
            ("delete_packing_list", {"list": made.code}),
        ):
            self.assertTrue(self.call(self.robin, tool, **given)["isError"], tool)
        # An item of someone else's, named on a list of one's own.
        own = self.make(self.robin)
        for given in (
            {"tick": [item.pk]},
            {"remove": [item.pk]},
            {"update": [{"id": item.pk, "name": "X"}]},
        ):
            answer = self.call(self.robin, "change_packing_items", list=own.code, **given)
            self.assertTrue(answer["isError"], given)
        self.assertEqual(len(self.rows(made)), 2)
        self.assertFalse(PackingItem.objects.filter(packed=True).exists())

    def test_people_on_the_trip_and_full_followers_are_told_nothing(self):
        trip = make_group_trip(self.kit, members=[self.robin])
        self.make(name="Secret bag", trip=trip.pk)
        self.make(name="Secret bag", stay=self.stay.pk)
        self.stay.visibility = "friends"
        self.stay.save()
        follow(self.robin, self.kit, "full")
        switches.choose(self.robin, {"packing": True})
        self.client.force_login(self.robin)
        for name, code in (("group_trip", trip.code), ("stay_detail", self.stay.code)):
            page = self.client.get(reverse(f"travel:{name}", args=[code]))
            self.assertEqual(page.status_code, 200)
            self.assertNotContains(page, "Secret bag")
        # A member keeps a list of their own for the trip, and loses only the link by leaving.
        mine = self.make(self.robin, trip=trip.pk)
        self.assertEqual(packing.full(self.robin, mine.code)["for"]["label"], trip.title)
        trip.members.filter(user=self.robin).delete()
        self.assertIsNone(packing.full(self.robin, mine.code)["for"])

    def test_a_list_is_only_for_a_trip_or_stay_of_ones_own(self):
        theirs = Trip.objects.create(owner=self.robin, title="Theirs")
        pot = Trip.objects.create(owner=self.kit, title="Pot", shared=True, pot=True)
        for given in (
            {"trip": theirs.pk},
            {"trip": pot.pk},
            {"stay": make_stay(self.robin.person).pk},
        ):
            with self.assertRaises(services.NotFound):
                packing.create(self.kit, "X", **given)
        contact = make_stay(make_contact(self.kit))
        self.assertEqual(packing.create(self.kit, stay=contact.pk).stay, contact)
        page = self.client.post(reverse("travel:packing"), {"for": f"trip:{theirs.pk}"})
        self.assertEqual(page.status_code, 404)

    def test_the_privacy_page_names_them_in_every_language(self):
        for language, words in (
            ("en", "No other user sees them."),
            ("fr", "<strong>Listes de bagages</strong>"),
            ("es", "<strong>Listas de equipaje</strong>"),
            ("ar", "<strong>قوائم الأمتعة</strong>"),
        ):
            page = self.client.get(reverse("travel:privacy"), headers={"accept-language": language})
            self.assertContains(page, words)

    def test_in_the_download_and_gone_with_the_account(self):
        self.make(trip=self.trip.pk)
        self.make(self.robin, name="Theirs")
        [mine] = json.loads(json.dumps(account_data.export(self.kit), default=str))["packing_lists"]
        self.assertEqual((mine["name"], mine["for"]), ("Coast", "Made-up coast"))
        self.assertEqual(mine["items"][0],
                         dict(name="Socks", quantity=3, group="clothes", packed=False))  # fmt: skip
        account_data.delete_account(self.kit)
        self.assertEqual([x.name for x in PackingList.objects.all()], ["Theirs"])


class ConnectorTests(Base):
    def test_make_fill_tick_and_delete(self):
        dry = self.ok(
            "save_packing_list", trip_id=self.trip.pk, items=[{"name": "Hat"}], dry_run=True
        )
        self.assertEqual((dry["list"]["name"], PackingList.objects.count()), ("Made-up coast", 0))
        made = self.ok("save_packing_list", trip_id=self.trip.pk, start_from="basics",
                       items=[dict(name="Hat", group="clothes", quantity=2)])["list"]  # fmt: skip
        self.assertEqual(made["packed"], "0 of 13")
        hat = made["items"][-1]["id"]
        out = self.ok(
            "change_packing_items", list=made["id"], tick=[hat], remove=[made["items"][0]["id"]],
            add=[{"name": "Book"}], update=[{"id": hat, "name": "Sun hat"}],
        )["list"]  # fmt: skip
        self.assertEqual(out["packed"], "1 of 13")
        self.assertIn("Sun hat", [i["name"] for i in out["items"] if i["packed"]])
        [row] = self.ok("list_packing_lists", trip_id=self.trip.pk)["lists"]
        self.assertEqual((row["id"], row["packed"], row["items"]), (made["id"], 1, 13))
        self.assertEqual(self.ok("list_packing_lists", stay_id=self.stay.pk)["lists"], [])
        self.ok("change_packing_items", list=made["id"], untick_all=True)
        self.ok("delete_packing_list", list=made["id"], dry_run=True)
        self.assertEqual(packing.heads(self.kit)[0]["packed"], 0)
        self.assertEqual(self.ok("delete_packing_list", list=made["id"])["items_lost"], 13)

    def test_all_of_a_change_or_none_of_it(self):
        made = self.make()
        first = self.rows(made)[0]["id"]
        bad = self.call(self.kit, "change_packing_items", list=made.code, tick=[first],
                        add=[{"name": "Hat", "group": "hats"}])  # fmt: skip
        self.assertTrue(bad["isError"])
        self.assertFalse(self.rows(made)[0]["packed"])
        self.assertIn("code", self.call(self.kit, "change_packing_items", list=made.code))

    @override_settings(AGENT_ENABLED=True)
    def test_vee_has_them_only_when_switched_on_and_never_takes_anything_off(self):
        names = {t["name"]: t for t in assistant.tools(self.kit)}
        self.assertNotIn("list_packing_lists", {t["name"] for t in assistant.tools(self.robin)})
        self.assertIn("save_packing_list", names)
        self.assertNotIn("delete_packing_list", names)
        self.assertNotIn("remove", json.dumps(names["change_packing_items"]))
        made = self.make()
        ids = [r["id"] for r in self.rows(made)]
        given = {"list": made.code, "tick": ids[:1], "remove": ids}
        _text, failed = assistant._run_tool(self.kit, "change_packing_items", given, "assistant")
        self.assertFalse(failed)
        self.assertEqual([r["packed"] for r in self.rows(made)], [True, False])

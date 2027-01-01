"""Tags on adventures: what were groups are the tags, with the same names;
two ready-made ones for the size of it; picking several shows what carries
them all, on the list and on the map; renaming and deleting a tag across
every adventure; who sees them (only their owner); and tagging many in one
call through the connector. The adventures here are made up."""

from importlib import import_module
from urllib.parse import urlencode

from django.apps import apps
from django.test import TestCase
from django.urls import reverse

from travel import bucket, views_bucket
from travel.models_bucket import Adventure

from . import pages
from .factories import follow, make_place
from .test_bucket_ideas import Base as Connected


class Base(Connected):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.ana)

    def add(self, title, tags="", size="", user=None, **more):
        return Adventure.objects.create(
            owner=user or self.ana, title=title, tags=tags, size=size, **more
        )

    def page(self, name="bucket", **query):
        return pages.props(
            self.client, reverse(f"travel:{name}") + "?" + urlencode(query, doseq=True)
        )

    def titles(self, **query):
        return {c["title"] for c in self.page(**query)["mine"]}

    def post(self, name, data, *args):
        return self.client.post(reverse(f"travel:{name}", args=args), data)


class FromGroupsTests(TestCase):
    def test_the_move_keeps_every_group_as_a_tag_of_the_same_name(self):
        """Groups were stored in the column the tags are in: nothing is moved,
        and the migration only adds the size and gives the column more room."""
        migration = import_module("travel.migrations.0132_adventure_tags").Migration
        kinds = sorted((type(op).__name__, op.name) for op in migration.operations)
        self.assertEqual(
            kinds, [("AddField", "size"), ("AlterField", "purpose"), ("AlterField", "tags")]
        )
        self.assertFalse([op for op in migration.operations if "Run" in type(op).__name__])
        self.assertEqual(
            apps.get_model("travel", "Adventure")._meta.get_field("tags").max_length, 300
        )

    def test_an_old_group_reads_as_a_tag_and_an_old_link_still_filters(self):
        from .factories import make_user

        ana = make_user("ana")
        Adventure.objects.create(owner=ana, title="Hut to hut", tags="Hikes, Europe")
        Adventure.objects.create(owner=ana, title="Night train", tags="Europe")
        self.assertEqual(
            bucket.tag_counts(ana), [{"name": "Europe", "count": 2}, {"name": "Hikes", "count": 1}]
        )
        self.client.force_login(ana)
        old = pages.props(self.client, reverse("travel:bucket") + "?group=hikes")
        self.assertEqual([c["title"] for c in old["mine"]], ["Hut to hut"])
        self.assertEqual(old["mine"][0]["tags"], ["Hikes", "Europe"])


class FilterTests(Base):
    def setUp(self):
        super().setUp()
        self.add("Hut to hut", "Hikes, Europe", "grand")
        self.add("Night on the hill", "Hikes, Close to home", "micro")
        self.add("Night train", "Europe")
        self.add("Long walk", "hikes, europe", status="done")

    def test_several_tags_show_what_carries_them_all(self):
        self.assertEqual(len(self.titles()), 3)
        self.assertEqual(self.titles(tag="Hikes"), {"Hut to hut", "Night on the hill"})
        self.assertEqual(self.titles(tag=["hikes", "EUROPE"]), {"Hut to hut"})
        self.assertEqual(self.titles(size="micro"), {"Night on the hill"})
        self.assertEqual(self.titles(size="micro", tag="Europe"), set())
        self.assertEqual(self.titles(size="huge"), self.titles())  # not a size: ignored
        done = self.page(tag=["Hikes", "Europe"])["done"]
        self.assertEqual([c["title"] for c in done], ["Long walk"])

    def test_the_chips_count_and_carry_the_choice_in_their_address(self):
        chips = self.page(tag="Hikes")["filter"]["chips"]
        # The two ready-made ones first, then the owner's own, most used first.
        self.assertEqual(
            [(c["name"], c["count"], c["on"]) for c in chips],
            [
                ("Micro-adventure", 1, False),
                ("Grand adventure", 1, False),
                # What picking it as well would leave, not all that carry it.
                ("Europe", 2, False),
                ("Hikes", 3, True),
                ("Close to home", 1, False),
            ],
        )
        narrowed = self.page(tag="Close to home")["filter"]["chips"]
        self.assertEqual(
            [(c["name"], c["count"], c["empty"]) for c in narrowed],
            [
                ("Micro-adventure", 1, False),
                ("Grand adventure", 0, True),
                ("Europe", 0, True),
                ("Hikes", 1, False),
                ("Close to home", 1, False),
            ],
        )
        by = {c["name"]: c["url"] for c in chips}
        self.assertEqual(by["Hikes"], reverse("travel:bucket"))  # picked: tapping lets it go
        self.assertEqual(by["Europe"], reverse("travel:bucket") + "?tag=Hikes&tag=Europe")
        self.assertIn("size=micro", by["Micro-adventure"])
        both = pages.props(self.client, by["Europe"])
        self.assertEqual({c["title"] for c in both["mine"]}, {"Hut to hut"})
        self.assertTrue(both["filter"]["active"])
        self.assertEqual(both["filter"]["clear"], reverse("travel:bucket"))
        self.assertFalse(self.page()["filter"]["active"])

    def test_nothing_matching_is_said_and_can_be_cleared(self):
        page = self.page(tag=["Close to home", "Europe"])
        self.assertEqual((page["mine"], page["done"]), ([], []))
        self.assertTrue(page["filter"]["active"])
        # A tag nothing carries any more (an old link) can still be let go.
        gone = self.page(tag="Deserts")["filter"]["chips"][-1]
        self.assertEqual((gone["name"], gone["count"], gone["on"]), ("Deserts", 0, True))

    def test_a_ready_made_one_nobody_uses_is_not_offered(self):
        Adventure.objects.update(size="")
        self.assertEqual([c["name"] for c in self.page()["filter"]["chips"] if c["ready"]], [])

    def test_the_map_follows_the_same_choice(self):
        place = make_place("Chamonix", 45.92, 6.87, "FR")
        Adventure.objects.filter(title="Hut to hut").update(place=place)
        follow(self.ana, self.ben, level="location")
        self.add("Theirs", user=self.ben, openness="friends", place=place)
        everything = self.page("bucket_map")
        self.assertEqual({c["title"] for c in everything["placed"]}, {"Hut to hut", "Theirs"})
        self.assertEqual(len(everything["unplaced"]), 2)
        picked = self.page("bucket_map", tag="Hikes")
        # Friends' carry no tags of this person's, so they wait while one is picked.
        self.assertEqual([c["title"] for c in picked["placed"]], ["Hut to hut"])
        self.assertEqual([c["title"] for c in picked["unplaced"]], ["Night on the hill"])
        self.assertIn("tag=Hikes", picked["urls"]["list"])
        self.assertIn("tag=Hikes", self.page(tag="Hikes")["urls"]["map"])
        # The list does the same, and says so.
        self.assertEqual([c["title"] for c in self.page()["friends"]], ["Theirs"])
        listed = self.page(tag="Hikes")
        self.assertEqual((listed["friends"], listed["picking"]), ([], True))
        self.assertEqual(self.page(size="micro")["friends"], [])
        # The map's chips count what is still to do, as the map shows.
        by = {c["name"]: c["count"] for c in picked["filter"]["chips"]}
        self.assertEqual(by["Hikes"], 2)

    def test_a_long_list_with_many_tags_still_opens(self):
        for n in range(100):
            self.add(f"Idea {n}", f"Tag {n % 20}, Shared")
        page = self.page(tag=["Shared", "Tag 7"])
        self.assertEqual(len(page["mine"]), 5)
        self.assertEqual(len([c for c in page["filter"]["chips"] if not c["ready"]]), 24)


class EditingTests(Base):
    def test_tags_go_on_and_off_from_the_adventures_own_page(self):
        a = self.add("Night on the hill", "Hikes")
        self.add("Other", "Close to home")
        page = pages.props(self.client, reverse("travel:adventure_detail", args=[a.code]))
        self.assertEqual(page["my_tags"], ["Close to home", "Hikes"])
        self.assertEqual([s["key"] for s in page["sizes"]], ["micro", "grand"])
        self.post("adventure_detail", {"do": "tag", "tag": "  close TO home "}, a.code)
        self.post("adventure_detail", {"do": "tag", "tag": "hikes"}, a.code)  # there already
        a.refresh_from_db()
        # A tag the owner has already is written the way they have it.
        self.assertEqual(a.tag_list, ["Hikes", "Close to home"])
        self.post("adventure_detail", {"do": "untag", "tag": "HIKES"}, a.code)
        a.refresh_from_db()
        self.assertEqual(a.tag_list, ["Close to home"])

    def test_one_tag_is_written_one_way_everywhere(self):
        # Older adventures may carry one tag in two spellings: nothing stored
        # is changed, and it reads the same on the filter and on every card.
        self.add("One", "Hiking")
        self.add("Two", "hiking, Coast")
        self.add("Three", "Hiking")
        page = self.page()
        self.assertEqual({t for c in page["mine"] for t in c["tags"]}, {"Hiking", "Coast"})
        self.assertEqual([c["name"] for c in page["filter"]["chips"]], ["Hiking", "Coast"])
        listed = self.call("list_bucket_list")
        self.assertEqual({t for row in listed["yours"] for t in row["tags"]}, {"Hiking", "Coast"})
        self.assertEqual(Adventure.objects.get(title="Two").tags, "hiking, Coast")
        # A new one typed another way takes the spelling there is, by form,
        # by button and by connector.
        made = self.call("save_adventure", title="Four", tags=["HIKING", "coast"])
        self.assertEqual(Adventure.objects.get(title="Four").tag_list, ["Hiking", "Coast"], made)
        # A rename that joins another tag keeps that tag's spelling.
        bucket.rename_tag(self.ana, "coast", "hiking")
        self.assertEqual(Adventure.objects.get(title="Four").tag_list, ["Hiking"])
        # Renaming a tag to another spelling of itself is still a rename.
        bucket.rename_tag(self.ana, "hiking", "Hikes")
        self.assertEqual({a.tags for a in Adventure.objects.all()}, {"Hikes"})

    def test_picking_one_of_the_two_takes_the_other_off(self):
        a = self.add("Night on the hill")
        self.post("adventure_detail", {"do": "size", "size": "micro"}, a.code)
        a.refresh_from_db()
        self.assertEqual(a.size, "micro")
        self.post("adventure_detail", {"do": "size", "size": "grand"}, a.code)
        a.refresh_from_db()
        self.assertEqual(a.size, "grand")
        self.post("adventure_detail", {"do": "size", "size": ""}, a.code)
        a.refresh_from_db()
        self.assertEqual(a.size, "")
        self.post("adventure_detail", {"do": "size", "size": "huge"}, a.code)
        a.refresh_from_db()
        self.assertEqual(a.size, "")

    def test_the_form_takes_both_and_offers_the_tags_used_before(self):
        self.add("Other", "Close to home")
        form = pages.props(self.client, reverse("travel:adventure_create"))
        self.assertEqual(form["my_tags"], ["Close to home"])
        self.assertEqual(form["form"]["fields"]["tags"]["label"], "Tags")
        sent = {"title": "Night on the hill", "tags": "Hikes,  hikes , Wild", "size": "micro"}
        self.post("adventure_create", {**sent, "openness": "private"})
        a = Adventure.objects.get(title="Night on the hill")
        self.assertEqual((a.tag_list, a.size), (["Hikes", "Wild"], "micro"))
        many = ", ".join(f"t{n}" for n in range(9))
        refused = self.post("adventure_edit", {**sent, "tags": many, "openness": "private"}, a.code)
        self.assertEqual(refused.status_code, 422)

    def test_renaming_and_deleting_a_tag_touch_every_adventure_and_delete_none(self):
        self.add("Hut to hut", "Hikes, Europe")
        self.add("Night on the hill", "hikes, Walks")
        self.add("Night train", "Europe")
        self.add("Bens", "Hikes", user=self.ben)
        listed = pages.props(self.client, reverse("travel:bucket_tags"))["tags"]
        self.assertEqual(
            [(t["name"], t["count"]) for t in listed], [("Europe", 2), ("Hikes", 2), ("Walks", 1)]
        )
        # Into a name that is there already: the two become one.
        self.post("bucket_tags", {"do": "rename", "tag": "Hikes", "name": "Walks"})
        self.assertEqual(Adventure.objects.get(title="Hut to hut").tag_list, ["Walks", "Europe"])
        self.assertEqual(Adventure.objects.get(title="Night on the hill").tag_list, ["Walks"])
        self.post("bucket_tags", {"do": "rename", "tag": "Walks", "name": "  "})  # no name: nothing
        self.assertEqual(Adventure.objects.get(title="Night on the hill").tag_list, ["Walks"])
        self.post("bucket_tags", {"do": "delete", "tag": "europe"})
        self.assertEqual(Adventure.objects.get(title="Hut to hut").tag_list, ["Walks"])
        self.assertEqual(Adventure.objects.get(title="Night train").tag_list, [])
        self.assertEqual(Adventure.objects.filter(owner=self.ana).count(), 3)
        self.assertEqual(Adventure.objects.get(title="Bens").tag_list, ["Hikes"])  # not theirs


class OnlyTheOwnerTests(Base):
    def setUp(self):
        super().setUp()
        follow(self.ben, self.ana, level="full")
        self.open = self.add("Hut to hut", "Hikes, Secret-plan", "micro", openness="friends")

    def test_a_friend_sees_the_adventure_and_none_of_its_tags(self):
        card = views_bucket.card(self.open, self.ben, with_fits=False)
        self.assertEqual((card["tags"], card["size"]), ([], ""))
        self.client.force_login(self.ben)
        for address in (
            reverse("travel:bucket"),
            reverse("travel:bucket_map"),
            reverse("travel:adventure_detail", args=[self.open.code]),
            reverse("travel:bucket_tags"),
        ):
            page = self.client.get(address, headers={"X-Page": "1"}).content.decode()
            self.assertNotIn("Secret-plan", page.replace("tag=Secret-plan", ""), address)
            self.assertNotIn("Micro-adventure", page, address)
        # Guessing a tag's name in the address finds nothing of anyone else's.
        guess = pages.props(self.client, reverse("travel:bucket") + "?tag=Secret-plan")
        self.assertEqual(guess["mine"], [])
        self.assertEqual([c["count"] for c in guess["filter"]["chips"]], [0])
        row = next(a for a in self.call("list_bucket_list", user=self.ben)["from_friends"])
        self.assertEqual((row["tags"], row["kind"], row["groups"]), ([], "", []))
        self.assertEqual(self.call("list_bucket_list", user=self.ben)["tags"], [])

    def test_nobody_else_changes_them(self):
        self.client.force_login(self.ben)
        code = self.open.code
        self.assertEqual(
            self.post("adventure_detail", {"do": "tag", "tag": "x"}, code).status_code, 404
        )
        self.assertEqual(
            self.post("adventure_detail", {"do": "size", "size": ""}, code).status_code, 404
        )
        self.post("bucket_tags", {"do": "delete", "tag": "Hikes"})
        refused = self.call("tag_adventures", user=self.ben, ids=[code], add=["x"])
        self.assertEqual(refused["counts"], {"changed": 0, "already_so": 0, "failed": 1})
        self.open.refresh_from_db()
        self.assertEqual((self.open.tag_list, self.open.size), (["Hikes", "Secret-plan"], "micro"))

    def test_the_invite_link_and_the_download_keep_to_their_owner(self):
        bucket.share_link(self.ana, self.open)
        self.open.refresh_from_db()
        self.client.logout()
        join = self.client.get(reverse("travel:adventure_join", args=[self.open.share_token]))
        self.assertNotIn("Secret-plan", join.content.decode())
        from travel import account_data

        mine = account_data.export(self.ana)["bucket_list"]["adventures"][0]
        self.assertEqual((mine["tags"], mine["size"]), (["Hikes", "Secret-plan"], "micro"))


class ConnectorTests(Base):
    def test_saving_takes_tags_and_kind_and_still_takes_groups(self):
        new = self.call(
            "save_adventure", title="Night on the hill", tags=["Hikes", "Wild"], kind="micro"
        )
        row = new["adventure"]
        self.assertEqual(
            (row["tags"], row["kind"], row["groups"]),
            (["Hikes", "Wild"], "micro", ["Hikes", "Wild"]),
        )
        old = self.call("save_adventure", title="Hut to hut", groups=["Hikes"])["adventure"]
        self.assertEqual(old["tags"], ["Hikes"])
        both = self.call("save_adventure", title="x", tags=["a"], groups=["b"])
        self.assertIn("message", both)
        self.assertIn("message", self.call("save_adventure", id=row["id"], kind="huge"))
        cleared = self.call("save_adventure", id=row["id"], kind="")["adventure"]
        self.assertEqual((cleared["kind"], cleared["tags"]), ("", ["Hikes", "Wild"]))
        many = self.call(
            "save_adventures",
            adventures=[{"title": "Sail far", "tags": ["Sea"], "kind": "grand"}],
        )
        self.assertEqual((many["added"][0]["tags"], many["added"][0]["kind"]), (["Sea"], "grand"))

    def test_the_list_gives_tags_with_counts_and_filters_by_several(self):
        self.add("Hut to hut", "Hikes, Europe", "grand")
        self.add("Night on the hill", "Hikes", "micro")
        self.add("Night train", "Europe")
        listed = self.call("list_bucket_list")
        self.assertEqual(
            listed["tags"], [{"name": "Europe", "count": 2}, {"name": "Hikes", "count": 2}]
        )
        self.assertEqual(listed["kinds"], {"micro": 1, "grand": 1})
        titles = lambda **q: {a["title"] for a in self.call("list_bucket_list", **q)["yours"]}  # noqa: E731
        self.assertEqual(titles(tags=["hikes", "Europe"]), {"Hut to hut"})
        self.assertEqual(titles(kind="micro"), {"Night on the hill"})
        self.assertEqual(titles(group="Europe"), {"Hut to hut", "Night train"})
        self.assertEqual(titles(tags=["Hikes"], kind="grand"), {"Hut to hut"})

    def test_tagging_many_at_once_with_a_preview_first(self):
        rows = [self.add(f"Idea {n}", "Old" if n % 2 else "") for n in range(100)]
        full = self.add("Full", ", ".join(f"t{n}" for n in range(8)))
        ids = [a.code for a in rows]
        preview = self.call("tag_adventures", ids=ids, add=["Close to home"], dry_run=True)
        self.assertTrue(preview["dry_run"])
        self.assertEqual(preview["counts"]["changed"], 100)
        self.assertFalse(Adventure.objects.filter(tags__contains="Close to home").exists())
        done = self.call(
            "tag_adventures", ids=ids, add=["Close to home"], remove=["old"], kind="micro"
        )
        self.assertEqual(done["counts"], {"changed": 100, "already_so": 0, "failed": 0})
        self.assertEqual(done["changed"][1]["was"], {"tags": ["Old"], "kind": ""})
        self.assertEqual(done["changed"][1]["tags"], ["Close to home"])
        self.assertEqual(Adventure.objects.filter(tags="Close to home", size="micro").count(), 100)
        again = self.call("tag_adventures", ids=ids[:3], add=["close to home"])
        self.assertEqual(again["counts"], {"changed": 0, "already_so": 3, "failed": 0})
        # One that can't take it is said; the rest go on. One not the user's is not found.
        mixed = self.call("tag_adventures", ids=[full.code, ids[0], "nosuch"], add=["Ninth"])
        self.assertEqual(mixed["counts"], {"changed": 1, "already_so": 0, "failed": 2})
        self.assertEqual(len(full.tag_list), 8)
        self.assertIn("message", self.call("tag_adventures", ids=[*ids, full.code], add=["x"]))
        self.assertIn("message", self.call("tag_adventures", ids=ids[:2]))
        none = self.call("tag_adventures", ids=ids[:2], kind="none")
        self.assertEqual({a["kind"] for a in none["changed"]}, {""})

    def test_renaming_and_deleting_a_tag_everywhere(self):
        self.add("Hut to hut", "Hikes, Europe")
        self.add("Night on the hill", "Hikes")
        preview = self.call("rename_adventure_tag", tag="hikes", new_name="Walks", dry_run=True)
        self.assertEqual((preview["dry_run"], preview["adventures_changed"]), (True, 2))
        self.assertEqual(bucket.tags_of(self.ana), ["Hikes", "Europe"])
        self.call("rename_adventure_tag", tag="hikes", new_name="Walks")
        self.assertEqual(bucket.tags_of(self.ana), ["Walks", "Europe"])
        self.assertIn("message", self.call("rename_adventure_tag", tag="Walks"))
        gone = self.call("rename_adventure_tag", tag="Walks", delete=True)
        self.assertEqual(gone["adventures_changed"], 2)
        self.assertEqual(bucket.tags_of(self.ana), ["Europe"])
        self.assertEqual(Adventure.objects.filter(owner=self.ana).count(), 2)


class NamedAdventuresTests(Base):
    def test_the_pages_and_the_menu_say_adventures(self):
        self.add("Night on the hill")
        page = pages.page(self.client, reverse("travel:bucket"))
        item = next(i for i in page["shared"]["nav"]["items"] if i["key"] == "ideas")
        # Adventures alone in use: the entry keeps that name.
        self.assertEqual(item["label"], "Adventures")
        said = self.client.get(reverse("travel:bucket")).content.decode()
        self.assertIn("<title>Adventures", said)
        self.assertNotIn("Bucket list", said)
        self.assertEqual(reverse("travel:bucket"), "/someday/")  # old links keep working

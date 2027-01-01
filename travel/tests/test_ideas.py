"""Adventures and starred places under one menu entry, and an adventure's own
starred places: a link that moves nothing and that only its owner sees. The
people, adventures and places here are made up."""

import json

from django.test import TestCase
from django.urls import reverse

from travel import bucket, lists, nav, starred
from travel.models_bucket import Adventure
from travel.models_social import Tip

from . import pages
from .factories import follow, full_menu, make_user
from .test_adventure_tags import Base


class MenuTests(TestCase):
    def test_one_entry_with_a_tab_for_each(self):
        built = nav.build("bucket_map", True, {})
        self.assertIn("ideas", built["by_key"])
        self.assertNotIn("bucket", built["by_key"])
        self.assertNotIn("starred", built["by_key"])
        item = built["by_key"]["ideas"]
        self.assertEqual((str(item["label"]), item["active"]), ("Ideas", True))
        self.assertEqual(
            [(str(t["label"]), t["current"]) for t in built["tabs"]],
            [("Adventures", True), ("Starred places", False)],
        )
        # Adventures keeps its own views, a row under the tabs.
        self.assertEqual(
            [(str(v["label"]), v["current"]) for v in built["views"]],
            [
                ("List", False),
                ("Map", True),
                ("Ask for ideas", False),
                ("Shared lists", False),
                ("Tags", False),
            ],
        )
        places = nav.build("starred", True, {})
        self.assertEqual(
            [str(t["label"]) for t in places["tabs"] if t["current"]], ["Starred places"]
        )
        self.assertEqual(places["views"], [])
        self.assertTrue(places["by_key"]["ideas"]["active"])
        # An adventure's own page is under the entry, with no tabs of its own.
        one = nav.build("adventure_detail", True, {})
        self.assertTrue(one["by_key"]["ideas"]["active"])
        self.assertEqual(one["tabs"], [])

    def test_one_switched_off_leaves_the_other_under_its_own_name(self):
        only = nav.build("dashboard", True, {}, shown={"starred"})
        item = only["by_key"]["ideas"]
        self.assertEqual((str(item["label"]), item["url"]), ("Starred places", "/starred/"))
        self.assertNotIn("ideas", nav.build("dashboard", True, {}, shown=set())["by_key"])
        # On a page of the one that is off both tabs show, so the entry is "Ideas".
        there = nav.build("bucket_map", True, {}, shown={"starred"})
        self.assertEqual(str(there["by_key"]["ideas"]["label"]), "Ideas")
        self.assertEqual(
            [(str(t["label"]), t["current"]) for t in there["tabs"]],
            [("Adventures", True), ("Starred places", False)],
        )
        # A count of invitations to adventures shows on the entry.
        asked = nav.build("dashboard", True, {"bucket": (2, "Asked along")})
        self.assertEqual(asked["by_key"]["ideas"]["count"], 2)

    def test_the_old_addresses_still_open(self):
        jody = make_user("jody")
        full_menu(jody)
        self.client.force_login(jody)
        for name in ("bucket", "bucket_map", "adventure_lists", "bucket_tags", "starred"):
            page = pages.page(self.client, reverse(f"travel:{name}"))
            self.assertEqual(
                [t["label"] for t in page["shared"]["nav"]["tabs"]],
                ["Adventures", "Starred places"],
                name,
            )
        self.assertTrue(pages.props(self.client, reverse("travel:bucket"))["urls"]["starred"])
        self.assertTrue(pages.props(self.client, reverse("travel:starred"))["urls"]["adventures"])


class LinkTests(Base):
    def setUp(self):
        super().setUp()
        self.ride = self.add("Ride the made-up pass", openness="friends")
        self.hut = Tip.objects.create(
            author=self.ana,
            country="CH",
            city="Eichberg",
            title="Hut under the pass",
            recommended_by="Someone made up",
            private_note="Ask for the back room",
        )
        self.cafe = Tip.objects.create(author=self.ana, country="CH", title="Cafe by the lake")
        self.theirs = Tip.objects.create(author=self.ben, country="CH", title="Ben's own spot")
        self.detail = reverse("travel:adventure_detail", args=[self.ride.code])

    def page(self):
        return pages.props(self.client, self.detail)["starred"]

    def test_linking_and_unlinking_on_the_adventures_page(self):
        start = self.page()
        self.assertEqual(start["linked"], [])
        self.assertEqual({c["title"] for c in start["choices"]}, {self.hut.title, self.cafe.title})
        self.client.post(self.detail, {"do": "star", "place": self.hut.pk})
        now = self.page()
        self.assertEqual([p["title"] for p in now["linked"]], [self.hut.title])
        self.assertEqual([c["title"] for c in now["choices"]], [self.cafe.title])
        # Nothing is moved or copied: both are as they were, and each shows the other.
        self.assertEqual(Tip.objects.filter(author=self.ana).count(), 2)
        self.assertEqual(Adventure.objects.filter(owner=self.ana).count(), 1)
        place = next(
            p
            for p in pages.props(self.client, reverse("travel:starred"))["places"]
            if p["id"] == self.hut.pk
        )
        self.assertEqual(
            place["adventures"],
            [{"id": self.ride.code, "title": self.ride.title, "url": self.detail}],
        )
        self.client.post(self.detail, {"do": "unstar", "place": self.hut.pk})
        self.assertEqual(self.page()["linked"], [])
        self.assertTrue(Tip.objects.filter(pk=self.hut.pk).exists())

    def test_only_ones_own_places_on_ones_own_adventure(self):
        with self.assertRaises(bucket.BucketError):
            bucket.link_starred(self.ana, self.ride, add=[self.theirs.pk])
        with self.assertRaises(bucket.BucketError):
            bucket.link_starred(self.ana, self.ride, add=["nonsense"])
        self.assertEqual(self.ride.starred_places.count(), 0)
        follow(self.ben, self.ana, level="location")
        self.client.force_login(self.ben)
        self.client.post(self.detail, {"do": "star", "place": self.theirs.pk})
        self.assertEqual(self.ride.starred_places.count(), 0)

    def test_deleting_one_side_only_takes_the_link_away(self):
        bucket.link_starred(self.ana, self.ride, add=[self.hut.pk, self.cafe.pk])
        self.hut.delete()
        self.ride.refresh_from_db()
        self.assertEqual(
            [t.title for t in bucket.starred_of(self.ana, self.ride)], [self.cafe.title]
        )
        self.ride.delete()
        self.assertTrue(Tip.objects.filter(pk=self.cafe.pk).exists())

    def test_nobody_else_sees_the_links(self):
        bucket.link_starred(self.ana, self.ride, add=[self.hut.pk])
        private = (self.hut.title, "Someone made up", "back room")
        # A friend who may see the open adventure.
        follow(self.ben, self.ana, level="location")
        self.assertEqual(bucket.starred_of(self.ben, self.ride), [])
        self.client.force_login(self.ben)
        for address in (self.detail, reverse("travel:bucket"), reverse("travel:bucket_map")):
            page = pages.page(self.client, address)
            for word in private:
                self.assertNotIn(word, json.dumps(page["props"]), address)
        self.assertIsNone(pages.props(self.client, self.detail)["starred"])
        row = self.call("list_bucket_list", user=self.ben)["from_friends"][0]
        self.assertEqual(row["starred_places"], [])
        # On a shared list of adventures, the idea is a copy without them.
        shared = lists.create(self.ana, "Weekends")
        lists.invite(self.ana, shared, self.ben)
        lists.answer(self.ben, shared.pk, True)
        lists.add_adventure(self.ana, shared, self.ride)
        on_list = pages.props(self.client, reverse("travel:adventure_list", args=[shared.code]))
        listed = self.call("get_adventure_list", user=self.ben, list=shared.code)
        for word in private:
            self.assertNotIn(word, json.dumps(on_list))
            self.assertNotIn(word, json.dumps(listed))
        # On a shared list of places, the place says nothing of the adventure.
        places = starred.save_list(self.ana, name="Around the pass")
        starred.change_places(self.ana, places.pk, add=[self.hut.pk])
        token = starred.share(self.ana, places.pk).token
        public = starred.public(token)
        self.assertNotIn(self.ride.title, json.dumps(public))
        self.assertNotIn("adventures", public["places"][0])
        self.client.logout()
        said = self.client.get(reverse("travel:starred_shared", args=[token])).content.decode()
        self.assertIn(self.hut.title, said)
        self.assertNotIn(self.ride.title, said)
        self.assertNotIn("back room", said)

    def test_the_connector_links_and_reads_them(self):
        preview = self.call(
            "link_adventure_places", id=self.ride.code, add=[self.hut.pk], dry_run=True
        )
        self.assertTrue(preview["dry_run"])
        self.assertEqual(self.ride.starred_places.count(), 0)
        done = self.call(
            "link_adventure_places", id=self.ride.code, add=[self.hut.pk, self.cafe.pk]
        )
        self.assertEqual({p["title"] for p in done["linked"]}, {self.hut.title, self.cafe.title})
        row = next(a for a in self.call("list_bucket_list")["yours"] if a["id"] == self.ride.code)
        self.assertEqual(
            {p["place_id"] for p in row["starred_places"]}, {self.hut.pk, self.cafe.pk}
        )
        place = next(
            p for p in self.call("list_starred_places")["places"] if p["place_id"] == self.hut.pk
        )
        self.assertEqual(place["adventures"], [{"id": self.ride.code, "title": self.ride.title}])
        off = self.call("link_adventure_places", id=self.ride.code, remove=[self.cafe.pk])
        self.assertEqual([p["title"] for p in off["unlinked"]], [self.cafe.title])
        # Not someone else's place, and not on someone else's adventure.
        own = self.call("link_adventure_places", id=self.ride.code, add=[self.theirs.pk])
        other = self.call(
            "link_adventure_places", user=self.ben, id=self.ride.code, add=[self.theirs.pk]
        )
        self.assertNotIn("linked", own)
        self.assertNotIn("linked", other)
        self.assertEqual(self.ride.starred_places.count(), 1)
        self.assertEqual(
            bucket.export_for(self.ana)["adventures"][0]["starred_places"], [self.hut.title]
        )

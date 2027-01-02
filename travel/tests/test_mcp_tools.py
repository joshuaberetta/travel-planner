"""The read-only connector tools (C3), called the way /mcp calls them."""

import json
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from travel import mcp, overlaps, services
from travel.models import KnownPerson, KnownPlace, Visibility

from .factories import invite_to, make_contact, make_place, make_stay, make_user, share

F = Visibility.FRIENDS


class ToolTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        d = self.today + timedelta(days=10)
        self.window = {"start": d.isoformat(), "end": (d + timedelta(days=6)).isoformat()}
        self.jody = make_user("jody")
        invite_to(self.jody, "boards")
        self.eve, self.bob, self.carol = make_user("eve"), make_user("bob"), make_user("carol")
        self.lisbon = make_place("Lisbon", 38.72, -9.14, "PT")
        self.cascais = make_place("Cascais", 38.70, -9.42, "PT")  # ~25 km
        self.porto = make_place("Leiria", 39.74, -8.81, "PT")  # ~120 km
        self.trip = make_stay(
            self.jody.person,
            self.lisbon,
            start=d,
            end=d + timedelta(days=5),
            title="Web Summit",
            notes="hotel code 1234",
        )
        self.eve_stay = make_stay(
            self.eve.person,
            self.cascais,
            start=d,
            end=d + 2 * timedelta(days=2),
            title="Surf camp",
            visibility=F,
        )
        self.bob_stay = make_stay(
            self.bob.person,
            self.porto,
            start=d,
            end=d + timedelta(days=3),
            title="Wedding",
            visibility=F,
        )
        make_stay(self.carol.person, self.lisbon, start=d, end=d + timedelta(days=3), visibility=F)
        share(self.eve, self.jody, "location")
        share(self.bob, self.jody, "details")
        share(self.carol, self.jody, "busy")

    def call(self, name, scopes=("read",), **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            self.jody,
            set(scopes),
        )
        if "error" in reply:
            return reply["error"]
        return reply["result"]

    def data(self, name, **arguments):
        result = self.call(name, **arguments)
        self.assertNotIn("code", result, result)
        self.assertFalse(result.get("isError"), result)
        return result["structuredContent"]

    def test_listed_tools(self):
        reply = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, self.jody, {"read"})
        names = [t["name"] for t in reply["result"]["tools"]]
        self.assertEqual(
            names,
            [
                "get_overview",
                "search",
                "get_item",
                "where_is",
                "who_is_near",
                "list_overlaps",
                "who_do_i_know",
                "list_changes",
                "list_drafts",
                "list_trips",
                "get_trip",
                "get_place_guide",
                "list_todo",
                "place_brief",
                "list_people",
                "get_my_details",
                "check_plan",
                "list_follows",
                "list_decisions",
                "get_decision",
                "get_shared_decision",
                "list_group_trips",
                "get_group_trip",
                "list_partners",
                "get_travel_history",
                "compare_travel_history",
                "get_settings",
                "suggest_places",
                "get_season_notes",
                "get_travelled_together",
                "get_tips",
                "friends_now",
                "get_travel_notes",
                "list_starred_places",
                "list_packing_lists",
                "list_stay_limits",
                "who_is_along",
                "list_bucket_list",
                "list_adventure_lists",
                "get_adventure_list",
                "list_boards",
                "get_board",
                "list_open_threads",
                "whats_on",
            ],
        )
        for tool in reply["result"]["tools"]:
            # list_todo works the list out afresh and stores it.
            reads = tool["name"] != "list_todo"
            self.assertEqual(tool["annotations"]["readOnlyHint"], reads, tool["name"])
        none = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, self.jody, set())
        self.assertEqual(none["result"]["tools"], [])
        self.assertEqual(self.call("search", scopes=(), query="x")["code"], -32602)

    def test_search_respects_levels(self):
        found = self.data("search", query="surf")["results"]
        self.assertEqual(found, [])  # Eve's title is hidden at Location level
        found = self.data("search", query="cascais")["results"]
        self.assertEqual(
            [(r["person"]["name"], r["title"]) for r in found], [("eve", "Cascais, PT")]
        )
        found = self.data("search", query="wedding")["results"]
        self.assertEqual(found[0]["person"]["name"], "bob")
        self.assertEqual(len(self.data("search", query="hotel code")["results"]), 1)  # own notes
        self.assertEqual(self.call("search", query=" ")["code"], -32602)

    def test_get_item(self):
        mine = self.data("get_item", id=self.trip.pk)
        self.assertEqual(mine["notes"], "hotel code 1234")
        self.assertEqual(mine["level"], "owner")
        bob = self.data("get_item", kind="stay", id=self.bob_stay.pk)
        self.assertEqual((bob["title"], bob["companions"]), ("Wedding", []))
        self.assertNotIn("notes", bob)
        eve = self.data("get_item", id=self.eve_stay.pk)
        self.assertEqual(eve["title"], "Cascais, PT")
        self.assertNotIn("companions", eve)
        self.assertNotIn("Surf", json.dumps(eve))
        hidden = make_stay(self.eve.person, self.porto, title="Private")
        self.assertEqual(self.call("get_item", id=hidden.pk)["code"], -32602)
        self.assertEqual(self.call("get_item", kind="flight", id=1)["code"], -32602)

    def test_where_is(self):
        on = self.window["start"]
        bob = self.data("where_is", person="bob", date=on)
        self.assertEqual([s["title"] for s in bob["stays"]], ["Wedding"])
        carol = self.data("where_is", person="carol", date=on)
        self.assertEqual(carol["stays"][0]["title"], "Away")
        self.assertIsNone(carol["stays"][0]["place"])
        self.assertFalse(self.data("where_is", person="nobody")["found"])
        make_contact(self.jody, "Bobby")
        both = self.data("where_is", person="bob", date=on)
        self.assertTrue(both["ambiguous"])
        by_id = self.data("where_is", person_id=self.bob.person.pk, date=on)
        self.assertTrue(by_id["found"])
        # Strangers can't be looked up by id.
        stranger = make_user("mallory")
        self.assertFalse(self.data("where_is", person_id=stranger.person.pk)["found"])

    def test_who_is_near_a_stay(self):
        near = self.data("who_is_near", stay_id=self.trip.pk)
        self.assertEqual(near["radius_km"], 50)
        people = [(p["person"]["name"], p["distance_km"]) for p in near["people"]]
        # Eve shares location only: distance rounded to 10 km. Carol (busy) never shows.
        self.assertEqual(people, [("eve", 20)])
        wide = self.data("who_is_near", stay_id=self.trip.pk, radius_km=400)
        self.assertEqual(
            [(p["person"]["name"], p["distance_km"]) for p in wide["people"]],
            [("eve", 20), ("bob", 117)],
        )
        self.assertEqual(
            self.call("who_is_near", stay_id=self.trip.pk, radius_km=0)["code"], -32602
        )
        self.assertEqual(self.call("who_is_near")["code"], -32602)

    def test_who_is_near_a_place_name(self):
        near = self.data("who_is_near", place="Leiria", radius_km=10, **self.window)
        self.assertEqual([p["person"]["name"] for p in near["people"]], ["bob"])
        self.assertEqual(near["near"], "Leiria, PT")

    def test_unknown_place_is_a_tool_error(self):
        # Not saved locally, and the test geocoder is unreachable.
        result = self.call("who_is_near", place="Atlantis")
        self.assertTrue(result["isError"])
        self.assertIn("Atlantis", result["content"][0]["text"])

    def test_list_overlaps(self):
        rows = self.data("list_overlaps")["overlaps"]
        kinds = sorted((r["person"]["name"], r["kind"]) for r in rows)
        self.assertEqual(kinds, [("bob", "nearby"), ("eve", "overlap")])
        [eve] = [r for r in rows if r["person"]["name"] == "eve"]
        self.assertEqual(eve["theirs"]["title"], "Cascais, PT")
        self.assertEqual(eve["mine"]["title"], "Web Summit")
        self.assertEqual(eve["distance_km"], 20)
        self.assertTrue(eve["new"])
        self.assertNotIn("Surf", json.dumps(rows))

    def test_overlap_flag_is_the_same_everywhere(self):
        overlaps.sync(self.jody)
        self.assertTrue(self.data("get_item", id=self.trip.pk)["overlap"])
        self.assertTrue(self.data("get_item", id=self.eve_stay.pk)["overlap"])
        [found] = self.data("search", query="Web Summit")["results"]
        self.assertTrue(found["overlap"])
        near = self.data("who_is_near", place="Leiria", radius_km=10, **self.window)
        # Someone only nearby (up to 150 km off) is listed, not flagged as here.
        self.assertFalse(near["people"][0]["overlap"])
        there = services.where_is(self.jody, self.eve.person, self.eve_stay.start_date)
        self.assertTrue(there.stays[0]["overlap"])
        for row in self.data("list_overlaps")["overlaps"]:
            flagged = row["kind"] != "nearby"
            self.assertEqual(row["theirs"]["overlap"], flagged)
            self.assertTrue(row["mine"]["overlap"])

    def test_overlap_flag_leaves_out_trips_together(self):
        self.bob_stay.delete()
        self.trip.companions.add(self.eve.person)
        overlaps.sync(self.jody)
        self.assertFalse(self.data("get_item", id=self.trip.pk)["overlap"])

    def test_overlap_flag_follows_a_contacts_stay(self):
        self.eve_stay.delete()
        self.bob_stay.delete()
        ann = make_contact(self.jody, "Ann")
        with self.captureOnCommitCallbacks(execute=True):
            stay = make_stay(ann, self.lisbon, start=self.trip.start_date, end=self.trip.end_date)
        self.assertTrue(self.data("get_item", id=self.trip.pk)["overlap"])
        self.assertTrue(self.data("get_item", id=stay.pk)["overlap"])
        with self.captureOnCommitCallbacks(execute=True):
            stay.delete()
        self.assertFalse(self.data("get_item", id=self.trip.pk)["overlap"])

    def test_who_do_i_know(self):
        wanjiru = KnownPerson.objects.create(
            owner=self.jody,
            person=make_contact(self.jody, "Wanjiru"),
            how_known="MSc",
            tags="a, b",
        )
        KnownPlace.objects.create(known=wanjiru, place=self.cascais, note="summers")
        rui = KnownPerson.objects.create(owner=self.jody, person=make_contact(self.jody, "Rui"))
        KnownPlace.objects.create(known=rui, place=self.porto, scope="country")
        # Someone else's list never shows.
        other = KnownPerson.objects.create(owner=self.eve, person=make_contact(self.eve, "Zed"))
        KnownPlace.objects.create(known=other, place=self.lisbon)

        near = self.data("who_do_i_know", place="Lisbon")
        rows = [(r["person"]["name"], r["where"], r["distance_km"]) for r in near["people"]]
        self.assertEqual(rows, [("Wanjiru", "here", 24), ("Rui", "country", None)])
        self.assertEqual(near["people"][0]["tags"], ["a", "b"])
        by_country = self.data("who_do_i_know", country="pt")["people"]
        self.assertEqual({r["person"]["name"] for r in by_country}, {"Wanjiru", "Rui"})
        self.assertEqual(self.call("who_do_i_know", country="PRT")["code"], -32602)
        self.assertEqual(self.call("who_do_i_know")["code"], -32602)

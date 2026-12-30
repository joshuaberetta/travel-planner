"""More room in a bucket-list idea: several places, a region with no pin, a
range for its length, a season, the owner's own groups, no suggested dates
without a length, and many added in one call. The ideas here are made up."""

from datetime import date
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from travel import bucket, bucket_research, geocoding, mcp
from travel.models_bucket import Adventure, IdeaRequest

from . import pages
from .factories import make_place, make_stay, make_user
from .test_connector_fixes import feature

ANSWERS = {
    "hanoi": [feature("Hanoi", 21.03, 105.85, "VN", osm=11)],
    "luang prabang": [feature("Luang Prabang", 19.89, 102.13, "LA", osm=12)],
    "siem reap": [feature("Siem Reap", 13.36, 103.86, "KH", osm=13)],
    "atlas mountains": [
        feature(
            "Atlas Mountains", 31.06, -7.92, "MA", value="mountain_range", key="natural", osm=14
        )
    ],
    "rosenfels": [
        feature("Rosenfels", 47.9, 11.1, "DE", value="village", osm=21),
        feature("Rosenfels", 46.4, 11.6, "IT", value="village", osm=22),
    ],
    "eichberg": [feature("Eichberg", 47.3, 9.5, "CH", value="village", osm=23)],
    "ushuaia": [feature("Ushuaia", -54.8, -68.3, "AR", osm=15)],
}


def answer(query, limit=6, near=None):
    name = geocoding.plain(query.split(",")[0])
    return [r for r in map(geocoding._from_photon_feature, ANSWERS.get(name, [])) if r]


class Base(TestCase):
    TODAY = date(2027, 1, 4)

    def setUp(self):
        self.ana, self.ben = make_user("ana"), make_user("ben")
        patcher = mock.patch("travel.geocoding.search_remote", side_effect=answer)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, tool, /, user=None, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            user or self.ana,
            {"read", "write"},
        )
        if "error" in reply:
            return reply["error"]
        result = reply["result"]
        if result.get("isError"):
            return {"error": result["content"][0]["text"]}
        return result["structuredContent"]


class PlacesTests(Base):
    def test_an_idea_holds_several_places_in_order(self):
        made = self.call(
            "save_adventure",
            title="The slow road through Indochina",
            places=["Hanoi", "Luang Prabang", "Siem Reap"],
        )["adventure"]
        self.assertEqual(
            [p.split(",")[0] for p in made["places"]], ["Hanoi", "Luang Prabang", "Siem Reap"]
        )
        self.assertIn("Hanoi", made["place"])
        a = Adventure.objects.get(code=made["id"])
        self.assertEqual(bucket.where(a), "Hanoi → Luang Prabang → Siem Reap")
        # `place` alone changes the first and leaves the rest; an empty list clears all.
        self.call("save_adventure", id=made["id"], title="The slow road")
        self.assertEqual(len(Adventure.objects.get(pk=a.pk).places), 3)
        again = self.call("save_adventure", id=made["id"], places=["Siem Reap", "Hanoi"])
        self.assertEqual(
            [p.split(",")[0] for p in again["adventure"]["places"]], ["Siem Reap", "Hanoi"]
        )
        cleared = self.call("save_adventure", id=made["id"], places=[])["adventure"]
        self.assertEqual((cleared["places"], cleared["place"]), ([], ""))

    def test_one_not_found_saves_nothing(self):
        reply = self.call("save_adventure", title="Somewhere", places=["Hanoi", "Nowhereville"])
        self.assertIn("error", reply)
        self.assertFalse(Adventure.objects.exists())

    def test_the_page_and_the_form_show_and_keep_them(self):
        made = self.call(
            "save_adventure", title="The slow road", places=["Hanoi", "Luang Prabang"], days=20
        )["adventure"]
        self.client.force_login(self.ana)
        card = pages.props(self.client, reverse("travel:adventure_detail", args=[made["id"]]))[
            "adventure"
        ]
        self.assertEqual(card["where"], "Hanoi → Luang Prabang")
        self.assertEqual(len(card["places"]), 2)
        edit = reverse("travel:adventure_edit", args=[made["id"]])
        form = pages.props(self.client, edit)["form"]
        self.assertIn("Luang Prabang", form["fields"]["more_places"]["value"])

    def test_a_trip_made_together_gets_every_place_as_a_stop(self):
        a = Adventure.objects.create(
            owner=self.ana, title="The slow road", place=make_place("Hanoi", 21.03, 105.85, "VN")
        )
        bucket.set_more_places(a, [make_place("Luang Prabang", 19.89, 102.13, "LA")])
        with mock.patch("travel.billing.has_feature", return_value=True):
            trip, _invited = bucket.plan(self.ana, a, together=True)
        self.assertEqual([s.place.name for s in trip.stops.all()], ["Hanoi", "Luang Prabang"])


class RegionTests(Base):
    def test_a_mountain_range_as_a_place_is_flagged(self):
        reply = self.call(
            "save_adventure", title="Hut to hut in the Atlas", place="Atlas Mountains"
        )
        checks = reply.get("place_check") or []
        self.assertEqual(len(checks), 1, reply)
        self.assertIn("not one spot", " ".join(checks[0]["why"]))

    def test_a_region_stands_on_its_own(self):
        made = self.call("save_adventure", title="Hut to hut in the Atlas", region="The High Atlas")
        self.assertNotIn("place_check", made)
        made = made["adventure"]
        self.assertEqual((made["region"], made["place"]), ("The High Atlas", ""))
        self.assertEqual(bucket.where(Adventure.objects.get(code=made["id"])), "The High Atlas")


class LengthAndSeasonTests(Base):
    def test_a_range_and_not_sure_yet(self):
        made = self.call("save_adventure", title="Trans-Siberian", days=14, days_max=21)[
            "adventure"
        ]
        self.assertEqual((made["days"], made["days_max"]), (14, 21))
        self.assertTrue(made["fits_your_plans"])
        self.assertIn("error", self.call("save_adventure", id=made["id"], days=21, days_max=14))
        # A single new length replaces the range.
        one = self.call("save_adventure", id=made["id"], days=10)["adventure"]
        self.assertEqual((one["days"], one["days_max"]), (10, None))
        unsure = self.call("save_adventure", id=made["id"], length_unknown=True)["adventure"]
        self.assertEqual((unsure["days"], unsure["days_max"]), (None, None))

    def test_no_length_means_no_dates_and_says_why(self):
        made = self.call("save_adventure", title="Sail around the world")["adventure"]
        self.assertEqual(made["fits_your_plans"], [])
        self.assertIn("No length", made["fits_note"])
        a = Adventure.objects.get(code=made["id"])
        self.assertTrue(bucket.needs_length(a))
        self.assertEqual(bucket.fits(self.ana, a, self.TODAY), [])

    def test_the_shorter_end_of_a_range_is_what_has_to_fit(self):
        home = make_place("Porto", 41.15, -8.61, "PT")
        make_stay(self.ana.person, home, date(2027, 1, 1), date(2027, 3, 1))
        make_stay(self.ana.person, home, date(2027, 3, 17), date(2029, 6, 1))
        a = Adventure(owner=self.ana, title="x", days=14, days_max=21)
        self.assertEqual(len(bucket.fits(self.ana, a, self.TODAY)), 1)
        a.days = 20
        self.assertEqual(bucket.fits(self.ana, a, self.TODAY), [])

    def test_a_season_is_months_and_turns_round_in_the_south(self):
        made = self.call("save_adventure", title="Northern lights", season="winter", days=7)
        a = Adventure.objects.get(code=made["adventure"]["id"])
        self.assertEqual((made["adventure"]["season"], a.good_months), ("winter", [12, 1, 2]))
        south = self.call(
            "save_adventure", title="End of the world", season="summer", place="Ushuaia"
        )
        a = Adventure.objects.get(code=south["adventure"]["id"])
        self.assertEqual(a.good_months, [12, 1, 2])
        self.assertIn("code", self.call("save_adventure", title="x", season="monsoon"))
        cleared = self.call("save_adventure", id=a.code, when_unknown=True)["adventure"]
        self.assertEqual((cleared["season"], cleared["best_months"]), ("", []))


class GroupTests(Base):
    def test_groups_filter_the_list_and_stay_the_owners(self):
        self.call("save_adventure", title="Hut to hut", groups=["Hikes", "Europe"])
        self.call("save_adventure", title="Coast path", groups=["hikes"], open_to_friends=True)
        self.call("save_adventure", title="Night train", groups=["Europe"])
        listed = self.call("list_bucket_list", group="Hikes")
        self.assertEqual({a["title"] for a in listed["yours"]}, {"Hut to hut", "Coast path"})
        self.assertEqual({g.lower() for g in listed["groups"]}, {"hikes", "europe"})
        self.client.force_login(self.ana)
        page = self.client.get(reverse("travel:bucket"), {"group": "europe"})
        self.assertEqual(page.status_code, 200)
        from travel import views_bucket

        coast = Adventure.objects.get(title="Coast path")
        self.assertEqual(views_bucket.card(coast, self.ben, with_fits=False)["tags"], [])
        self.assertIn("code", self.call("save_adventure", title="x", groups=["a,b"]))


class BulkTests(Base):
    IDEAS = [
        {
            "title": "The slow road",
            "places": ["Hanoi", "Luang Prabang"],
            "days": 14,
            "days_max": 21,
        },
        {"title": "Hut to hut in the Atlas", "region": "The High Atlas", "season": "spring"},
        {"title": "Lost city", "place": "Nowhereville"},
        {"title": "Sail around the world", "groups": ["Big ones"]},
    ]

    def test_a_preview_saves_nothing_and_says_what_would_happen(self):
        Adventure.objects.create(owner=self.ana, title="sail around the world")
        seen = self.call("save_adventures", adventures=self.IDEAS, dry_run=True)
        self.assertTrue(seen["dry_run"])
        self.assertEqual(seen["counts"], {"added": 2, "already_there": 1, "failed": 1})
        self.assertEqual(seen["not_added"][0]["title"], "Lost city")
        self.assertIn("Nowhereville", seen["not_added"][0]["why"])
        self.assertEqual(Adventure.objects.filter(owner=self.ana).count(), 1)

    def test_the_good_ones_go_in_and_a_second_run_adds_nothing(self):
        done = self.call("save_adventures", adventures=self.IDEAS)
        self.assertEqual(done["counts"], {"added": 3, "already_there": 0, "failed": 1})
        road = Adventure.objects.get(title="The slow road")
        self.assertEqual(
            ([p.name for p in road.places], road.days_max), (["Hanoi", "Luang Prabang"], 21)
        )
        self.assertEqual(
            Adventure.objects.get(title="Sail around the world").tag_list, ["Big ones"]
        )
        again = self.call("save_adventures", adventures=self.IDEAS)
        self.assertEqual(again["counts"], {"added": 0, "already_there": 3, "failed": 1})

    def test_limits(self):
        many = [{"title": f"Idea {n}"} for n in range(51)]
        self.assertIn("code", self.call("save_adventures", adventures=many))
        self.assertIn("code", self.call("save_adventures", adventures=[]))


class CountryTests(Base):
    """The same name in two countries, and one that is only in another."""

    def test_the_country_given_decides_between_two(self):
        made = self.call("save_adventure", title="Hut to hut", place="Rosenfels", country="IT")
        self.assertIn(", IT", made["adventure"]["place"])
        by_name = self.call("save_adventure", title="Again", places=["Rosenfels"], country="Italy")
        self.assertIn(", IT", by_name["adventure"]["place"])
        # Without one it is a guess, and the answer says so.
        guess = self.call("save_adventure", title="Any", place="Rosenfels")
        self.assertIn("also in", " ".join(guess["place_check"][0]["why"]))

    def test_none_there_keeps_the_name_and_country_and_no_pin(self):
        made = self.call("save_adventure", title="Hut to hut", place="Eichberg", country="IT")
        self.assertIn("no pin", " ".join(made["place_check"][0]["why"]))
        made = made["adventure"]
        self.assertEqual((made["place"], made["region"]), ("", "Eichberg, Italy"))

    def test_a_country_nobody_knows_is_refused(self):
        said = self.call("save_adventure", title="Hut to hut", place="Hanoi", country="Nowhere")
        self.assertIn("country", said["message"])
        self.assertFalse(Adventure.objects.exists())

    def test_an_idea_from_the_page_keeps_to_its_country(self):
        def option(place, country):
            return {
                "title": place, "place": place, "country": country, "why": "", "months": [],
                "days": None, "budget": "",
            }  # fmt: skip

        idea = IdeaRequest.objects.create(
            user=self.ana,
            text="Walks",
            status="ok",
            options=[option("Rosenfels", "IT"), option("Eichberg", "IT")],
        )
        found = bucket_research.add_option(self.ana, idea, 0)
        self.assertEqual(found.place.country, "IT")
        kept = bucket_research.add_option(self.ana, idea, 1)
        self.assertEqual((kept.place, kept.region), (None, "Eichberg, Italy"))

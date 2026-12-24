"""The leaderboard: the numbers, who is named, and who is only counted."""

from datetime import date

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from travel import capitals, countries, history, leaderboard, mcp
from travel.models_history import VisitedCountry

from .factories import follow, make_place, make_stay, make_user


class ScoreTests(TestCase):
    def test_big_countries_count_for_more(self):
        big = leaderboard.score_of({"RU", "CN", "BR"})
        small = leaderboard.score_of({"LS", "LU", "SG", "MT"})
        self.assertGreater(big.world, 20)
        self.assertLess(small.world, 0.1)
        self.assertEqual((big.countries, small.countries), (3, 4))
        self.assertEqual(leaderboard.show("world", small.world), "<0.1%")
        self.assertEqual(leaderboard.show("world", 27.79), "27.8%")

    def test_every_country_has_a_size_and_a_capital(self):
        counted = {c for c in countries.ALL if countries.listed(c) and countries.ALL[c].sovereign}
        self.assertEqual(len(counted), countries.WORLD)
        self.assertEqual(counted - capitals.known(), set())
        self.assertEqual({c for c in countries.ALL if c not in leaderboard.KM2}, set())
        everything = leaderboard.score_of({c for c in countries.ALL if countries.listed(c)})
        self.assertEqual(everything.world, 100)

    def test_capitals_continents_and_lived(self):
        s = leaderboard.score_of(
            {"XE", "XS", "FR", "ZA", "AQ"},
            {"XE", "NZ"},  # never been to New Zealand: not counted as lived in
            [("XE", "London"), ("FR", "Paris"), ("FR", "Lyon"), ("ZA", "Cape Town"),
             ("ZA", "Pretoria"), ("XS", "Glasgow"), ("US", "Paris")],
        )  # fmt: skip
        self.assertEqual((s.countries, s.continents, s.capitals, s.lived), (4, 3, 3, 1))
        # Antarctica is a continent, but nobody's share of the world needs it.
        self.assertEqual(s.world, leaderboard.score_of({"XE", "XS", "FR", "ZA"}).world)

    def test_the_map_and_the_server_draw_the_same_uk(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        server = (root / "travel/data/uk_nations.json").read_bytes()
        self.assertEqual(server, (root / "frontend/src/assets/uk-nations.json").read_bytes())

    def test_positions_and_what_they_earn(self):
        self.assertEqual(leaderboard.place(5, [9, 5, 5, 1]), (2, 4))
        self.assertEqual(leaderboard.tier(1, 19), "")  # too few to say anything
        self.assertEqual(leaderboard.tier(5, 20), "top5")
        self.assertEqual(leaderboard.tier(10, 400), "top10")
        self.assertEqual(leaderboard.tier(40, 400), "top10pc")
        self.assertEqual(leaderboard.tier(100, 400), "top25pc")
        self.assertEqual(leaderboard.tier(101, 400), "")


class BoardTests(TestCase):
    def setUp(self):
        cache.clear()
        self.maya, self.ines, self.vera = make_user("maya"), make_user("ines"), make_user("vera")
        history.set_countries(self.maya, ["BR", "FR", "XE"])
        history.describe(self.maya, "FR", status="lived")
        make_stay(
            self.maya.person,
            make_place("Paris", 48.85, 2.35, "FR"),
            date(2024, 5, 1),
            date(2024, 5, 4),
        )
        history.set_countries(self.ines, ["RU", "CN"])
        history.set_countries(self.vera, ["US", "CA", "AU", "IN"])
        follow(self.maya, self.ines)
        follow(self.maya, self.vera)
        history.set_sharing(self.ines, True)  # Vera keeps hers to herself

    def crowd(self, n):
        for i in range(n):
            history.set_countries(make_user(f"t{i}"), ["LU"])
        cache.clear()

    def test_friends_are_named_and_others_only_counted(self):
        board = leaderboard.board(self.maya)
        self.assertEqual([r["user"].username for r in board["people"]], ["maya", "ines"])
        self.assertEqual((board["field"], board["badge"]), (None, None))
        world = board["metrics"][0]
        self.assertEqual(
            (world["key"], world["friends"], world["all"]),
            ("world", {"position": 2, "of": 2}, None),
        )
        self.assertEqual(board["score"]["capitals"], 1)
        self.assertEqual(board["score"]["lived"], 1)

    def test_a_position_among_everyone_needs_a_field(self):
        self.crowd(leaderboard.MIN_FIELD)
        board = leaderboard.board(self.maya)
        self.assertEqual(board["field"], leaderboard.MIN_FIELD + 3)
        world = board["metrics"][0]
        # Vera, who shares nothing, is ahead of Maya: counted, not named.
        self.assertEqual(world["all"], {"position": 3, "of": leaderboard.MIN_FIELD + 3})
        self.assertEqual(world["tier"], "top5")
        self.assertEqual(board["badge"]["text"], "Top 5 for world covered")
        self.assertNotIn("vera", [r["user"].username for r in board["people"]])

    def test_the_page_and_the_tool(self):
        self.client.force_login(self.maya)
        page = self.client.get(reverse("travel:leaderboard"), headers={"X-Page": "1"})
        props = page.json()["props"]
        self.assertEqual(
            [(r["name"], r["me"]) for r in props["people"]], [("maya", True), ("ines", False)]
        )
        self.assertEqual(props["been"], {"BR": "visited", "FR": "lived", "XE": "visited"})
        self.assertNotIn("vera", page.content.decode())
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "get_leaderboard", "arguments": {}},
            },
            self.maya,
            {"read"},
        )
        out = reply["result"]["structuredContent"]
        self.assertEqual([f["name"] for f in out["friends"]], ["ines", "maya"])
        self.assertEqual(out["you"]["countries"]["value"], 3)
        self.assertIsNone(out["travellers_counted"])

    def test_someone_with_nothing_ticked(self):
        board = leaderboard.board(make_user("new"))
        self.assertEqual(board["score"]["countries"], 0)
        self.assertTrue(all(m["all"] is None and m["tier"] == "" for m in board["metrics"]))

    def test_an_old_uk_tick_moves_when_it_can(self):
        from importlib import import_module

        from django.apps import apps

        tomas = make_user("tomas")
        VisitedCountry.objects.create(user=tomas, country="GB", status="lived", year=2015)
        make_stay(
            tomas.person,
            make_place("London", 51.5, -0.12, "GB"),
            date(2024, 5, 1),
            date(2024, 5, 4),
        )
        VisitedCountry.objects.create(user=self.vera, country="GB")  # nowhere to place it
        import_module("travel.migrations.0057_uk_as_four_countries").forwards(apps, None)
        row = VisitedCountry.objects.get(user=tomas, country="XE")
        self.assertEqual((row.status, row.year), ("lived", 2015))
        self.assertTrue(VisitedCountry.objects.filter(user=self.vera, country="GB").exists())

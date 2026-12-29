"""How much of the world someone has covered: land and capital cities."""

from datetime import date

from django.test import TestCase

from travel import capitals, countries, history
from travel.areas import KM2
from travel.models_history import VisitedCountry

from .factories import make_place, make_stay, make_user
from .test_wall import mcp_call


class ExtentTests(TestCase):
    def setUp(self):
        self.maya, self.vera = make_user("maya"), make_user("vera")

    def land(self, *codes):
        VisitedCountry.objects.filter(user=self.maya).delete()
        history.set_countries(self.maya, codes)
        return history.extent(self.maya)["land_percent"]

    def test_big_countries_count_for_more(self):
        self.assertGreater(self.land("RU", "CN", "BR"), 20)
        self.assertLess(self.land("LS", "LU", "SG", "MT"), 0.1)
        # Nobody's share of the world needs Antarctica.
        self.assertEqual(self.land("FR", "ZA", "AQ"), self.land("FR", "ZA"))
        self.assertEqual(self.land(*(c for c in countries.ALL if countries.listed(c))), 100)

    def test_every_country_has_a_size_and_a_capital(self):
        counted = {c for c in countries.ALL if countries.listed(c) and countries.ALL[c].sovereign}
        self.assertEqual(len(counted), countries.WORLD)
        self.assertEqual(counted - capitals.known(), set())
        self.assertEqual({c for c in countries.ALL if c not in KM2}, set())

    def test_the_tool_has_both_figures(self):
        history.set_countries(self.maya, ["BR", "FR"])
        for name, lat, lng in (("Paris", 48.85, 2.35), ("Lyon", 45.76, 4.84)):
            history.add_city(self.maya, make_place(name, lat, lng, "FR"))
        numbers = mcp_call(self.maya, "get_travel_history")["structuredContent"]["numbers"]
        self.assertEqual((numbers["countries"], numbers["capital_cities"]), (2, 1))
        self.assertGreater(numbers["land_percent"], 5)

    def test_the_leaderboard_is_gone(self):
        self.client.force_login(self.maya)
        self.assertEqual(self.client.get("/been/leaderboard/").status_code, 404)

    def test_the_map_and_the_server_draw_the_same_uk(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        server = (root / "travel/data/uk_nations.json").read_bytes()
        self.assertEqual(server, (root / "frontend/src/assets/uk-nations.json").read_bytes())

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

from unittest import mock

import requests
from django.test import TestCase
from django.urls import reverse

from travel import geocoding
from travel.models import GeocodeCache

from .factories import make_place, make_user

PHOTON = {
    "features": [
        {
            "geometry": {"coordinates": [44.8271, 41.7151]},
            "properties": {
                "name": "Tbilisi",
                "city": "Tbilisi",
                "country": "Georgia",
                "countrycode": "ge",
                "osm_type": "R",
                "osm_id": 2058,
            },
        },
        {"geometry": {"coordinates": []}, "properties": {"name": "broken"}},
    ]
}


def fake_response(payload):
    resp = mock.Mock()
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


class GeocodingTests(TestCase):
    @mock.patch("travel.geocoding.requests.get")
    def test_remote_search_parses_and_caches(self, get):
        get.return_value = fake_response(PHOTON)
        results = geocoding.search_remote("Tbilisi")
        self.assertEqual(len(results), 1)
        r = results[0]
        self.assertEqual(
            (r.name, r.country, r.lat, r.lng, r.source_id),
            ("Tbilisi", "GE", 41.7151, 44.8271, "R2058"),
        )
        headers = get.call_args.kwargs["headers"]
        self.assertIn("travel-planner", headers["User-Agent"])
        # Second time (different spacing and case) comes from the cache.
        geocoding.search_remote("  tbilisi ")
        self.assertEqual(get.call_count, 1)
        self.assertTrue(GeocodeCache.objects.filter(query="tbilisi").exists())

    @mock.patch("travel.geocoding.requests.get", side_effect=requests.ConnectionError("down"))
    def test_remote_failure_is_quiet_and_not_cached(self, get):
        self.assertEqual(geocoding.search_remote("Tbilisi"), [])
        self.assertFalse(GeocodeCache.objects.exists())

    @mock.patch("travel.geocoding.requests.get")
    def test_short_queries_skip_the_service(self, get):
        self.assertEqual(geocoding.search("a"), [])
        get.assert_not_called()

    @mock.patch("travel.geocoding.requests.get")
    def test_search_view_lists_local_then_remote(self, get):
        get.return_value = fake_response(PHOTON)
        make_place("Tbilisi old town", 41.69, 44.80, "GE")
        user = make_user("jody")
        self.client.force_login(user)
        resp = self.client.get(reverse("travel:place_search"), {"q": "Tbilisi"})
        results = resp.json()["results"]
        self.assertEqual(results[0]["name"], "Tbilisi old town")
        self.assertTrue(results[0]["place_id"])  # shown as "saved" in the picker
        self.assertIn("R2058", [r["source_id"] for r in results[1:]])
        empty = self.client.get(reverse("travel:place_search")).json()
        self.assertEqual((empty["results"], empty["failed"]), ([], False))

    def test_get_or_create_place_dedupes_by_proximity(self):
        p = make_place("Geneva", 46.2044, 6.1432, "CH")
        again = geocoding.get_or_create_place({"name": "geneva", "lat": 46.205, "lng": 6.143})
        self.assertEqual(again, p)


class OnePlaceOnceTests(TestCase):
    """The list a person picks from shows a town once, whoever it came from."""

    def found(self, name, lat, lng, kind="city", detail="Belgium", ident="x"):
        return geocoding.PlaceResult(
            name=name, city=name if kind != "venue" else "Leuven", country="BE",
            lat=lat, lng=lng, source="photon", source_id=ident, kind=kind, detail=detail,
        )  # fmt: skip

    def search(self, *remote):
        with mock.patch.object(geocoding, "search_remote", return_value=list(remote)):
            return geocoding.search_checked("leuven")[0]

    def test_a_name_typed_exactly_still_lists_the_places_spelt_plainly(self):
        def place(name, country, lat, lng, ident, kind="city"):
            return geocoding.PlaceResult(
                name=name, city=name, country=country, lat=lat, lng=lng, source="photon",
                source_id=ident, kind=kind, detail=country,
            )  # fmt: skip

        answers = {
            ("mérida", True): [place("Mérida", "ES", 38.9, -6.3, "es")],
            ("mérida", False): [place("Mérida", "ES", 38.9, -6.3, "es")],
            ("merida", True): [
                place("Mérida", "MX", 20.97, -89.6, "mx"),
                place("Mérida", "VE", 8.6, -71.1, "ve"),
            ],
            ("koh chang", True): [place("Koh Chang shuttle", "TH", 12.1, 102.3, "bus", "venue")],
            ("koh chang", False): [],
            ("ko chang", True): [place("Ko Chang", "TH", 12.05, 102.33, "th", "island")],
        }

        def remote(query, limit=6, near=None, areas=False, typing=False):
            return list(answers.get((query.lower(), typing), []))

        with mock.patch.object(geocoding, "search_remote", side_effect=remote):
            merida = geocoding.search_checked("Mérida")[0]
            island = geocoding.search_checked("Koh Chang")[0]
        self.assertEqual([r.country for r in merida], ["ES", "MX", "VE"])
        # The island before the venue that happens to carry its name.
        self.assertEqual([r.name for r in island], ["Ko Chang", "Koh Chang shuttle"])

    def test_a_saved_town_and_its_found_copies_are_one_row(self):
        saved = make_place("Leuven", 50.879, 4.701, "BE")
        rows = self.search(
            self.found("Leuven", 50.88, 4.70, ident="a"),
            self.found("Leuven", 50.95, 4.76, kind="county", detail="Flanders, Belgium", ident="b"),
        )
        self.assertEqual([(r.name, r.place_id) for r in rows], [("Leuven", saved.pk)])
        self.assertEqual(rows[0].detail, "Belgium")

    def test_two_venues_of_one_name_stay_apart_unless_on_the_same_spot(self):
        rows = self.search(
            self.found("Café Luna", 50.88, 4.70, "venue", "Leuven, Belgium", "a"),
            self.found("Café Luna", 50.95, 4.80, "venue", "Leuven, Belgium", "b"),
            self.found("Café Luna", 50.8801, 4.7001, "venue", "Leuven, Belgium", "c"),
        )
        self.assertEqual([r.source_id for r in rows], ["a", "b"])

    def test_a_town_and_whatever_carries_its_name_there_are_one_row(self):
        # Its station or district comes back under the town's own name: still one row,
        # the saved copy first even though it reads "Belgium" and the found one more.
        saved = make_place("Leuven", 50.879, 4.701, "BE")
        rows = self.search(
            self.found("Leuven", 50.881, 4.716, "venue", "Flemish Brabant, Belgium", "a"),
            self.found("Leuven", 50.90, 4.75, "administrative", "Flemish Brabant, Belgium", "b"),
        )
        self.assertEqual([r.place_id for r in rows], [saved.pk])
        saved.delete()
        rows = self.search(
            self.found("Leuven", 50.881, 4.716, "venue", "Flemish Brabant, Belgium", "a"),
            self.found("Leuven", 50.90, 4.75, "administrative", "Flemish Brabant, Belgium", "b"),
        )
        # The area stands for both: towns and areas come before venues.
        self.assertEqual([r.source_id for r in rows], ["b"])

    def test_a_city_and_the_province_named_after_it_read_the_same_and_are_one_row(self):
        # The province's middle is some 35 km from the city: past the town rule.
        rows = self.search(
            self.found("Leuven", 50.88, 4.70, ident="a"),
            self.found("Leuven", 51.10, 5.05, kind="state", ident="b"),
        )
        self.assertEqual([r.source_id for r in rows], ["a"])

    def test_a_town_of_the_same_name_elsewhere_is_another_place(self):
        rows = self.search(
            self.found("Leuven", 50.88, 4.70, ident="a"), self.found("Leuven", 52.4, 5.9, ident="b")
        )
        self.assertEqual(len(rows), 2)

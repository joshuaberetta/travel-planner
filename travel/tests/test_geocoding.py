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
        user = make_user("josh")
        self.client.force_login(user)
        resp = self.client.get(reverse("travel:place_search"), {"q": "Tbilisi"})
        results = resp.json()["results"]
        self.assertEqual(results[0]["name"], "Tbilisi old town")
        self.assertTrue(results[0]["place_id"])  # shown as "saved" in the picker
        self.assertIn("R2058", [r["source_id"] for r in results[1:]])
        self.assertEqual(
            self.client.get(reverse("travel:place_search")).json(),
            {"results": [], "failed": False},
        )

    def test_get_or_create_place_dedupes_by_proximity(self):
        p = make_place("Geneva", 46.2044, 6.1432, "CH")
        again = geocoding.get_or_create_place({"name": "geneva", "lat": 46.205, "lng": 6.143})
        self.assertEqual(again, p)

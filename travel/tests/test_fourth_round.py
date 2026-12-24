"""Fourth round: a geocoder that fails or refuses is not "no such place",
fewer requests are made per lookup, and smaller points on places, drafts."""

import json
from datetime import date
from unittest import mock

import requests
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from travel import geocoding, mcp
from travel.models import GeocodeCache

from . import pages
from .factories import make_place, make_stay, make_user
from .test_connector_fixes import feature

PARIS = {"features": [feature("Paris", 48.86, 2.35, "FR", osm=1)]}


def reply(status=200, body=None, headers=None):
    resp = mock.Mock(status_code=status, headers=headers or {})
    resp.json.return_value = body if body is not None else {"features": []}
    return resp


class Base(TestCase):
    def setUp(self):
        self.mina = make_user("mina")
        cache.delete(geocoding.DOWN_KEY)
        self.addCleanup(cache.delete, geocoding.DOWN_KEY)

    def call(self, tool, /, **arguments):
        reply_ = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            self.mina,
            {"read", "write", "budget"},
        )
        if "error" in reply_:
            return reply_["error"]
        result = reply_["result"]
        if result.get("isError"):
            return json.loads(result["content"][0]["text"])
        return result["structuredContent"]


class LookupFailureTests(Base):
    """1. "Lookup failed" is told apart from "no match", and never cached."""

    def idea(self):
        return self.call("save_adventure", title="City break", place="Paris", dry_run=True)

    @mock.patch("travel.geocoding.requests.get")
    def test_a_refusal_is_reported_as_a_failed_lookup(self, get):
        get.return_value = reply(429, headers={"Retry-After": "30"})
        out = self.idea()
        self.assertIn("isn't answering", out["error"])
        self.assertIn("doesn't mean there is no such place", out["fields"]["place"][0])
        self.assertNotIn("Couldn't find", str(out))

    @mock.patch("travel.geocoding.requests.get")
    def test_a_failure_is_not_cached_and_the_next_try_works(self, get):
        get.return_value = reply(503)
        self.assertIn("isn't answering", self.idea()["error"])
        self.assertFalse(GeocodeCache.objects.exists())
        get.return_value = reply(200, PARIS)
        self.assertEqual(self.idea()["adventure"]["places"], ["Paris, FR"])
        self.assertTrue(GeocodeCache.objects.exists())

    @mock.patch("travel.geocoding.requests.get")
    def test_a_timeout_is_tried_once_more(self, get):
        get.side_effect = [requests.Timeout(), reply(200, PARIS)]
        self.assertEqual(self.idea()["adventure"]["places"], ["Paris, FR"])
        self.assertEqual(get.call_count, 2)

    @mock.patch("travel.geocoding.requests.get")
    def test_after_a_refusal_it_is_left_alone_for_a_while(self, get):
        get.return_value = reply(429, headers={"Retry-After": "30"})
        self.idea()
        self.assertEqual(get.call_count, 1)  # no second try straight into a limit
        self.call("save_adventure", title="Other", place="Rome", dry_run=True)
        self.assertEqual(get.call_count, 1)
        cache.delete(geocoding.DOWN_KEY)  # the pause is over
        get.return_value = reply(200, PARIS)
        self.assertEqual(self.idea()["adventure"]["places"], ["Paris, FR"])

    @mock.patch("travel.geocoding.requests.get")
    def test_no_match_still_says_no_match(self, get):
        get.return_value = reply(200, {"features": []})
        out = self.idea()
        self.assertIn("Couldn't find", out["fields"]["place"][0])

    @mock.patch("travel.geocoding.requests.get")
    def test_a_saved_place_still_works_and_says_the_lookup_was_down(self, get):
        make_place("Porto", 41.15, -8.61, "PT")
        get.return_value = reply(429)
        out = self.call("save_adventure", title="Port", place="Porto", dry_run=True)
        self.assertEqual(out["adventure"]["places"], ["Porto, PT"])
        self.assertIn("wasn't answering", " ".join(out["place_check"][0]["why"]))

    @mock.patch("travel.geocoding.requests.get")
    def test_the_website_search_says_the_lookup_failed(self, get):
        get.return_value = reply(429)
        self.client.force_login(self.mina)
        data = self.client.get(reverse("travel:place_search"), {"q": "Paris"}).json()
        self.assertEqual(data, {"results": [], "failed": True})
        cache.delete(geocoding.DOWN_KEY)
        get.return_value = reply(200, PARIS)
        data = self.client.get(reverse("travel:place_search"), {"q": "Paris"}).json()
        self.assertFalse(data["failed"])
        self.assertEqual(data["results"][0]["name"], "Paris")

    @mock.patch("travel.geocoding.requests.get")
    def test_a_place_right_by_a_stay_is_asked_for_once(self, get):
        get.return_value = reply(200, PARIS)
        reims = make_place("Reims", 49.26, 4.03, "FR")
        make_stay(self.mina.person, reims, date(2027, 1, 1), date(2027, 1, 3))
        self.call("plan_stay", place="Paris", start="2027-01-04", end="2027-01-06", dry_run=True)
        self.assertEqual(get.call_count, 1)  # nothing more could change the answer
        self.call("plan_stay", place="Paris", start="2027-01-04", end="2027-01-06", dry_run=True)
        self.assertEqual(get.call_count, 1)  # and the answer is cached

    @mock.patch("travel.geocoding.requests.get")
    def test_between_two_far_stays_it_is_asked_for_three_times_at_most(self, get):
        # One plain request and one leaning towards each stay; #61 made up to six.
        get.return_value = reply(200, PARIS)
        bangkok = make_place("Bangkok", 13.75, 100.5, "TH")
        make_stay(self.mina.person, bangkok, date(2026, 12, 20), date(2027, 1, 2))
        make_stay(self.mina.person, make_place(), date(2027, 1, 6), date(2027, 1, 20))
        self.call(
            "plan_stay", place="Koh Chang", start="2027-01-04", end="2027-01-06", dry_run=True
        )
        self.assertLessEqual(get.call_count, 4)  # two spellings, then one per stay
        get.reset_mock()
        self.call("plan_stay", place="Paris", start="2027-01-04", end="2027-01-06", dry_run=True)
        self.assertLessEqual(get.call_count, 3)


ISLAND = {
    "koh phangan": [
        {
            **feature(
                "Koh Phangan Public Park", 9.73, 100.0, "TH", value="park", key="leisure", osm=2
            ),
        }
    ],
    "ko pha-ngan": [feature("Ko Pha-ngan", 9.74, 100.03, "TH", value="island", osm=3)],
}
ISLAND["koh phangan"][0]["properties"]["county"] = "Ko Pha-ngan District"


def answer(query, limit=6, near=None):
    name = query.split(",")[0].strip().lower()
    return [r for r in map(geocoding._from_photon_feature, ISLAND.get(name, [])) if r]


class SmallerTests(Base):
    @mock.patch("travel.geocoding.search_remote", side_effect=answer)
    def test_the_island_a_park_is_named_after_is_found_through_the_park(self, _search):
        out = self.call(
            "plan_stay", place="Koh Phangan", start="2027-01-04", end="2027-01-06", dry_run=True
        )
        self.assertEqual(out["item"]["place"]["name"], "Ko Pha-ngan")

    FLIGHT = {
        "title": "TP 259 to Toronto",
        "reference": "AAA111",
        "origin": "Lisbon (LIS)",
        "destination": "Toronto (YYZ)",
        "starts_at": "2028-02-05T12:00",
        "start_tz": "Europe/Lisbon",
    }

    def test_the_same_flight_under_another_reference_is_offered_as_a_match(self):
        first = self.call("add_booking", kind="flight", **self.FLIGHT)
        again = self.FLIGHT | {"reference": "ZZZ999", "origin": "", "destination": ""}
        out = self.call(
            "create_drafts", items=[{"kind": "booking", "booking_kind": "flight", **again}]
        )
        draft = out["drafts"][0]
        self.assertIsNone(draft["match"])
        self.assertEqual(draft["possible_matches"][0]["id"], first["id"])
        self.assertIn("match_id", draft["problems"]["match"][0])
        self.client.force_login(self.mina)
        row = pages.props(self.client, reverse("travel:drafts"))["drafts"][0]
        self.assertEqual(row["possible"][0]["id"], first["id"])

    def test_another_flight_at_that_time_is_not(self):
        self.call("add_booking", kind="flight", **self.FLIGHT)
        other = self.FLIGHT | {
            "title": "AC 801",
            "reference": "ZZZ999",
            "origin": "Porto (OPO)",
            "destination": "Montreal (YUL)",
        }
        out = self.call(
            "create_drafts", items=[{"kind": "booking", "booking_kind": "flight", **other}]
        )
        self.assertEqual(out["drafts"][0]["possible_matches"], [])

    def test_changes_are_listed_under_plain_labels(self):
        self.call("add_booking", kind="flight", **self.FLIGHT)
        later = self.FLIGHT | {"starts_at": "2028-02-05T13:30", "seat": "14C"}
        self.call("create_drafts", items=[{"kind": "booking", "booking_kind": "flight", **later}])
        self.client.force_login(self.mina)
        changes = pages.props(self.client, reverse("travel:drafts"))["drafts"][0]["match"][
            "changes"
        ]
        labels = {c["field"]: c["label"] for c in changes}
        self.assertEqual(labels["starts_at"], "Departs or checks in")
        self.assertNotIn("_", "".join(labels.values()))

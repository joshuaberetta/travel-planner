"""Third round: the live "Koh Chang" case (a wrong place saved earlier, and a
stay in Europe straight after), two places of one name in one country, and
what the Drafts page shows of a flight across time zones."""

import json
from datetime import date
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from travel import geocoding, mcp
from travel.models import Booking, Place

from . import pages
from .factories import make_place, make_stay, make_user
from .test_connector_fixes import feature

SWEDEN = feature("Koh Chang", 59.2, 18.3, "SE", value="islet", osm=1)
ANSWERS = {
    "koh chang": [
        SWEDEN,
        feature(
            "Koh Chang Thai Kitchen", 59.33, 18.06, "SE", value="restaurant", key="amenity", osm=2
        ),
    ],
    # The geocoder's own order: the small one in Ranong before the one in Trat.
    "ko chang": [
        feature("Ko Chang", 9.83, 98.44, "TH", value="island", osm=3),
        feature("Ko Chang", 12.05, 102.33, "TH", value="island", osm=4),
    ],
    "koh phangan": [
        feature("Koh Phangan", 59.31, 18.07, "SE", value="restaurant", key="amenity", osm=5)
    ],
    "ko phangan": [feature("Ko Pha-ngan", 9.74, 100.03, "TH", value="island", osm=6)],
    "porto": [feature("Porto", 41.15, -8.61, "PT", osm=7)],
}


def answer(query, limit=6, near=None):
    name = geocoding.plain(query.split(",")[0])
    return [r for r in map(geocoding._from_photon_feature, ANSWERS.get(name, [])) if r]


class Base(TestCase):
    def setUp(self):
        self.mina = make_user("mina")
        patcher = mock.patch("travel.geocoding.search_remote", side_effect=answer)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, tool, /, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            self.mina,
            {"read", "write", "budget"},
        )
        if "error" in reply:
            return reply["error"]
        result = reply["result"]
        if result.get("isError"):
            return json.loads(result["content"][0]["text"])
        return result["structuredContent"]


class LiveCaseTests(Base):
    """A stay in Thailand until 2 January, Brussels from the 6th, and a wrong
    "Koh Chang" in Sweden saved by an earlier lookup."""

    def setUp(self):
        super().setUp()
        bangkok = make_place("Bangkok", 13.75, 100.5, "TH")
        brussels = make_place("Brussels", 50.85, 4.35, "BE")
        make_stay(self.mina.person, bangkok, date(2026, 12, 20), date(2027, 1, 2))
        make_stay(self.mina.person, brussels, date(2027, 1, 6), date(2027, 1, 20))
        self.wrong = Place.objects.create(
            name="Koh Chang", city="Tyresö kommun", country="SE", lat=59.2, lng=18.3,
            source="photon", source_id="N1",
        )  # fmt: skip

    def stay(self, place, **more):
        return self.call(
            "plan_stay", place=place, start="2027-01-04", end="2027-01-06", dry_run=True, **more
        )

    def test_koh_chang_is_the_island_by_the_thai_stay_not_the_saved_one(self):
        out = self.stay("Koh Chang")
        place = out["item"]["place"]
        self.assertEqual(place["country"], "TH")
        self.assertAlmostEqual(place["lat"], 12.05)

    def test_ko_chang_is_too(self):
        self.assertEqual(self.stay("Ko Chang")["item"]["place"]["country"], "TH")

    def test_two_of_the_name_in_one_country_are_always_said(self):
        out = self.stay("Koh Chang", country="TH")
        why = " ".join(out["place_check"][0]["why"])
        self.assertIn("Thailand has 2 places with this name", why)
        others = out["place_check"][0]["others"]
        self.assertAlmostEqual(others[0]["lat"], 9.83)

    def test_the_same_name_abroad_is_always_said(self):
        why = " ".join(self.stay("Koh Chang")["place_check"][0]["why"])
        self.assertIn("Sweden", why)

    def test_a_name_spelt_with_other_spaces_is_the_same_name(self):
        out = self.stay("Koh Phangan")
        self.assertEqual(out["item"]["place"]["name"], "Ko Pha-ngan")
        self.assertNotIn("not the name given", str(out.get("place_check", "")))

    def test_an_idea_with_no_dates_asks(self):
        out = self.call("save_adventure", title="Island week", place="Koh Chang", dry_run=True)
        self.assertIn("also in", " ".join(out["place_check"][0]["why"]))


class DistanceTests(Base):
    def test_a_stay_months_away_is_not_what_a_place_is_far_from(self):
        make_stay(
            self.mina.person, make_place("Montreal", 45.5, -73.57, "CA"),
            date(2027, 6, 1), date(2027, 6, 20),
        )  # fmt: skip
        out = self.call("plan_stay", place="Porto", start="2027-01-04", end="2027-01-06")
        self.assertNotIn("place_check", out)

    def test_a_stay_the_week_before_is(self):
        make_stay(
            self.mina.person, make_place("Bangkok", 13.75, 100.5, "TH"),
            date(2026, 12, 20), date(2027, 1, 2),
        )  # fmt: skip
        out = self.call("plan_stay", place="Porto", start="2027-01-04", end="2027-01-06")
        self.assertIn("km from the stays", " ".join(out["place_check"][0]["why"]))


class DraftPageTests(Base):
    FLIGHT = {
        "kind": "booking",
        "booking_kind": "flight",
        "title": "Flight to Canada",
        "reference": "TESTCD",
        "origin": "Lisbon (LIS)",
        "destination": "Toronto (YYZ)",
        "starts_at": "2028-02-05T12:00",
        "start_tz": "Europe/Lisbon",
        "ends_at": "2028-02-05T15:00",
        "end_tz": "America/Toronto",
        "cost": "600",
        "refund": "450",
        "currency": "EUR",
        "cancel_by": "2028-01-20T23:59",
    }

    def rows(self):
        self.client.force_login(self.mina)
        return pages.props(self.client, reverse("travel:drafts"))["drafts"]

    def test_each_end_of_a_flight_is_on_its_own_clock(self):
        self.call("create_drafts", items=[self.FLIGHT])
        row = self.rows()[0]
        self.assertEqual(row["when"], "Sat 5 Feb 2028, 12:00 WET → 15:00 EST")

    def test_the_refund_is_shown(self):
        self.call("create_drafts", items=[self.FLIGHT])
        details = {d["label"]: d["value"] for d in self.rows()[0]["details"]}
        self.assertEqual(details["Refund if cancelled"], "450 EUR")

    def test_a_match_and_its_changes_read_as_times_not_as_data(self):
        saved = {k: v for k, v in self.FLIGHT.items() if k != "booking_kind"} | {"kind": "flight"}
        self.call("add_booking", **saved)
        self.call("create_drafts", items=[self.FLIGHT | {"starts_at": "2028-02-05T13:30"}])
        match = self.rows()[0]["match"]
        self.assertEqual(match["when"], "Sat 5 Feb 2028, 12:00 WET → 15:00 EST")
        change = next(c for c in match["changes"] if c["field"] == "starts_at")
        self.assertEqual(change["old"], "Sat 5 Feb 2028, 12:00 WET")
        self.assertEqual(change["new"], "Sat 5 Feb 2028, 13:30 WET")
        self.assertNotIn("+00:00", str(match))

    def test_another_wording_of_the_route_offers_the_saved_booking(self):
        saved = {k: v for k, v in self.FLIGHT.items() if k != "booking_kind"} | {"kind": "flight"}
        first = self.call("add_booking", **saved)
        reworded = self.FLIGHT | {
            "origin": "Lissabon Airport",
            "destination": "Pearson Airport",
            "starts_at": "2028-02-05T13:30",
        }
        out = self.call("create_drafts", items=[reworded])["drafts"][0]
        self.assertEqual(out["possible_matches"][0]["id"], first["id"])
        row = self.rows()[0]
        self.assertEqual(row["possible"][0]["id"], first["id"])
        self.assertEqual(row["problems"], [])
        # Choosing it on the page updates that booking instead of adding one.
        self.client.post(row["confirm_url"], {"match_id": first["id"]})
        booking = Booking.objects.get()
        self.assertEqual(booking.pk, first["id"])
        self.assertEqual(booking.origin, "Lissabon Airport")

    def test_the_way_back_is_still_another_booking(self):
        saved = {k: v for k, v in self.FLIGHT.items() if k != "booking_kind"} | {"kind": "flight"}
        self.call("add_booking", **saved)
        back = saved | {
            "origin": "Toronto (YYZ)",
            "destination": "Lisbon (LIS)",
            "starts_at": "2028-02-20T19:00",
            "start_tz": "America/Toronto",
            "ends_at": "2028-02-21T07:00",
            "end_tz": "Europe/Lisbon",
        }
        self.assertFalse(self.call("add_booking", **back)["matched_existing"])
        self.assertEqual(Booking.objects.count(), 2)

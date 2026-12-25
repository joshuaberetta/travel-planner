"""Second round of fixes from a full recheck of the connector and the app:
places spelt two ways, a changed booking worded differently, unknown fields,
an idea with several places, a joint stay on the map, what the Drafts page
shows, areas given as places, previews that match the real call, an event
outside its stay, and a to-do list that says where it stops."""

import json
from datetime import date, timedelta
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import geocoding, mcp, services
from travel.models import Booking, Draft, Event, Stay, Trip
from travel.models_bucket import Adventure
from travel.models_history import VisitedCountry

from . import pages
from .factories import make_contact, make_place, make_stay, make_user
from .test_connector_fixes import feature

ANSWERS = {
    # The geocoder's first answer for the Thai island is an islet near Stockholm.
    "koh chang": [
        feature("Koh Chang", 59.2, 18.3, "SE", value="islet", osm=1),
        feature(
            "Koh Chang Paradise Resort", 12.06, 102.3, "TH", value="hotel", key="tourism", osm=2
        ),
    ],
    "ko chang": [feature("Ko Chang", 12.05, 102.33, "TH", value="island", osm=3)],
    "lonely beach": [
        feature("Siam Private Beach Club", 11.99, 102.29, "TH", value="beach", key="natural", osm=4)
    ],
    "hanoi": [feature("Hanoi", 21.03, 105.85, "VN", osm=5)],
    "siem reap": [feature("Siem Reap", 13.36, 103.86, "KH", osm=6)],
    "luang prabang": [feature("Luang Prabang", 19.89, 102.13, "LA", osm=7)],
    "the alps": [feature("The Alps", 51.2, -115.5, "CA", value="hamlet", osm=8)],
    "the sahara": [feature("Sahara", 36.14, -115.16, "US", value="casino", key="tourism", osm=9)],
    "lyon": [feature("Lyon", 45.76, 4.84, "FR", osm=10)],
}


def answer(query, limit=6, near=None):
    name = geocoding.plain(query.split(",")[0])
    return [r for r in map(geocoding._from_photon_feature, ANSWERS.get(name, [])) if r]


class Base(TestCase):
    def setUp(self):
        self.mina = make_user("mina")
        self.oto = make_contact(self.mina, "Oto")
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


class PlaceTests(Base):
    """1. Koh and Ko are one word, the stays around it decide, and a name
    given with coordinates is kept."""

    def test_koh_chang_between_thai_stays_is_the_thai_island(self):
        bangkok = make_place("Bangkok", 13.75, 100.5, "TH")
        make_stay(self.mina.person, bangkok, date(2028, 2, 1), date(2028, 2, 5))
        out = self.call("plan_stay", place="Koh Chang", start="2028-02-05", end="2028-02-12")
        self.assertEqual(out["item"]["place"]["country"], "TH")
        self.assertEqual(out["item"]["place"]["name"], "Ko Chang")

    def test_with_a_country_the_island_wins_over_a_resort_named_after_it(self):
        out = self.call(
            "plan_stay", place="Koh Chang, Thailand", start="2028-02-05", end="2028-02-12"
        )
        self.assertEqual(out["item"]["place"]["name"], "Ko Chang")

    def test_a_match_far_from_the_stays_around_it_is_flagged(self):
        bangkok = make_place("Bangkok", 13.75, 100.5, "TH")
        make_stay(self.mina.person, bangkok, date(2028, 2, 1), date(2028, 2, 5))
        with mock.patch.dict(ANSWERS, {"ko chang": [], "koh chang": ANSWERS["koh chang"][:1]}):
            out = self.call(
                "plan_stay", place="Koh Chang", start="2028-02-05", end="2028-02-12", dry_run=True
            )
        self.assertEqual(out["item"]["place"]["country"], "SE")
        self.assertIn("km from the stays before and after", " ".join(out["place_check"][0]["why"]))

    def test_a_name_given_with_coordinates_is_kept(self):
        out = self.call(
            "plan_stay",
            place="Lonely Beach",
            lat=11.99,
            lng=102.29,
            start="2028-02-05",
            end="2028-02-12",
        )
        place = out["item"]["place"]
        self.assertEqual(place["name"], "Lonely Beach")
        self.assertEqual(place["country"], "TH")


class BookingTests(Base):
    """2. A changed booking is found again however its route is worded."""

    def flight(self, **more):
        base = {
            "kind": "flight",
            "reference": "TESTAB",
            "origin": "Lisbon (LIS)",
            "destination": "Montreal (YUL)",
            "starts_at": "2028-05-02T10:00",
            "start_tz": "Europe/Lisbon",
        }
        return self.call("add_booking", **(base | more))

    def test_a_route_given_as_codes_updates_the_one_given_as_names(self):
        first = self.flight()
        again = self.flight(origin="LIS", destination="YUL", starts_at="2028-05-03T11:30")
        self.assertEqual(again["id"], first["id"])
        self.assertTrue(again["matched_existing"])
        self.assertEqual(Booking.objects.count(), 1)

    def test_a_reference_with_a_hash_is_the_same_reference(self):
        first = self.flight()
        again = self.flight(reference="#TESTAB", starts_at="2028-05-03T11:30")
        self.assertEqual(again["id"], first["id"])
        self.assertEqual(Booking.objects.count(), 1)

    def test_the_way_back_on_the_same_reference_is_another_booking(self):
        self.flight()
        back = self.flight(origin="YUL", destination="LIS", starts_at="2028-05-20T19:00")
        self.assertFalse(back["matched_existing"])
        self.assertEqual(Booking.objects.count(), 2)

    def test_a_connection_on_the_same_reference_is_another_booking(self):
        self.flight()
        self.flight(origin="YUL", destination="Toronto (YYZ)", starts_at="2028-05-02T16:00")
        self.assertEqual(Booking.objects.count(), 2)

    def test_a_route_that_cant_be_told_apart_is_asked_about(self):
        # A city name against an airport code: it may be the same flight or not.
        self.flight(origin="Lisbon", destination="Montreal")
        out = self.flight(origin="LIS", destination="YUL", starts_at="2028-05-03T11:30")
        self.assertIn("can't be told apart", str(out))
        self.assertEqual(Booking.objects.count(), 1)

    def test_an_id_that_was_updated_says_it_matched(self):
        first = self.flight()
        out = self.call("add_booking", id=first["id"], seat="14C")
        self.assertTrue(out["matched_existing"])


class UnknownFieldTests(Base):
    """4. A field the tool doesn't take is named, and nothing is saved."""

    def test_add_booking_names_them(self):
        out = self.call(
            "add_booking",
            kind="flight",
            starts_at="2028-05-02T10:00",
            start_tz="Europe/Lisbon",
            travellers=["Oto"],
            nonsense_field=1,
        )
        self.assertIn("travellers", out["error"])
        self.assertIn("traveller_ids", out["fields"]["travellers"][0])
        self.assertIn("nonsense_field", out["fields"])
        self.assertFalse(Booking.objects.exists())

    def test_create_drafts_names_them_inside_an_item(self):
        out = self.call(
            "create_drafts",
            items=[{"kind": "stay", "place": "Hanoi", "start": "2028-11-01", "passengers": 2}],
        )
        self.assertIn("passengers", " ".join(out["fields"]))
        self.assertFalse(Draft.objects.exists())

    def test_a_near_miss_is_pointed_at_the_right_name(self):
        out = self.call("update_my_details", nationality="PT")
        self.assertIn("nationalities", out["fields"]["nationality"][0])


class PlanTests(Base):
    """5 and 12. Every place of an idea becomes a stay, and the ids come back."""

    def idea(self, **more):
        base = {"title": "Old capitals", "places": ["Hanoi", "Siem Reap", "Luang Prabang"]}
        return self.call("save_adventure", **(base | more))["adventure"]

    def test_each_place_gets_a_stay_in_order(self):
        out = self.call(
            "plan_adventure", id=self.idea()["id"], start="2028-11-01", end="2028-11-18"
        )
        stays = out["stays"]
        self.assertEqual(
            [s["place"] for s in stays], ["Hanoi, VN", "Siem Reap, KH", "Luang Prabang, LA"]
        )
        self.assertEqual(sum(s["nights"] for s in stays), 17)
        self.assertEqual(stays[0]["start"], "2028-11-01")
        self.assertEqual(stays[-1]["end"], "2028-11-18")
        for a, b in zip(stays, stays[1:], strict=False):
            self.assertEqual(a["end"], b["start"])
        self.assertTrue(all(Stay.objects.filter(pk=s["id"]).exists() for s in stays))

    def test_the_trip_id_works_in_get_trip_and_delete_trip(self):
        out = self.call(
            "plan_adventure", id=self.idea()["id"], start="2028-11-01", end="2028-11-18"
        )
        trip = out["trip"]
        self.assertEqual(trip["id"], Trip.objects.get().pk)
        self.assertTrue(trip["code"])
        self.assertNotIn("error", self.call("get_trip", id=trip["id"]))
        self.assertNotIn("error", self.call("delete_trip", id=trip["id"], dry_run=True))

    def test_more_places_than_nights_is_refused(self):
        out = self.call(
            "plan_adventure", id=self.idea()["id"], start="2028-11-01", end="2028-11-02"
        )
        self.assertIn("error", out)
        self.assertFalse(Stay.objects.exists())

    def test_a_region_only_idea_says_what_to_add(self):
        idea = self.call("save_adventure", title="Slow south", region="Patagonia")["adventure"]
        out = self.call("plan_adventure", id=idea["id"], start="2028-11-01", end="2028-11-18")
        self.assertIn("place", str(out).lower())
        self.assertFalse(Stay.objects.exists())

    def test_a_planned_idea_gets_no_more_suggested_dates(self):
        idea = self.idea(days=10)
        self.call("plan_adventure", id=idea["id"], start="2028-11-01", end="2028-11-18")
        row = next(a for a in self.call("list_bucket_list")["yours"] if a["id"] == idea["id"])
        self.assertEqual(row["fits_your_plans"], [])


class AreaTests(Base):
    """8. A mountain range or a desert is kept as the region, not pinned."""

    def test_the_alps_is_a_region(self):
        out = self.call("save_adventure", title="Hut to hut", place="the Alps")
        self.assertEqual(out["adventure"]["region"], "the Alps")
        self.assertFalse(out["adventure"]["places"])
        self.assertEqual(out["place_check"][0]["saved_as"], "region")

    def test_the_sahara_is_a_region(self):
        out = self.call("save_adventure", title="Dunes", place="the Sahara")
        self.assertEqual(out["adventure"]["region"], "the Sahara")
        self.assertIsNone(Adventure.objects.get().place)

    def test_a_town_is_still_a_place(self):
        out = self.call("save_adventure", title="Pho", place="Hanoi")
        self.assertEqual(out["adventure"]["places"], ["Hanoi, VN"])

    def test_a_repeated_title_is_pointed_out(self):
        self.call("save_adventure", title="Pho", place="Hanoi")
        out = self.call("save_adventure", title="pho", place="Hanoi")
        self.assertIn("already called", out["warnings"][0])


class PreviewTests(Base):
    """9. A preview runs the same checks and gives the same changes."""

    def test_follow_someone_refuses_what_is_neither_a_name_nor_an_address(self):
        for dry in (True, False):
            out = self.call("follow_someone", who="not an email!", dry_run=dry)
            self.assertIn("error", out, dry)

    def test_an_unknown_nationality_is_refused_both_ways(self):
        for dry in (True, False):
            out = self.call("update_my_details", nationalities=["ZZ"], dry_run=dry)
            self.assertIn("error", out, dry)
        self.assertEqual(self.mina.profile.nationalities, "")

    def test_details_changes_are_listed_both_ways(self):
        dry = self.call("update_my_details", nationalities=["PT"], dry_run=True)
        self.assertEqual(
            dry["changes"],
            {
                "nationalities": [[], ["PT"]],
                "passports": [[], [{"country": "PT", "expires": None}]],
            },
        )
        self.mina.profile.refresh_from_db()
        self.assertEqual(self.mina.profile.nationalities, "")
        real = self.call("update_my_details", nationalities=["PT"])
        self.assertEqual(real["changes"], dry["changes"])

    def test_removing_a_country_a_city_keeps_says_so(self):
        self.call("add_visited", countries=["France"], cities=["Lyon"])
        before = self.call("get_travel_history")["numbers"]["countries"]
        dry = self.call("remove_visited", country="France", dry_run=True)
        real = self.call("remove_visited", country="France")
        self.assertIn("still counted", real["note"])
        self.assertEqual(dry["note"], real["note"])
        self.assertEqual(real["numbers"]["countries"], before)
        self.assertFalse(VisitedCountry.objects.filter(user=self.mina).exists())

    def test_a_booking_draft_with_bad_legs_says_so_when_made(self):
        out = self.call(
            "create_drafts",
            items=[
                {
                    "kind": "booking",
                    "booking_kind": "other",
                    "title": "Van and ferry",
                    "starts_at": "2028-02-05T08:30",
                    "start_tz": "Asia/Bangkok",
                    "legs": [{"kind": "transfer"}],
                }
            ],
        )
        self.assertIn("legs", out["drafts"][0]["problems"])
        self.assertIn("can't be saved", out["note"])


class EventTests(Base):
    """10. An event dated outside the stay it is attached to is flagged."""

    def test_an_event_three_months_after_its_stay(self):
        stay = make_stay(
            self.mina.person,
            make_place("Hanoi", 21.03, 105.85, "VN"),
            date(2028, 3, 1),
            date(2028, 3, 8),
        )
        out = self.call("add_event", title="Cooking class", start="2028-06-10", stay_id=stay.pk)
        self.assertEqual(out["warnings"][0]["kind"], "outside_stay")
        self.assertTrue(Event.objects.exists())

    def test_an_event_inside_its_stay_has_no_warning(self):
        stay = make_stay(
            self.mina.person,
            make_place("Hanoi", 21.03, 105.85, "VN"),
            date(2028, 3, 1),
            date(2028, 3, 8),
        )
        out = self.call("add_event", title="Cooking class", start="2028-03-04", stay_id=stay.pk)
        self.assertFalse(out.get("warnings"))


class TodoTests(Base):
    """11. The to-do list says how far ahead it looks and what is beyond."""

    def test_later_stays_are_counted(self):
        today = timezone.localdate()
        hanoi = make_place("Hanoi", 21.03, 105.85, "VN")
        make_stay(self.mina.person, hanoi, today + timedelta(days=20), today + timedelta(days=25))
        make_stay(self.mina.person, hanoi, today + timedelta(days=500), today + timedelta(days=505))
        out = self.call("list_todo")
        self.assertEqual(len(out["upcoming_stays"]), 1)
        self.assertEqual(out["later_stays"]["count"], 1)
        self.assertIn("get_overview", out["later_stays"]["note"])
        self.assertTrue(out["covers_until"])


class PageTests(Base):
    """6 and 7. A joint stay reaches the map marked as one stay, and the
    Drafts page shows what a draft will save."""

    def test_the_companions_copy_of_a_joint_stay_points_at_the_stay(self):
        stay = make_stay(
            self.mina.person,
            make_place("Hanoi", 21.03, 105.85, "VN"),
            date(2028, 3, 1),
            date(2028, 3, 8),
        )
        stay.companions.add(self.oto)
        rows = services.feed(self.mina, Stay.objects.all(), Event.objects.none(), joint=True)
        mine = [r for r in rows["stays"] if r["id"] == stay.pk]
        copies = [r for r in rows["stays"] if r.get("joint_of") == stay.pk]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["companions"], [{"id": self.oto.pk, "name": "Oto"}])
        self.assertEqual([r["person"] for r in copies], [self.oto.pk])

    def test_the_drafts_page_shows_what_a_booking_draft_will_save(self):
        self.call(
            "create_drafts",
            source="Email from the airline",
            items=[
                {
                    "kind": "booking",
                    "booking_kind": "flight",
                    "reference": "TESTAB",
                    "origin": "Lisbon (LIS)",
                    "destination": "Montreal (YUL)",
                    "starts_at": "2028-02-05T12:00",
                    "start_tz": "Europe/Lisbon",
                    "cost": "420.50",
                    "currency": "EUR",
                    "traveller_ids": [self.mina.person.pk, self.oto.pk],
                    "cancel_by": "2028-01-20T23:59",
                    "legs": [
                        {
                            "kind": "flight",
                            "origin": "LIS",
                            "destination": "YUL",
                            "departs": "12:00",
                        }
                    ],
                }
            ],
        )
        self.client.force_login(self.mina)
        row = pages.props(self.client, reverse("travel:drafts"))["drafts"][0]
        self.assertIn("5 Feb 2028", row["when"])
        self.assertNotIn("T12:00", row["when"])
        details = {d["label"]: d["value"] for d in row["details"]}
        self.assertEqual(details["Travellers"], "mina, Oto")
        self.assertEqual(details["Cost"], "420.50 EUR")
        self.assertIn("LIS → YUL", details["Leg 1"])
        self.assertIn("20 Jan 2028", details["Cancel by"])
        self.assertIsNone(row["match"])

    def test_the_drafts_page_shows_a_doubtful_place(self):
        bangkok = make_place("Bangkok", 13.75, 100.5, "TH")
        make_stay(self.mina.person, bangkok, date(2028, 2, 1), date(2028, 2, 5))
        with mock.patch.dict(ANSWERS, {"ko chang": [], "koh chang": ANSWERS["koh chang"][:1]}):
            self.call(
                "create_drafts",
                items=[
                    {
                        "kind": "stay",
                        "place": "Koh Chang",
                        "start": "2028-02-05",
                        "end": "2028-02-12",
                    }
                ],
            )
        self.client.force_login(self.mina)
        row = pages.props(self.client, reverse("travel:drafts"))["drafts"][0]
        self.assertIn("km from the stays", row["warnings"][0])
        self.assertIn("5", row["when"])
        self.assertNotIn("2028-02-05", row["when"])

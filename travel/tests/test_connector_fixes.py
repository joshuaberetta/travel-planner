"""Fixes from a full test of the connector: a place name is matched with care
(and says when it is unsure), a booking is found again by its reference and
route, travellers and legs are kept, a travel day reads as one journey, and
companions count as being on a joint stay."""

from datetime import UTC, date, datetime, timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from travel import dashboard, findings, geocoding, journeys, mcp, plan_checks, seasons
from travel.models import Booking, Draft, Event, Trip
from travel.models_history import VisitedCountry

from .factories import follow, make_contact, make_place, make_stay, make_user


def feature(name, lat, lng, code, value="city", key="place", osm=1, country=""):
    return {
        "geometry": {"coordinates": [lng, lat]},
        "properties": {
            "name": name,
            "countrycode": code,
            "country": country or code,
            "osm_key": key,
            "osm_value": value,
            "osm_type": "N",
            "osm_id": osm,
        },
    }


# What the public geocoder answers for these names: the wrong one first.
ANSWERS = {
    "merida": [
        feature("Mérida", 38.92, -6.34, "ES", osm=1),
        feature("Mérida", 20.97, -89.62, "MX", osm=2),
        feature("Mérida", 8.59, -71.14, "VE", osm=3),
    ],
    "koh chang": [
        feature("Kohchang", 59.3, 18.1, "SE", value="islet", key="place", osm=4),
        feature("Ko Chang", 12.05, 102.33, "TH", value="island", osm=5),
    ],
    "bhumiyama beach resort": [
        feature("Sunny Beach Resort", 42.69, 27.71, "BG", value="hotel", key="tourism", osm=6)
    ],
    "tbilisi": [feature("Tbilisi", 41.71, 44.82, "GE", osm=7)],
}


def answer(query, limit=6, near=None):
    name = geocoding.plain(query.split(",")[0])
    return [r for r in map(geocoding._from_photon_feature, ANSWERS.get(name, [])) if r]


class Base(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.ka = make_contact(self.jody, "Ka")
        patcher = mock.patch("travel.geocoding.search_remote", side_effect=answer)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, tool, /, scopes=("read", "write", "budget"), **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            self.jody,
            set(scopes),
        )
        if "error" in reply:
            return reply["error"]
        result = reply["result"]
        if result.get("isError"):
            return {"error": result["content"][0]["text"]}
        return result["structuredContent"]


class PlaceTests(Base):
    def test_a_name_in_several_countries_comes_with_a_warning(self):
        out = self.call(
            "plan_stay", place="Mérida", start="2027-03-01", end="2027-03-05", dry_run=True
        )
        check = out["place_check"][0]
        self.assertEqual(check["asked"], "Mérida")
        self.assertIn("Mexico", " ".join(check["why"]))
        self.assertTrue(check["others"])

    def test_country_decides(self):
        out = self.call(
            "plan_stay", place="Mérida", country="MX", start="2027-03-01", end="2027-03-05"
        )
        self.assertEqual(out["item"]["place"]["country"], "MX")
        self.assertNotIn("place_check", out)
        named = self.call("plan_stay", place="Mérida, Mexico", start="2027-04-01", end="2027-04-05")
        self.assertEqual(named["item"]["place"]["country"], "MX")

    def test_an_island_beats_an_islet_and_near_stays_decide(self):
        found = geocoding.find("Koh Chang")
        self.assertEqual(found.place.country, "TH")
        make_stay(
            self.jody.person,
            make_place("Cancún", 21.16, -86.85, "MX"),
            date(2027, 2, 20),
            date(2027, 3, 1),
        )
        out = self.call("plan_stay", place="Mérida", start="2027-03-01", end="2027-03-05")
        self.assertEqual(out["item"]["place"]["country"], "MX")

    def test_another_name_than_asked_is_flagged(self):
        out = self.call(
            "plan_stay",
            place="Bhumiyama Beach Resort",
            start="2027-03-01",
            end="2027-03-05",
            dry_run=True,
        )
        why = " ".join(out["place_check"][0]["why"])
        self.assertIn("Sunny Beach Resort", why)
        self.assertIn("venue", why)

    def test_coordinates_place_it_and_a_wrong_country_finds_nothing(self):
        out = self.call(
            "plan_stay",
            place="Bhumiyama Beach Resort",
            country="TH",
            lat=12.06,
            lng=102.29,
            start="2027-03-01",
            end="2027-03-05",
        )
        place = out["item"]["place"]
        self.assertEqual((place["country"], round(place["lat"], 2)), ("TH", 12.06))
        gone = self.call(
            "plan_stay", place="Tbilisi", country="FR", start="2027-05-01", end="2027-05-02"
        )
        self.assertIn("Couldn't find", gone["error"])

    def test_a_saved_place_is_found_without_its_accent(self):
        make_place("Montréal", 45.5, -73.57, "CA")
        self.assertEqual(geocoding.find("Montreal").place.country, "CA")


TRAVEL_DAY = [
    {
        "kind": "booking",
        "booking_kind": "transfer",
        "title": "Van and ferry",
        "reference": "KC-551",
        "origin": "Koh Chang",
        "destination": "Bangkok Suvarnabhumi",
        "starts_at": "2026-12-29T08:30",
        "start_tz": "Asia/Bangkok",
        "ends_at": "2026-12-29T16:00",
        "legs": [
            {"kind": "transfer", "origin": "Koh Chang", "destination": "Ao Sapparot pier"},
            {"kind": "ferry", "origin": "Ao Sapparot pier", "destination": "Bangkok Suvarnabhumi"},
        ],
        "cost": 1800,
        "currency": "THB",
        "cancel_by": "2026-12-28T08:30",
        "refund": 900,
    },
    {
        "kind": "booking",
        "booking_kind": "flight",
        "title": "FD3437",
        "reference": "QX7PLM",
        "origin": "Bangkok Suvarnabhumi",
        "destination": "Chiang Mai",
        "starts_at": "2026-12-29T21:25",
        "start_tz": "Asia/Bangkok",
        "ends_at": "2026-12-29T22:45",
    },
]


class JourneyTests(Base):
    def setUp(self):
        super().setUp()
        self.trip = Trip.objects.create(owner=self.jody, title="Thailand")
        self.items = [
            {**item, "trip_id": self.trip.pk, "companion_ids": [self.ka.pk]} for item in TRAVEL_DAY
        ]

    def bring_in(self, items=None, ref="mail-1"):
        out = self.call(
            "create_drafts", items=items or self.items, source="Email", external_ref=ref
        )
        for draft in out["drafts"]:
            if draft["id"]:
                saved = self.call("confirm_draft", id=draft["id"])
                self.assertNotIn("error", saved, saved)
        return out

    def test_one_travel_day_three_legs_two_travellers_and_the_wait(self):
        out = self.bring_in()
        self.assertEqual([d["problems"] for d in out["drafts"]], [{}, {}])
        self.assertEqual(Booking.objects.count(), 2)
        (day,) = self.call("get_trip", id=self.trip.pk)["travel_days"]
        self.assertEqual((day["legs"], day["travellers"]), (3, 2))
        (wait,) = [p for p in day["parts"] if p["type"] == "wait"]
        self.assertEqual(wait["minutes"], 325)
        self.assertEqual(wait["text"], "5 h 25 min wait in Bangkok Suvarnabhumi")
        self.assertEqual(day["warnings"], [])
        ferry = Booking.objects.get(reference="KC-551")
        self.assertEqual(sorted(p.name for p in ferry.people.all()), ["Ka", "jody"])
        self.assertEqual(ferry.kind, "transfer")

    def test_the_same_emails_again_change_nothing(self):
        self.bring_in()
        again = self.call("create_drafts", items=self.items, source="Email", external_ref="mail-1")
        self.assertEqual([d["status"] for d in again["drafts"]], ["up_to_date", "up_to_date"])
        self.assertEqual(Draft.objects.filter(status="pending").count(), 0)
        self.assertEqual(Booking.objects.count(), 2)

    def test_a_new_flight_time_updates_the_same_flight(self):
        self.bring_in()
        later = [{**self.items[1], "starts_at": "2026-12-29T22:10", "ends_at": "2026-12-29T23:30"}]
        out = self.bring_in(later, ref="mail-2")
        match = out["drafts"][0]["match"]
        self.assertEqual(match["reason"], "reference_route")
        self.assertEqual(sorted(match["would_change"]), ["ends_at", "starts_at"])
        self.assertEqual(Booking.objects.count(), 2)
        flight = Booking.objects.get(reference="QX7PLM")
        self.assertEqual(f"{flight.local_start:%H:%M}", "22:10")
        direct = self.call(
            "add_booking",
            kind="flight",
            reference="QX7PLM",
            origin="Bangkok Suvarnabhumi",
            destination="Chiang Mai",
            starts_at="2026-12-29T20:00",
            start_tz="Asia/Bangkok",
            dry_run=True,
        )
        self.assertEqual((direct["action"], direct["matched_existing"]), ("update", True))

    def test_another_leg_on_the_same_reference_is_its_own_booking(self):
        self.bring_in()
        back = self.call(
            "add_booking",
            kind="flight",
            reference="QX7PLM",
            origin="Chiang Mai",
            destination="Bangkok Suvarnabhumi",
            starts_at="2027-01-05T09:00",
            start_tz="Asia/Bangkok",
        )
        self.assertEqual(back["action"], "create")
        self.assertEqual(Booking.objects.count(), 3)

    def test_overlapping_and_tight_bookings_warn(self):
        self.bring_in()
        out = self.call(
            "add_booking",
            kind="flight",
            title="Other flight",
            origin="Bangkok",
            destination="Phuket",
            starts_at="2026-12-29T22:00",
            start_tz="Asia/Bangkok",
            ends_at="2026-12-29T23:20",
            dry_run=True,
        )
        self.assertTrue(any("has not ended" in w for w in out["warnings"]))
        tight = self.call(
            "add_booking",
            kind="train",
            title="Airport train",
            origin="Chiang Mai airport",
            destination="Old town",
            starts_at="2026-12-29T22:50",
            start_tz="Asia/Bangkok",
            dry_run=True,
        )
        self.assertTrue(any(w.startswith("Only 5 min") for w in tight["warnings"]))

    def test_amounts_are_checked(self):
        bad = self.call(
            "add_booking",
            kind="bus",
            starts_at="2027-01-02T10:00",
            start_tz="Asia/Bangkok",
            cost=-5,
            currency="ZZZ",
            dry_run=True,
        )
        self.assertIn("cost", bad["error"])
        self.assertIn("currency", bad["error"])

    def test_the_trip_page_and_the_dashboard(self):
        self.bring_in()
        self.client.force_login(self.jody)
        page = self.client.get(
            reverse("travel:trip_detail", args=[self.trip.code]), headers={"X-Page": "1"}
        )
        props = page.json()["props"]
        (day,) = props["travel_alone"]
        self.assertEqual(day["legs_label"], "3 legs")
        self.assertEqual(day["travellers_label"], "2 travellers")
        with mock.patch(
            "django.utils.timezone.now",
            return_value=datetime(2026, 12, 24, tzinfo=UTC),
        ):
            kinds = {a.kind: a for a in dashboard.actions(self.jody)}
        self.assertIn("cancel", kinds)
        self.assertEqual(kinds["cancel"].amount, "900.00 THB")

    def test_a_ticket_file_is_the_owners_alone(self):
        self.bring_in()
        booking = Booking.objects.get(reference="QX7PLM")
        address = reverse("travel:booking_ticket", args=[booking.code])
        self.client.force_login(self.jody)
        fake = SimpleUploadedFile("ticket.pdf", b"<html>not a pdf</html>")
        self.client.post(address, {"ticket": fake})
        self.assertFalse(booking.files.exists())
        real = SimpleUploadedFile("e-ticket.pdf", b"%PDF-1.7 the ticket")
        self.client.post(address, {"ticket": real})
        [row] = booking.files.all()
        self.assertEqual(row.name, "e-ticket.pdf")
        # The address of the one ticket a booking could have leads there.
        got = self.client.get(address, follow=True)
        self.assertEqual(got["Content-Type"], "application/pdf")
        self.client.force_login(make_user("other"))
        self.assertEqual(self.client.get(address).status_code, 404)
        own = reverse("travel:booking_file", args=[row.pk])
        self.assertEqual(self.client.get(own).status_code, 404)

    def test_wait_lengths(self):
        self.assertEqual(journeys.length(timedelta(minutes=325)), "5 h 25 min")
        self.assertEqual(journeys.length(timedelta(minutes=120)), "2 h")


class TogetherTests(Base):
    def test_a_companion_is_where_the_joint_stay_is(self):
        stay = make_stay(
            self.jody.person,
            make_place("Tbilisi", 41.7, 44.8, "GE"),
            date(2027, 4, 16),
            date(2027, 9, 19),
        )
        stay.companions.add(self.ka)
        out = self.call("where_is", person_id=self.ka.pk, date="2027-05-01")
        self.assertEqual(out["stays"][0]["with"]["name"], "jody")
        me = self.call("where_is", date="2027-05-01")
        self.assertEqual(me["person"]["name"], "jody")
        # Entered for her as well: a duplicate now, not two separate plans.
        make_stay(
            self.ka, make_place("Tbilisi", 41.7, 44.8, "GE"), date(2027, 4, 16), date(2027, 9, 19)
        )
        self.assertTrue(plan_checks.issues(self.ka))
        self.client.force_login(self.jody)
        feed = self.client.get(reverse("travel:timeline"), headers={"X-Page": "1"}).json()["props"][
            "feed"
        ]
        self.assertEqual(sum(1 for s in feed["stays"] if s["person"] == self.ka.pk), 1)

    def test_a_joint_stay_shows_on_both_lines(self):
        stay = make_stay(
            self.jody.person,
            make_place("Tbilisi", 41.7, 44.8, "GE"),
            date(2027, 4, 16),
            date(2027, 9, 19),
        )
        stay.companions.add(self.ka)
        self.client.force_login(self.jody)
        feed = self.client.get(reverse("travel:timeline"), headers={"X-Page": "1"}).json()["props"][
            "feed"
        ]
        (hers,) = [s for s in feed["stays"] if s["person"] == self.ka.pk]
        self.assertEqual((hers["joint_of"], hers["editable"]), (stay.pk, False))
        overview = self.call("get_overview", start="2027-04-01", end="2027-10-01")
        self.assertEqual(overview["stays"][0]["companions"][0]["name"], "Ka")


class OverviewTests(Base):
    def test_each_row_says_whose_it_is(self):
        maya = make_user("maya")
        follow(self.jody, maya, "details")
        place = make_place("Porto", 41.15, -8.61, "PT")
        days = (date(2027, 1, 11), date(2027, 1, 15))
        own = make_stay(self.jody.person, place, *days)
        theirs = make_stay(maya.person, place, *days, visibility="friends")
        Event.objects.create(
            person=maya.person, stay=theirs, title="Dinner", start_date=days[0], end_date=days[0]
        )
        said = self.call("get_overview")
        rows = {r["id"]: (r["mine"], r["whose"]) for r in said["stays"]}
        self.assertEqual(rows[own.pk], (True, self.jody.person.name))
        self.assertEqual(rows[theirs.pk], (False, maya.person.name))
        (event,) = said["events"]
        self.assertEqual((event["mine"], event["whose"]), (False, maya.person.name))

    def test_open_to_dos_come_with_their_address(self):
        kept = findings.save_own(self.jody, title="Book the train")
        done = findings.save_own(self.jody, title="Buy a map")
        done.state = done.State.DONE
        done.save()
        findings.save_own(make_user("maya"), title="Not theirs")
        (row,) = self.call("get_overview")["to_do"]["items"]
        self.assertEqual(row["title"], "Book the train")
        self.assertTrue(row["url"].endswith(f"/todo/{kept.code}/"))


class HistoryAndSearchTests(Base):
    def test_lived_is_not_lowered_and_merged_names_are_said(self):
        first = self.call("add_visited", countries=["USA", "America", "England"], status="lived")
        self.assertEqual(first["countries"], ["England", "United States"])
        self.assertEqual(first["counted_as"], {"United States": ["America", "USA"]})
        again = self.call("add_visited", countries=["United States"], status="visited")
        self.assertEqual(again["kept_as_lived"], ["United States"])
        self.assertEqual(VisitedCountry.objects.get(user=self.jody, country="US").status, "lived")
        whole = self.call("add_visited", countries=["UK"])
        self.assertIn("England", whole["error"])

    def test_the_uk_is_four_countries(self):
        VisitedCountry.objects.create(user=self.jody, country="GB", status="lived")
        self.assertEqual(self.call("get_travel_history")["numbers"]["countries"], 1)
        make_stay(
            self.jody.person,
            make_place("Edinburgh", 55.95, -3.19, "GB"),
            date(2024, 5, 1),
            date(2024, 5, 4),
        )
        make_stay(
            self.jody.person,
            make_place("London", 51.5, -0.12, "GB"),
            date(2024, 5, 4),
            date(2024, 5, 9),
        )
        out = self.call("get_travel_history")
        self.assertEqual(out["numbers"]["countries"], 2)
        self.assertEqual([c["country"] for c in out["countries"]], ["England", "Scotland"])
        self.call("add_visited", countries=["Wales"])
        self.assertFalse(VisitedCountry.objects.filter(user=self.jody, country="GB").exists())

    def test_a_trip_inside_a_long_base_is_no_gap(self):
        today = date(2027, 4, 1)
        base = make_place("Tbilisi", 41.7, 44.8, "GE")
        make_stay(self.jody.person, base, date(2027, 4, 16), date(2027, 9, 19))
        make_stay(
            self.jody.person,
            make_place("Baku", 40.4, 49.9, "AZ"),
            date(2027, 6, 20),
            date(2027, 6, 30),
        )
        make_stay(
            self.jody.person,
            make_place("Batumi", 41.6, 41.6, "GE"),
            date(2027, 7, 10),
            date(2027, 7, 18),
        )
        make_stay(
            self.jody.person,
            make_place("Oaxaca", 17.06, -96.72, "MX"),
            date(2027, 11, 1),
            date(2027, 11, 20),
        )
        (gap,) = seasons.gaps(self.jody, today)
        self.assertEqual(
            (gap["start"], gap["end"], gap["after"]), ("2027-09-19", "2027-11-01", "Tbilisi")
        )

    def test_search_by_country_name_accent_and_reference(self):
        make_stay(
            self.jody.person,
            make_place("Porto", 41.15, -8.61, "PT"),
            date(2027, 2, 1),
            date(2027, 2, 5),
            notes="Back in September",
        )
        make_stay(
            self.jody.person,
            make_place("Montreal", 45.5, -73.57, "CA"),
            date(2027, 9, 1),
            date(2027, 9, 5),
        )
        titles = lambda q: [r["title"] for r in self.call("search", query=q)["results"]]  # noqa: E731
        self.assertEqual(titles("Portugal"), ["Porto"])
        self.assertEqual(titles("PT"), ["Porto"])
        self.assertEqual(titles("Montréal"), ["Montreal"])
        self.call(
            "add_booking",
            kind="flight",
            provider="AirAsia",
            reference="QX7PLM",
            starts_at="2027-01-02T10:00",
            start_tz="Asia/Bangkok",
        )
        self.assertEqual(len(self.call("search", query="airasia")["bookings"]), 1)

    def test_an_expense_for_a_booking_takes_after_it(self):
        trip = Trip.objects.create(owner=self.jody, title="Thailand")
        b = self.call(
            "add_booking",
            kind="ferry",
            title="Ferry",
            starts_at="2027-01-02T10:00",
            start_tz="Asia/Bangkok",
            cost=600,
            currency="THB",
            trip_id=trip.pk,
        )
        e = self.call(
            "add_expense",
            description="Ferry, my half",
            actual=300,
            booking_id=b["id"],
            dry_run=True,
        )
        self.assertEqual(
            (e["item"]["date"], e["item"]["category"], e["item"]["trip_id"]),
            ("2027-01-02", "transport", trip.pk),
        )

    def test_dates_that_should_be_questioned(self):
        self.assertEqual(
            self.call("suggest_places", start="2027-05-10", end="2027-05-01")["code"], -32602
        )
        long = self.call(
            "plan_stay", place="Tbilisi", start="2027-01-01", end="2127-01-01", dry_run=True
        )
        self.assertIn("five years", long["error"])

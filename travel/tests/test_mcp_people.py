"""People, your own details and plan checks over the connector, plus the
readability fixes: full links, warnings on saving a duplicate."""

from datetime import date

from django.conf import settings
from django.test import TestCase

from travel import mcp, plan_checks
from travel.geocoding import _from_photon_feature
from travel.models import Person

from .factories import make_contact, make_place, make_stay, make_user

CH = "mcp:Claude"


class Base(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.cpt = make_place("Cape Town", -33.92, 18.42, "ZA")
        self.stellenbosch = make_place("Stellenbosch", -33.93, 18.86, "ZA")
        self.tbilisi = make_place("Tbilisi", 41.71, 44.79, "GE")
        self.yerevan = make_place("Yerevan", 40.18, 44.51, "AM")

    def call(self, tool, user=None, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            user or self.josh,
            {"read", "write"},
            CH,
        )
        result = reply.get("error") or reply["result"]
        self.assertNotIn("code", result, result)
        self.assertFalse(result.get("isError"), result)
        return result["structuredContent"]


class PlanCheckTests(Base):
    def stay(self, place, start, end, **kw):
        return make_stay(self.josh.person, place, date(2027, *start), date(2027, *end), **kw)

    def test_duplicate_clash_and_fine_cases(self):
        a = self.stay(self.cpt, (3, 8), (4, 15), title="Cape Town with Shantara")
        b = self.stay(self.stellenbosch, (3, 6), (4, 15), title="Cape Town")
        base = self.stay(self.tbilisi, (4, 16), (9, 19))
        self.stay(self.yerevan, (5, 21), (5, 23))  # weekend inside the base: fine
        self.stay(self.cpt, (4, 15), (4, 16))  # shares only a travel day with a
        clash = self.stay(self.yerevan, (9, 10), (9, 25))  # runs past the base's end
        issues = plan_checks.issues(self.josh.person)
        kinds = {(i["kind"], tuple(sorted(s["id"] for s in i["stays"]))) for i in issues}
        self.assertEqual(
            kinds,
            {
                ("possible_duplicate", tuple(sorted((a.pk, b.pk)))),
                ("clash", tuple(sorted((base.pk, clash.pk)))),
            },
        )

    def test_country_level_place_matches_its_country(self):
        georgia = make_place("Georgia", 42.0, 43.5, "GE")
        georgia.city = ""
        georgia.save()
        self.stay(georgia, (5, 1), (5, 10))
        self.stay(self.tbilisi, (5, 3), (5, 6))
        [issue] = plan_checks.issues(self.josh.person)
        self.assertEqual(issue["kind"], "possible_duplicate")

    def test_check_plan_tool_and_warnings_on_save(self):
        existing = self.stay(self.cpt, (3, 8), (4, 15))
        result = self.call(
            "plan_stay", place="Cape Town", start="2027-03-06", end="2027-04-15", dry_run=True
        )
        [warning] = result["warnings"]
        self.assertEqual(warning["kind"], "possible_duplicate")
        self.assertIn(existing.pk, [s["id"] for s in warning["stays"]])
        self.assertEqual(self.call("check_plan")["issues"], [])  # dry run saved nothing
        self.call("plan_stay", place="Cape Town", start="2027-03-06", end="2027-04-15")
        [issue] = self.call("check_plan")["issues"]
        self.assertEqual(issue["person"]["name"], self.josh.person.name)

    def test_no_warning_for_a_stay_alone(self):
        result = self.call("plan_stay", place="Tbilisi", start="2027-05-01", end="2027-05-05")
        self.assertEqual(result["warnings"], [])


class PeopleTests(Base):
    def test_add_contact_then_travel_together(self):
        preview = self.call("add_contact", name="Shantara", dry_run=True)
        self.assertIsNone(preview["person"]["id"])
        self.assertFalse(Person.objects.filter(name="Shantara").exists())
        added = self.call("add_contact", name="Shantara", notes="Partner")["person"]
        again = self.call("add_contact", name="shantara")
        self.assertEqual((again["action"], again["person"]["id"]), ("unchanged", added["id"]))
        people = {p["name"]: p for p in self.call("list_people")["people"]}
        self.assertEqual(people["Shantara"]["kind"], "contact")
        self.assertEqual(people[self.josh.person.name]["kind"], "you")
        stay = self.call(
            "plan_stay",
            place="Cape Town",
            start="2027-03-08",
            end="2027-04-15",
            companion_ids=[added["id"]],
        )
        detail = self.call("get_item", id=stay["id"])
        self.assertEqual(detail["companions"], [{"id": added["id"], "name": "Shantara"}])

    def test_contacts_of_others_are_not_listed(self):
        make_contact(make_user("eve"), "Secret")
        names = [p["name"] for p in self.call("list_people")["people"]]
        self.assertNotIn("Secret", names)

    def test_update_my_details(self):
        result = self.call(
            "update_my_details",
            name="Josh Beretta",
            nationalities=["za", "GB"],
            passport_expiry="2031-05-01",
        )
        self.assertEqual(result["details"]["nationalities"], ["ZA", "GB"])
        self.assertEqual(result["changes"]["name"], ["josh", "Josh Beretta"])
        self.josh.refresh_from_db()
        self.assertEqual(self.josh.person.name, "Josh Beretta")
        self.assertEqual(self.josh.profile.passport_expiry, date(2031, 5, 1))
        details = self.call("get_my_details")["details"]
        self.assertEqual(details["passport_expiry"], "2031-05-01")
        dry = self.call("update_my_details", home_airports="CPT", dry_run=True)
        self.assertEqual(dry["details"]["home_airports"], "CPT")
        self.josh.profile.refresh_from_db()
        self.assertEqual(self.josh.profile.home_airports, "")

    def test_bad_nationality_is_a_tool_error(self):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "update_my_details", "arguments": {"nationalities": ["ZAF"]}},
            },
            self.josh,
            {"read", "write"},
            CH,
        )
        self.assertTrue(reply["result"]["isError"])


class ReadabilityTests(Base):
    def test_urls_are_absolute(self):
        stay = make_stay(self.josh.person, self.cpt)
        item = self.call("get_item", id=stay.pk)
        self.assertEqual(item["url"], f"{settings.SITE_URL}/stays/{stay.code}/")
        overview = self.call("get_overview")
        self.assertTrue(overview["stays"][0]["url"].startswith(settings.SITE_URL + "/"))

    def test_settlement_result_keeps_its_own_name_as_city(self):
        feature = {
            "geometry": {"coordinates": [38.76, 9.03]},
            "properties": {
                "name": "Addis Ababa",
                "city": "Arada",
                "osm_key": "place",
                "osm_value": "city",
                "countrycode": "et",
            },
        }
        self.assertEqual(_from_photon_feature(feature).city, "Addis Ababa")
        feature["properties"].update(name="Bole International Airport", osm_key="aeroway")
        self.assertEqual(_from_photon_feature(feature).city, "Arada")

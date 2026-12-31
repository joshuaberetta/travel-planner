"""Coming visits against passports, visas held and each country's rules. The
test clock is 25 Dec 2026. Every name, place, rule and visa here is made up."""

from datetime import timedelta
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from travel import agent, held_visas, visa, visa_checks, visa_rules
from travel.models_visas import VisaRules

from . import pages
from .factories import share
from .test_held_visas import Base as Held
from .test_held_visas import d

WHO = [{"title": "Made-up ministry", "url": "https://visas.example.org/rules"}]
TODAY = d("2026-12-25")


class Base(Held):
    def rule(self, to, passport, kind="embassy", for_test=False, **more):
        item = {"destination": to, "passport": passport, "kind": kind, "sources": WHO, **more}
        return visa_rules.save(item, for_test)

    def trips(self, user=None):
        return visa_checks.trips(user or self.robin, TODAY)

    def only(self):
        (trip,) = self.trips()
        return trip


class AnswerTests(Base):
    def setUp(self):
        super().setUp()
        self.passports("AU")

    def test_nobody_looked_it_up_and_it_says_so(self):
        self.stay("TH", "2027-02-01", "2027-02-10")
        trip = self.only()
        self.assertEqual((trip.status, trip.reason), ("not_checked", "rule"))
        self.assertIn("Research", visa_checks.next_step(trip))

    def test_no_nationality(self):
        self.passports("")
        self.stay("TH", "2027-02-01", "2027-02-10")
        self.stay("TH", "2027-02-01", "2027-02-10", self.ana)
        self.rule("TH", "AU", "free", days=60)
        self.assertEqual([t.reason for t in self.trips()], ["nationality", "nationality"])

    def test_free_for_as_long_as_the_source_says(self):
        self.stay("TH", "2027-02-01", "2027-03-02")  # 30 days
        self.rule("TH", "AU", "free", days=30)
        self.assertEqual(self.only().status, "not_needed")
        self.rule("TH", "AU", "free", days=29)
        trip = self.only()
        self.assertEqual((trip.status, trip.by), ("needed", None))
        self.assertIn("1 Mar 2027", trip.says)
        self.rule("TH", "AU", "free")  # how long isn't said
        self.assertEqual((self.only().status, self.only().reason), ("not_checked", "days"))

    def test_two_passports_with_different_rules(self):
        self.passports("AU BR")
        self.stay("TH", "2027-02-01", "2027-02-10")
        self.rule("TH", "AU", "embassy", latest_days=30)
        trip = self.only()
        self.assertEqual((trip.status, trip.option.passport), ("needed", "AU"))
        self.assertIn("Brazil", " ".join(trip.lines))  # the other isn't looked up yet
        self.rule("TH", "BR", "free", days=30)
        trip = self.only()
        self.assertEqual((trip.status, trip.option.passport), ("not_needed", "BR"))
        # The easier one doesn't do for a stay longer than it allows.
        self.rule("TH", "BR", "free", days=5)
        self.rule("TH", "AU", "e_visa", days=60)
        self.assertEqual(self.only().option.passport, "AU")

    def test_when_to_apply(self):
        self.stay("TH", "2027-03-01", "2027-03-10")
        self.rule("TH", "AU", earliest_days=90, latest_days=30, processing_days=10)
        trip = self.only()
        self.assertEqual((trip.opens, trip.by), (d("2026-12-01"), d("2027-01-30")))
        # Only how long it takes is known: with a week to spare.
        self.rule("TH", "AU", processing_days=10)
        self.assertEqual(self.only().by, d("2027-02-12"))
        self.rule("TH", "AU")
        self.assertIsNone(self.only().by)
        self.assertTrue(visa_checks.row(self.robin, self.only(), TODAY)["no_date"])
        self.rule("TH", "AU", "on_arrival", latest_days=30)
        self.assertIsNone(self.only().by)

    def test_the_passport_has_to_last(self):
        self.stay("TH", "2027-03-01", "2027-03-10")
        self.rule("TH", "AU", "free", days=30, passport_days=180, passport_from="departure")
        self.assertIn("6 Sept 2027 or later", self.only().lines[0].replace("Sep ", "Sept "))
        self.robin.profile.passport_expiry = d("2027-08-01")
        self.robin.profile.save()
        self.assertIn("yours ends on 1 Aug 2027", self.only().lines[0])

    def test_home_ideas_and_own_countries(self):
        self.stay("TH", "2027-02-01", "2027-02-10", status="idea")
        self.assertEqual(self.trips(), [])
        self.stay("JP", "2027-03-01", "2027-03-10", status="tentative")
        self.assertTrue(self.only().tentative)
        self.passports("JP")
        self.assertEqual(self.only().status, "not_needed")

    def test_schengen_with_and_without_free_movement(self):
        self.stay("FR", "2026-11-01", "2026-12-20")  # 50 days
        self.stay("FR", "2027-01-10", "2027-02-28")  # 50 more
        self.rule("schengen", "AU", "free", days=90)
        trip = self.only()
        self.assertEqual(trip.status, "needed")
        self.assertIn("18 Feb 2027", trip.says)
        self.passports("IE")
        self.assertEqual(self.only().status, "not_needed")

    def test_a_typed_last_legal_day_beats_everything(self):
        stay = self.stay("TH", "2027-02-01", "2027-02-10")
        self.rule("TH", "AU", latest_days=30)
        visa.save_permit(self.robin, stay, self.robin.person, d("2027-02-10"))
        self.assertEqual((self.only().status, self.only().by), ("have", None))
        visa.save_permit(self.robin, stay, self.robin.person, d("2027-02-08"))
        self.assertEqual(self.only().status, "needed")


class HeldTests(Base):
    def setUp(self):
        super().setUp()
        self.passports("AU")
        self.rule("TH", "AU", latest_days=30)

    def test_it_has_to_cover_the_whole_visit(self):
        self.stay("TH", "2027-02-01", "2027-03-10")
        held = self.visa()
        self.assertEqual((self.only().status, self.only().by), ("have", None))
        for change, says in (
            ({"end": "2027-03-09"}, "ends on 9 Mar 2027, during"),
            ({"end": "2027-01-20"}, "ends on 20 Jan 2027, before"),
            ({"end": "2027-06-30", "start": "2027-02-02"}, "begins on 2 Feb 2027, after"),
            ({"start": "2027-01-01", "days": 30}, "allows 30 days a visit, and this one is 38"),
        ):
            self.visa(code=held.code, **change)
            trip = self.only()
            self.assertEqual(trip.status, "needed", change)
            self.assertIn(says, trip.lines[0])
            self.assertEqual(trip.by, d("2027-01-02"))

    def test_one_entry_and_two_planned_visits(self):
        self.stay("TH", "2027-02-01", "2027-02-10")
        self.stay("JP", "2027-02-11", "2027-02-20")
        self.stay("TH", "2027-02-21", "2027-02-28")
        held = self.visa(entries="single")
        here = [t for t in self.trips() if t.visit.country == "TH"]
        self.assertEqual([t.status for t in here], ["have", "needed"])
        self.assertIn("entries of the visa are used up", here[1].lines[0])
        self.visa(code=held.code, entries="double")
        here = [t for t in self.trips() if t.visit.country == "TH"]
        self.assertEqual([t.status for t in here], ["have", "have"])

    def test_an_entry_already_made_counts_and_a_visa_free_one_doesnt(self):
        self.stay("TH", "2026-12-01", "2026-12-10")
        self.stay("TH", "2027-02-01", "2027-02-10")
        self.visa(start="2026-11-01", entries="single")
        self.assertEqual(self.only().status, "needed")
        self.rule("TH", "AU", "free", days=8)  # neither visit is short enough
        self.assertEqual(self.only().status, "needed")
        self.rule("TH", "AU", "free", days=10)
        self.assertEqual(self.only().status, "not_needed")

    def test_a_visa_is_for_the_one_who_holds_it(self):
        self.passports("AU", self.ana)
        self.stay("TH", "2027-02-01", "2027-02-10").companions.add(self.ana)
        self.visa(person=self.ana.pk)
        self.assertEqual([t.status for t in self.trips()], ["needed", "have"])

    def test_living_in_one_schengen_country_opens_the_others(self):
        self.stay("ES", "2027-02-01", "2027-02-10")
        self.visa("FR", "2026-01-01", "2027-12-31", type="residence")
        trip = self.only()
        self.assertEqual(trip.status, "have")
        self.assertIn("90 days in 180", " ".join(trip.lines))

    def test_an_expired_one_is_not_brought_up(self):
        self.stay("JP", "2027-02-01", "2027-02-10")
        self.visa("JP", "2025-01-01", "2026-01-01")
        self.assertEqual((self.only().status, self.only().held), ("not_checked", None))


class ResearchTests(Base):
    def setUp(self):
        super().setUp()
        self.passports("AU IE")
        self.passports("BR", self.ana)
        self.stay("TH", "2027-02-01", "2027-02-10").companions.add(self.ana)
        self.stay("FR", "2027-02-11", "2027-02-20")
        self.stay("FR", "2027-02-11", "2027-02-20", self.ana)

    def test_only_the_two_countries_are_asked_about(self):
        wanted = visa_rules.wanted(self.robin)
        self.assertEqual(wanted, [("TH", "AU"), ("TH", "IE"), ("TH", "BR"), ("schengen", "BR")])
        stays = agent.upcoming(self.robin)
        before = agent.build_prompt(self.robin, stays, [], TODAY, None, wanted)
        self.assertIn("destination schengen, passport BR", before)
        self.assertNotIn("Ana", before)
        self.visa(note="From the embassy")
        self.assertEqual(visa_rules.wanted(self.robin), wanted)
        self.assertEqual(agent.build_prompt(self.robin, stays, [], TODAY, None, wanted), before)

    def test_not_again_until_it_is_old_and_not_while_off(self):
        row = self.rule("TH", "AU")
        self.assertNotIn(("TH", "AU"), visa_rules.wanted(self.robin))
        row.checked_at = timezone.now() - timedelta(days=31)
        row.save()
        self.assertIn(("TH", "AU"), visa_rules.wanted(self.robin))
        with override_settings(AGENT_VISAS_PER_RUN=1):
            self.assertEqual(len(visa_rules.wanted(self.robin)), 1)
        with override_settings(VISAS_ENABLED=False):
            self.assertIsNone(visa_rules.wanted(self.robin))

    @override_settings(AGENT_ENABLED=True)
    def test_a_run_keeps_what_it_was_asked_for(self):
        entry = {"kind": "free", "days": 30, "sources": WHO}
        answer = {
            "findings": [],
            "briefs": [],
            "visas": [
                {"destination": "TH", "passport": "AU", **entry},
                {"destination": "JP", "passport": "AU", **entry},  # not asked
                "nonsense",
            ],
        }
        with mock.patch("travel.agent.call", return_value=answer) as call:
            agent.research(self.robin)
        self.assertEqual([r.destination for r in VisaRules.objects.all()], ["TH"])
        schema = call.call_args.kwargs["tool"]["input_schema"]
        self.assertIn("visas", schema["required"])
        self.assertNotIn("visas", agent.RECORD_TOOL["input_schema"]["properties"])

    def test_what_cant_be_relied_on_isnt_kept(self):
        self.assertIsNone(self.rule("XX", "AU"))
        self.assertIsNone(self.rule("TH", "schengen"))
        self.assertIsNone(self.rule("TH", "AU", "maybe"))
        self.assertIsNone(self.rule("TH", "AU", sources=[]))
        self.assertIsNone(self.rule("TH", "AU", earliest_days=10, latest_days=30))

    def test_a_test_accounts_lookup_stays_among_them(self):
        self.rule("TH", "AU", "free", for_test=True)
        self.assertEqual(visa_rules.held([("TH", "AU")], self.robin), {})


class ShownTests(Base):
    def test_on_the_page_and_through_the_connector_to_the_owner_alone(self):
        self.passports("AU")
        self.stay("TH", "2027-03-01", "2027-03-10")
        self.rule("TH", "AU", "e_visa", latest_days=20, earliest_days=30, note="By air only")
        (row,) = pages.props(self.client, reverse("travel:visas"))["trips"]
        self.assertEqual(
            (row["status"], row["by"], row["opens"]), ("needed", "9 Feb 2027", "30 Jan 2027")
        )
        self.assertIn("By air only.", row["lines"])
        found = self.call("check_visas")["structuredContent"]["trips"][0]
        self.assertEqual((found["status"], found["apply_by"]), ("needed", "2027-02-09"))
        share(self.robin, self.kit, "full")
        self.client.force_login(self.kit)
        self.assertEqual(pages.props(self.client, reverse("travel:visas"))["trips"], [])
        self.assertEqual(self.call("check_visas", user=self.kit)["structuredContent"]["trips"], [])
        self.assertEqual(held_visas.record(self.kit), [])

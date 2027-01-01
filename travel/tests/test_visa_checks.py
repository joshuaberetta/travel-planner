"""Coming visits against passports, visas held and each country's rules. The
test clock is 25 Dec 2026. Every name, place, rule and visa here is made up."""

from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from travel import agent, agent_rules, held_visas, visa, visa_checks, visa_rules
from travel.models import Finding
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
        # Six months, as the source counts them, after leaving on 10 March: not 180 days.
        self.assertIn("10 Sept 2027 or later", self.only().lines[0].replace("Sep ", "Sept "))
        self.robin.profile.passport_expiry = d("2027-08-01")
        self.robin.profile.save()
        self.assertIn("yours ends on 1 Aug 2027", self.only().lines[0])

    def test_months_are_calendar_months_and_never_180_days(self):
        add = visa_rules.add_months
        self.assertEqual(add(d("2027-03-20"), 6), d("2027-09-20"))
        self.assertEqual(add(d("2026-11-30"), 3), d("2027-02-28"))  # the month's last day
        self.assertEqual(add(d("2027-11-30"), 3), d("2028-02-29"))
        self.assertEqual(add(d("2027-08-31"), 6), d("2028-02-29"))
        self.stay("GH", "2027-03-10", "2027-03-20")
        self.rule("GH", "AU", "e_visa", days=60, passport_months=6, passport_from="departure")
        self.assertIn("valid until 20 Sept 2027", self.lines().replace("Sep ", "Sept "))
        # A rule kept before months were: 180 days is read as the six months it was.
        self.rule("GH", "AU", "e_visa", days=60, passport_days=180, passport_from="departure")
        self.assertIn("valid until 20 Sept 2027", self.lines().replace("Sep ", "Sept "))
        self.rule("GH", "AU", "e_visa", days=60, passport_days=90, passport_from="arrival")
        self.assertIn("valid until 10 Jun 2027", self.lines())
        # Days that are no round months stay days; given both, the later day counts.
        self.rule("GH", "AU", "e_visa", days=60, passport_days=45, passport_from="arrival")
        self.assertIn("valid until 24 Apr 2027", self.lines())
        self.rule("GH", "AU", "e_visa", passport_days=200, passport_months=6)
        self.assertIn("valid until 26 Sept 2027", self.lines().replace("Sep ", "Sept "))

    def lines(self) -> str:
        return " ".join(map(str, self.only().lines))

    def test_a_passport_rule_counted_from_the_application(self):
        self.stay("NR", "2027-05-05", "2027-05-09")
        self.rule("NR", "AU", "embassy", passport_months=3, passport_from="application")
        self.assertIn(
            "The passport must be valid for 3 months or more on the day you apply.", self.lines()
        )
        self.assertNotIn("Yours ends", self.lines())
        self.robin.profile.passport_expiry = d("2027-02-01")  # under three months from today
        self.robin.profile.save()
        self.assertIn("on the day you apply. Yours ends on 1 Feb 2027.", self.lines())
        self.assertEqual(visa_rules.entry_schema()["properties"]["passport_from"]["enum"][-1],
                         "application")  # fmt: skip

    def test_a_note_ends_once_and_an_upper_limit_is_the_number_of_days(self):
        self.stay("GH", "2027-03-10", "2027-03-20")
        self.rule("GH", "AU", "e_visa", days=0, note="Stay is up to 60 days, set at the border")
        trip = self.only()
        self.assertEqual(trip.option.rule["days"], 60)  # never "the source doesn't say" beside it
        self.assertIn("Stay is up to 60 days, set at the border.", trip.lines)
        (mine,) = held_visas.days_left(self.robin, TODAY)
        self.assertEqual((mine.no_days, [days for _visit, days in mine.by_source]), ([], [60]))
        self.client.force_login(self.robin)
        shown = pages.props(self.client, reverse("travel:visas"))["days"][0]
        self.assertEqual(
            (shown["no_days"], shown["by_source"]), ([], [{"where": "Ghana", "days": 60}])
        )
        told = held_visas.days_data(self.robin, mine)
        self.assertEqual(told["days_not_in_source"], [])
        self.assertEqual(told["days_a_visit_in_source"][0]["days"], 60)
        for note, shown in (
            ("Apply on the official form…", "Apply on the official form…"),
            ("Apply online.", "Apply online."),
            ("Air arrivals only", "Air arrivals only."),
        ):
            self.rule("GH", "AU", "e_visa", days=30, note=note)
            self.assertIn(shown, self.only().lines)
            self.assertNotIn(shown + ".", self.only().lines)
        # A long note is kept whole up to 300 characters, and cut at a sentence beyond.
        long = "The form asks for a sponsor's letter. " * 8 + "And more besides that is cut away."
        self.rule("GH", "AU", "e_visa", days=30, note=long)
        kept = self.only().option.rule["note"]
        self.assertTrue(200 < len(kept) <= 300 and kept.endswith("letter."), kept)
        text = "\n".join(visa_rules.ask([("GH", "AU")]))
        self.assertIn("An upper limit is that number", text)
        self.assertIn("Never turn months into days", text)
        self.assertIn("from the day of the application", text)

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
        before = "\n".join(visa_rules.ask(wanted))
        self.assertIn("destination schengen, passport BR", before)
        self.assertNotIn("Ana", before)
        self.visa(note="From the embassy")
        self.assertEqual(visa_rules.wanted(self.robin), wanted)
        # The run that writes the to-do list is told to leave visas alone, and no more.
        main = agent.build_prompt(self.robin, agent.upcoming(self.robin), [], TODAY, None, wanted)
        self.assertIn("don't record as a finding whether a visa", main)
        self.assertNotIn("passport BR", main)

    def test_not_again_until_it_is_old_and_not_while_off(self):
        row = self.rule("TH", "AU")
        self.assertNotIn(("TH", "AU"), visa_rules.wanted(self.robin))
        row.checked_at = row.tried_at = timezone.now() - timedelta(days=31)
        row.save()
        self.assertIn(("TH", "AU"), visa_rules.wanted(self.robin))
        with override_settings(AGENT_VISAS_PER_RUN=1):
            self.assertEqual(len(visa_rules.wanted(self.robin)), 1)
        with override_settings(VISAS_ENABLED=False):
            self.assertIsNone(visa_rules.wanted(self.robin))

    def research(self, visas, nothing_found=()):
        """A run in which the model gives these for every visa it is asked."""
        asked = []

        def call(prompt, run, **more):
            asked.append((more.get("tool", agent.RECORD_TOOL), more.get("searches"), prompt))
            if more.get("tool", agent.RECORD_TOOL)["name"] == "record_rules":
                return {"visas": visas, "nothing_found": list(nothing_found)}
            return {"findings": [], "briefs": []}

        with mock.patch("travel.agent.call", side_effect=call):
            run = agent.research(self.robin)
        return run, asked

    @override_settings(AGENT_ENABLED=True)
    def test_a_run_keeps_what_it_was_asked_for(self):
        entry = {"kind": "free", "days": 30, "sources": WHO}
        visas = [
            {"destination": "TH", "passport": "AU", **entry},
            {"destination": "JP", "passport": "AU", **entry},  # not asked
            "nonsense",
        ]
        run, asked = self.research(visas)
        self.assertEqual(run.status, "ok")
        self.assertEqual(
            list(visa_rules.held([("TH", "AU"), ("JP", "AU")], self.robin)), [("TH", "AU")]
        )
        # Four pairs, each in a call with searches of its own; then the rest.
        rules = [a for a in asked if "visas" in a[0]["input_schema"]["properties"]]
        self.assertEqual([searches for _tool, searches, _prompt in rules], [6, 6, 6, 6])
        self.assertIn("each: destination TH, passport AU.", rules[0][2])
        self.assertIn("each: destination TH, passport IE.", rules[1][2])
        self.assertEqual(
            list(rules[0][0]["input_schema"]["properties"]), ["visas", "nothing_found"]
        )
        self.assertIn("name it in nothing_found as destination/passport", rules[0][2])
        self.assertIn("If the searches run out before you have every detail", agent.RULES_SYSTEM)
        self.assertIn("read no official page at all", agent.RULES_SYSTEM)
        self.assertIn("If the searches run out after you read an official page", rules[0][2])
        self.assertEqual(asked[-1][0], agent.RECORD_TOOL)
        self.assertNotIn("visas", agent.RECORD_TOOL["input_schema"]["properties"])

    @override_settings(AGENT_ENABLED=True)
    def test_what_was_looked_for_and_not_found_is_logged_and_marked_as_tried(self):
        entry = {"kind": "free", "days": 30, "sources": WHO}
        none = ["th/ie", "TH/BR", "Schengen/BR", "JP/AU"]  # as the model may write them
        with self.assertLogs("travel.agent", "INFO") as logs:
            self.research([{"destination": "TH", "passport": "AU", **entry}], none)
        said = "\n".join(logs.output)
        self.assertIn(
            "visas asked=TH/AU searches=0 kept=TH/AU nothing_found=- not_finished=-", said
        )
        self.assertIn(
            "visas asked=TH/IE searches=0 kept=- nothing_found=TH/IE not_finished=-", said
        )
        self.assertIn("asked=schengen/BR searches=0 kept=- nothing_found=schengen/BR", said)
        self.assertNotIn("Ana", said)
        self.assertNotIn("robin", said)
        pairs = [("TH", "AU"), ("TH", "IE"), ("TH", "BR"), ("schengen", "BR")]
        self.assertEqual(set(visa_rules.tried(pairs, self.robin)), set(pairs) - {("TH", "AU")})
        self.assertEqual(set(visa_rules.tried(pairs, self.robin).values()), {TODAY})
        # Not paid for again at once, and still not an answer.
        self.assertEqual(visa_rules.wanted(self.robin), [])
        mine = next(
            t for t in self.trips() if t.visit.person == self.ana and t.visit.country == "FR"
        )
        self.assertEqual((mine.status, mine.reason), ("not_checked", "tried"))
        self.assertEqual(str(mine.says), "Looked up on 25 Dec 2026, no official source found")
        self.assertEqual(visa_checks.next_step(mine), "Check the government's own site.")
        # After a few days it is asked again.
        VisaRules.all_rows.update(tried_at=timezone.now() - timedelta(days=8))
        self.assertEqual(len(visa_rules.wanted(self.robin)), 3)

    @override_settings(AGENT_ENABLED=True)
    def test_a_rule_that_came_back_as_neither_found_nor_missing_is_asked_again(self):
        # The searches ran out before it got to the rule: it names it nowhere.
        # That is no "no official source found", and the next run asks again.
        self.stay("GH", "2027-03-10", "2027-03-20")
        entry = {"kind": "free", "days": 30, "sources": WHO}
        with self.assertLogs("travel.agent", "INFO") as logs:
            run, _asked = self.research([{"destination": "TH", "passport": "AU", **entry}])
        self.assertIn("visas asked=GH/AU searches=0 kept=- nothing_found=- not_finished=GH/AU",
                      "\n".join(logs.output))  # fmt: skip
        pair = [("GH", "AU")]
        self.assertEqual(visa_rules.tried(pair, self.robin), {})
        self.assertEqual(visa_rules.failed(pair, self.robin), {("GH", "AU"): TODAY})
        self.assertIn(("GH", "AU"), visa_rules.wanted(self.robin))
        self.assertIn("GH", run.not_reached)
        self.assertEqual(agent.no_notes(self.robin), [])
        mine = next(t for t in self.trips() if t.visit.country == "GH")
        self.assertEqual((mine.status, mine.reason), ("not_checked", "failed"))
        self.assertNotIn("no official source", str(mine.says))

    def test_the_marks_of_nothing_found_are_taken_back_and_no_rule_with_them(self):
        from importlib import import_module

        from django.apps import apps

        from travel import vaccine_rules
        from travel.models_vaccines import VaccineRules

        kept = self.rule("TH", "AU", "free", days=30)
        visa_rules.mark_tried([("GH", "AU")])
        visa_rules.mark_tried([("GH", "IE")], for_test=True)
        visa_rules.mark_tried([("TH", "AU")])  # a rule that was found, looked for again
        vaccine_rules.mark_tried(["GH"], for_test=True)
        vaccine_rules.save({"country": "KE", "rules": [], "sources": WHO})
        before = (VisaRules.all_rows.count(), VaccineRules.all_rows.count())
        import_module("travel.migrations.0130_clear_nothing_found_marks").clear(apps, None)
        self.assertEqual((VisaRules.all_rows.count(), VaccineRules.all_rows.count()), before)
        self.assertEqual(visa_rules.tried([("GH", "AU")], self.robin), {})
        empty = VisaRules.all_rows.filter(rule={})
        self.assertEqual(
            sorted(empty.values_list("passport", "tried_at")), [("AU", None), ("IE", None)]
        )
        self.assertIsNone(VaccineRules.all_rows.get(country="GH").tried_at)
        kept.refresh_from_db()
        self.assertTrue(kept.rule and kept.tried_at)
        self.assertIsNotNone(VaccineRules.all_rows.get(country="KE").tried_at)
        self.stay("GH", "2027-03-10", "2027-03-20")
        self.assertIn(("GH", "AU"), visa_rules.wanted(self.robin))

    @override_settings(AGENT_ENABLED=True)
    def test_what_a_look_up_read_before_its_searches_ran_out_is_kept(self):
        # It read the official portal, and not how long an application takes.
        self.stay("GH", "2027-03-10", "2027-03-20")
        portal = [{"title": "Made-up e-visa portal", "url": "https://evisa.example.org/apply"}]
        partial = {
            "destination": "GH", "passport": "AU", "kind": "e_visa", "days": 0,
            "passport_months": 0, "passport_days": 0, "passport_from": "arrival",
            "processing_days": 0, "earliest_days": 0, "latest_days": 0, "unsure": True,
            "note": "Apply on the official portal. Processing time and length of stay not found.",
            "sources": portal,
        }  # fmt: skip
        with self.assertLogs("travel.agent", "INFO") as logs:
            run, _asked = self.research([partial])
        self.assertIn("visas asked=GH/AU searches=0 kept=GH/AU", "\n".join(logs.output))
        row = visa_rules.held([("GH", "AU")], self.robin)[("GH", "AU")]
        self.assertEqual(
            (row.rule["kind"], row.rule["unsure"], row.sources), ("e_visa", True, portal)
        )
        self.assertEqual(visa_rules.failed([("GH", "AU")], self.robin), {})
        self.assertEqual(run.status, "ok")
        trip = next(t for t in self.trips() if t.visit.country == "GH")
        self.assertEqual(trip.status, "needed")
        self.assertEqual(
            trip.lines[:2],
            [
                "This couldn't be confirmed on a current official page: check before you apply.",
                "Apply on the official portal. Processing time and length of stay not found.",
            ],
        )

    @override_settings(AGENT_ENABLED=True)
    def test_a_look_up_that_breaks_off_is_tried_once_more_in_the_same_run(self):
        entry = {"destination": "TH", "passport": "AU", "kind": "free", "days": 30, "sources": WHO}
        calls = []

        def call(prompt, run, **more):
            if more.get("tool", agent.RECORD_TOOL)["name"] != "record_rules":
                return {"findings": [], "briefs": [], "not_reached": []}
            if "Visa rules to look up" not in prompt:
                return {"vaccines": [], "nothing_found": ["TH", "FR"]}
            calls.append(prompt)
            if "destination TH, passport AU." in prompt and len(calls) == 1:
                raise agent.AgentError("The answer came back malformed.")
            return {"visas": [entry], "nothing_found": ["TH/IE", "TH/BR", "SCHENGEN/BR"]}

        with (
            mock.patch("travel.agent.call", side_effect=call),
            self.assertLogs("travel.agent", "INFO") as logs,
        ):
            agent.research(self.robin)
        self.assertIn(
            "visas asked=TH/AU failed: AgentError, trying once more", "\n".join(logs.output)
        )
        self.assertEqual(len(calls), 5)  # four pairs, and the first one twice
        self.assertIn(("TH", "AU"), visa_rules.held(self.PAIRS, self.robin))
        self.assertEqual(visa_rules.failed(self.PAIRS, self.robin), {})
        # Twice is the end of it, and with no money left there is no second try.
        for settings_, tries in (({}, 8), ({"AGENT_RUN_MAX_USD": 0.30}, 1)):
            calls.clear()

            def broken(prompt, run, **more):
                if more.get("tool", agent.RECORD_TOOL)["name"] != "record_rules":
                    return {"findings": [], "briefs": [], "not_reached": []}
                if "Visa rules to look up" not in prompt:
                    return {"vaccines": [], "nothing_found": ["TH", "FR"]}
                calls.append(prompt)
                run.cost_usd += Decimal("0.10")
                raise agent.AgentError("The model declined this request.")

            VisaRules.all_rows.all().delete()
            with (
                override_settings(**settings_),
                mock.patch("travel.agent.call", side_effect=broken),
                self.assertLogs("travel.agent"),
            ):
                agent.research(self.robin)
            self.assertLessEqual(len(calls), tries)
            self.assertGreaterEqual(len(calls), 1)

    @override_settings(AGENT_ENABLED=True)
    def test_the_to_do_for_a_rule_nobody_has_is_to_do_soon_and_says_what_happened(self):
        self.stay("GH", "2027-03-10", "2027-03-20")  # 75 days off
        agent_rules.sync(self.robin, TODAY)
        ask = Finding.objects.get(user=self.robin, title__contains="travel permit for Ghana")
        self.assertEqual(ask.urgency, "soon")
        self.assertIn("hasn't checked the entry rules", ask.detail)
        visa_rules.mark_failed([("GH", "AU")])
        agent_rules.sync(self.robin, TODAY)
        ask.refresh_from_db()
        self.assertEqual(ask.urgency, "soon")
        self.assertIn("The look-up on 25 Dec 2026 didn't finish", ask.detail)
        self.assertIn("The next research run tries again", ask.detail)

    @override_settings(AGENT_ENABLED=True)
    def test_a_rule_whose_source_was_dropped_is_logged(self):
        # As agent.call leaves an entry whose pages no search returned.
        gone = {"kind": "free", "days": 30, "sources": [], "sources_not_found": 2}
        none = {"kind": "free", "days": 30, "sources": []}
        with self.assertLogs("travel.agent", "INFO") as logs:
            self.research(
                [
                    {"destination": "TH", "passport": "AU", **gone},
                    {"destination": "TH", "passport": "IE", **none},
                ]
            )
        said = "\n".join(logs.output)
        self.assertIn("nothing_found=- not_finished=- notes=TH/AU:source_not_in_search", said)
        self.assertIn("notes=TH/IE:no_source", said)
        self.assertEqual(visa_rules.held([("TH", "AU")], self.robin), {})

    def run_where_rules(self, answer):
        """A run in which each look-up of rules ends as `answer` says: a dict
        to return, or an error to raise."""

        def call(prompt, run, **more):
            if more.get("tool", agent.RECORD_TOOL)["name"] != "record_rules":
                return {"findings": [], "briefs": [], "not_reached": []}
            if isinstance(answer, Exception):
                raise answer
            return answer

        with (
            mock.patch("travel.agent.call", side_effect=call),
            self.assertLogs("travel.agent", "INFO") as logs,
        ):
            run = agent.research(self.robin)
        return run, "\n".join(logs.output)

    PAIRS = [("TH", "AU"), ("TH", "IE"), ("TH", "BR"), ("schengen", "BR")]

    @override_settings(AGENT_ENABLED=True)
    def test_an_ordinary_end_after_a_search_with_nothing_recorded_is_a_try(self):
        run, said = self.run_where_rules(agent.NothingRecorded("No findings", searched=True))
        self.assertEqual(run.status, "ok")
        self.assertIn("visas asked=TH/AU searches=0 kept=- nothing_found=TH/AU", said)
        self.assertEqual(set(visa_rules.tried(self.PAIRS, self.robin)), set(self.PAIRS))
        self.assertEqual(visa_rules.failed(self.PAIRS, self.robin), {})
        mine = next(t for t in self.trips() if t.visit.person == self.robin.person)
        self.assertEqual(str(mine.says), "Looked up on 25 Dec 2026, no official source found")
        self.assertEqual(visa_rules.wanted(self.robin), [])

    @override_settings(AGENT_ENABLED=True)
    def test_a_look_up_that_broke_off_is_said_and_asked_again(self):
        for error in (
            agent.NothingRecorded("No findings", searched=False),
            agent.AgentError("The model declined this request."),
            agent.AgentError("The answer came back malformed."),
        ):
            with self.subTest(error=str(error)):
                _run, said = self.run_where_rules(error)
                self.assertIn("visas asked=TH/AU failed:", said)
                self.assertEqual(visa_rules.tried(self.PAIRS, self.robin), {})
                self.assertEqual(set(visa_rules.failed(self.PAIRS, self.robin)), set(self.PAIRS))
                self.assertEqual(len(visa_rules.wanted(self.robin)), 4)
        mine = next(t for t in self.trips() if t.visit.person == self.robin.person)
        self.assertEqual((mine.status, mine.reason), ("not_checked", "failed"))
        self.assertEqual(str(mine.says), "The look-up on 25 Dec 2026 didn't finish")
        self.assertIn("tries again", visa_checks.next_step(mine))
        # A later run that looks and finds nothing says that instead.
        none = [f"{to}/{passport}" for to, passport in self.PAIRS]
        self.run_where_rules({"visas": [], "nothing_found": none})
        self.assertEqual(visa_rules.failed(self.PAIRS, self.robin), {})
        self.assertEqual(set(visa_rules.tried(self.PAIRS, self.robin)), set(self.PAIRS))

    def test_the_prompt_asks_for_the_newest_way_to_apply(self):
        text = "\n".join(visa_rules.ask([("TH", "AU")]))
        self.assertIn("own e-visa or immigration portal", text)
        self.assertIn("Prefer the newest page", text)
        self.assertIn("disagree on how to apply, set unsure to true", text)
        self.assertIn("Search for this rule by itself", text)
        self.assertNotIn("Ghana", text)

    def test_a_stored_rule_without_days_isnt_called_unchecked(self):
        self.rule("TH", "AU", "embassy", days=0)
        (mine,) = [
            d for d in held_visas.days_left(self.robin, TODAY) if d.person == self.robin.person
        ]
        self.assertEqual([v.country for v in mine.no_days], ["TH"])
        self.assertEqual(mine.unchecked, [])
        self.client.force_login(self.robin)
        days = pages.props(self.client, reverse("travel:visas"))["days"][0]
        self.assertEqual((days["no_days"], days["unchecked"]), (["Thailand"], []))
        data = held_visas.days_data(self.robin, mine)
        self.assertEqual([d["where"] for d in data["days_not_in_source"]], ["Thailand"])
        self.assertEqual(data["not_checked"], [])

    def test_an_address_written_another_way_is_still_the_page_found(self):
        found = {agent._address("https://www.Visas.example.org/Rules/index.html?utm_source=x")}
        data = {
            "visas": [{"sources": [{"title": "T", "url": "http://visas.example.org/rules/#how"}]}]
        }
        self.assertEqual(len(agent._only_found(data, found)["visas"][0]["sources"]), 1)
        other = {"visas": [{"sources": [{"title": "T", "url": "https://visas.example.org/other"}]}]}
        kept = agent._only_found(other, found)["visas"][0]
        self.assertEqual((kept["sources"], kept["sources_not_found"]), ([], 1))

    def test_what_cant_be_relied_on_isnt_kept(self):
        self.assertIsNone(self.rule("XX", "AU"))
        self.assertIsNone(self.rule("TH", "schengen"))
        self.assertIsNone(self.rule("TH", "AU", "maybe"))
        self.assertIsNone(self.rule("TH", "AU", sources=[]))

    def test_days_to_apply_that_dont_fit_are_left_out_and_the_rule_is_kept(self):
        item = {"destination": "TH", "passport": "AU", "kind": "e_visa", "days": 30, "sources": WHO}
        row, why = visa_rules.keep(item | {"earliest_days": 10, "latest_days": 30})
        self.assertEqual(why, "days_to_apply_left_out")
        self.assertEqual((row.rule["kind"], row.rule["days"]), ("e_visa", 30))
        self.assertEqual((row.rule["earliest_days"], row.rule["latest_days"]), (0, 0))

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

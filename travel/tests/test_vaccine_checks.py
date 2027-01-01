"""What each country asks for, against the plan and the traveller's own record;
and that nobody but the traveller learns what is on it."""

import json
import re
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from cryptography.fernet import Fernet
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation

from travel import (
    agent,
    agent_rules,
    calendar,
    decide_share,
    findings,
    mcp,
    mcp_vaccines,
    notifications,
    vaccine_checks,
    vaccine_rules,
    vaccines,
)
from travel import (
    board as boards,
)
from travel.models import Finding
from travel.models_decide import Decision, Option, OptionStop

from . import pages
from .factories import (
    follow,
    invite_to,
    make_group_trip,
    make_place,
    make_stay,
    make_stop,
    make_user,
    share,
)

TODAY = date(2026, 12, 25)
WHO = [{"title": "Made-up health office", "url": "https://health.example.org/rules"}]
ON = {"VACCINATIONS_ENABLED": True, "PRIVATE_MONEY_KEY": Fernet.generate_key().decode()}


def rule(vaccine="typhoid", level="recommended", applies="everyone", **more):
    return {
        "vaccine": vaccine,
        "name": "",
        "level": level,
        "applies": applies,
        "who": "",
        "from_countries": [],
        "recent_days": 0,
        "transit_hours": 0,
        "days_before": 0,
        "course_days": 0,
        "sources": WHO,
        **more,
    }


def yellow(*countries, **more):
    more = {"days_before": 10, "transit_hours": 12, **more}
    return rule("yellow_fever", "required", "arriving_from", from_countries=countries, **more)


@override_settings(**ON)
class Base(TestCase):
    def setUp(self):
        self.robin, self.kit = make_user("robin"), make_user("kit")
        self.kenya = make_place("Nairobi", -1.28, 36.82, "KE")
        self.india = make_place("Pune", 18.52, 73.85, "IN")
        self.spain = make_place("Vigo", 42.24, -8.72, "ES")
        self.client.force_login(self.robin)

    def rules(self, country, *rules):
        return vaccine_rules.save({"country": country, "rules": list(rules), "sources": WHO})

    def stay(self, place, start, nights=10, user=None, **more):
        start = date.fromisoformat(start)
        more = {"status": "booked", **more}
        person = (user or self.robin).person
        return make_stay(person, place, start, start + timedelta(nights), **more)

    def dose(self, vaccine="typhoid", on="2026-01-10", user=None, **more):
        return vaccines.save(user or self.robin, {"vaccine": vaccine, "date": on, **more})

    def says(self, country="IN"):
        """{vaccine: (applies, state)} for the trip to this country."""
        for trip in vaccine_checks.trips(self.robin):
            if trip["visit"].country == country:
                return {n["name"]: (n["applies"], n["state"]) for n in trip["needs"]}
        return None

    def todo(self, start="vaccines:"):
        agent_rules.sync(self.robin)
        return list(Finding.objects.filter(user=self.robin, key__startswith=start))


class RouteTests(Base):
    """A requirement that depends on where someone comes from."""

    def setUp(self):
        super().setUp()
        self.rules("IN", yellow("KE", "UG"))

    def test_coming_straight_from_a_country_it_is_about(self):
        self.stay(self.kenya, "2027-03-01")
        self.stay(self.india, "2027-03-11")
        self.assertEqual(self.says(), {"Yellow fever": ("yes", "not_listed")})
        [todo] = self.todo()
        self.assertIn("Required to enter: Yellow fever (because you come from Kenya", todo.detail)

    def test_coming_from_another_country(self):
        self.stay(self.spain, "2027-03-01")
        self.stay(self.india, "2027-03-11")
        self.assertEqual(self.says(), {"Yellow fever": ("no", "")})
        self.assertEqual(self.todo(), [])

    def test_an_earlier_stop_counts_for_as_long_as_the_source_says(self):
        self.stay(self.kenya, "2027-03-01")
        self.stay(self.spain, "2027-03-11", 4)
        self.stay(self.india, "2027-03-15")
        self.assertEqual(self.says()["Yellow fever"][0], "yes")  # 4 days ago, of the usual 6
        self.rules("IN", yellow("KE", recent_days=3))
        self.assertEqual(self.says()["Yellow fever"][0], "no")

    def test_a_gap_before_the_trip_means_from_home_if_that_is_known(self):
        self.stay(self.india, "2027-03-11")
        self.assertEqual(self.says()["Yellow fever"][0], "depends")
        self.robin.profile.home_base = self.kenya
        self.robin.profile.save()
        self.assertEqual(self.says()["Yellow fever"][0], "yes")
        self.robin.profile.home_base = self.spain
        self.robin.profile.save()
        self.assertEqual(self.says()["Yellow fever"][0], "no")

    def test_it_follows_the_plan(self):
        first = self.stay(self.kenya, "2027-03-01")
        self.stay(self.india, "2027-03-11")
        self.assertEqual(len(self.todo()), 1)
        first.place = self.spain
        first.save()
        self.assertEqual(self.todo(), [])

    def test_ideas_are_no_route(self):
        self.stay(self.spain, "2027-03-01")
        self.stay(self.kenya, "2027-03-05", 6, status="idea")
        self.stay(self.india, "2027-03-11")
        self.assertEqual(self.says()["Yellow fever"][0], "no")

    def test_changing_planes_is_said_since_it_isnt_in_the_plan(self):
        self.stay(self.spain, "2027-03-01")
        self.stay(self.india, "2027-03-11")
        [need] = vaccine_checks.trips(self.robin)[-1]["needs"]
        self.assertIn("changing planes for 12 hours", need["why"])


class RecordTests(Base):
    """What the record says to it."""

    def setUp(self):
        super().setUp()
        self.trip = self.stay(self.india, "2027-03-10", 20)

    def state(self, *given, **need):
        self.rules("IN", rule(**need))
        [found] = vaccine_checks.trips(self.robin)[0]["needs"]
        return found["state"], found["says"].replace("\xa0", " ")

    def test_covered(self):
        self.dose(until="2029-01-10")
        self.assertEqual(self.state(), ("covered", "covered until 10 Jan 2029"))

    def test_not_listed(self):
        self.dose("rabies")
        self.assertEqual(self.state(), ("not_listed", "not on your list"))

    def test_a_booster_that_runs_out_during_the_trip_or_before(self):
        d = self.dose(until="2027-03-20")
        self.assertEqual(self.state(), ("runs_out", "runs out on 20 Mar 2027, during this trip"))
        vaccines.save(self.robin, {"until": "2027-02-20"}, d.code)
        self.assertEqual(self.state(), ("runs_out", "runs out on 20 Feb 2027, before this trip"))

    def test_several_doses(self):
        self.dose("rabies", "2026-12-01", dose=1, of=3)
        self.dose("rabies", "2026-12-08", dose=2, of=3)
        self.assertEqual(
            self.state(vaccine="rabies"), ("missing", "a dose is missing: you have 2 of 3")
        )
        self.dose("rabies", "2026-12-22", dose=3, of=3)
        self.assertEqual(self.state(vaccine="rabies")[0], "covered")

    def test_a_dose_too_close_to_the_trip_doesnt_count_yet(self):
        self.trip.start_date = date(2027, 1, 1)
        self.trip.save()
        self.dose("yellow_fever", "2026-12-24")
        self.assertEqual(
            self.state(vaccine="yellow_fever", days_before=10),
            ("missing", "given too late: it counts from 3 Jan 2027"),
        )

    def test_an_older_dose_still_covers_while_the_next_course_runs(self):
        self.dose("typhoid", "2025-06-01", until="2028-06-01")
        self.dose("typhoid", "2026-12-20", dose=1, of=2)
        self.assertEqual(self.state()[0], "covered")

    def test_a_combined_one_covers_both(self):
        self.dose("hepatitis_ab", dose=2, of=2)
        self.assertEqual(self.state(vaccine="hepatitis_a")[0], "covered")
        self.assertEqual(self.state(vaccine="hepatitis_b")[0], "covered")

    def test_a_required_one_without_its_certificate_says_so(self):
        d = self.dose("yellow_fever")
        need = {"vaccine": "yellow_fever", "level": "required"}
        self.assertIn("certificate isn't ticked", self.state(**need)[1])
        vaccines.save(self.robin, {"certificate": True}, d.code)
        self.assertEqual(self.state(**need), ("covered", "covered"))


class TodoTests(Base):
    def setUp(self):
        super().setUp()
        self.trip = self.stay(self.india, "2027-06-10", 20)
        self.rules("IN", rule("polio", "required"), rule("rabies", course_days=35), rule("typhoid"))

    def test_required_and_recommended_apart_and_in_time_for_a_course(self):
        [todo] = self.todo()
        self.assertEqual(todo.title, "Vaccinations for India")
        self.assertIn("Required to enter: Polio.", todo.detail)
        self.assertIn("Recommended, not required: Rabies, Typhoid.", todo.detail)
        self.assertIn("travel clinic", todo.detail)
        self.assertEqual(todo.due, date(2027, 6, 10) - timedelta(35))
        self.assertEqual(todo.stay, self.trip)
        self.assertEqual(todo.sources, WHO)

    def test_what_is_stored_never_follows_the_record(self):
        [before] = self.todo()
        self.dose("polio", certificate=True)
        self.dose("rabies", "2026-12-01", dose=1, of=3)
        [after] = self.todo()
        for name in ("title", "detail", "urgency", "due", "state", "fingerprint"):
            self.assertEqual(getattr(before, name), getattr(after, name))

    def test_the_owners_pages_say_what_the_record_says(self):
        self.dose("polio", certificate=True)
        [todo] = self.todo()
        for address in (
            reverse("travel:todo"),
            reverse("travel:dashboard"),
            reverse("travel:stay_detail", args=[self.trip.code]),
        ):
            with self.subTest(address):
                page = json.dumps(pages.props(self.client, address))
                self.assertIn('"name": "Polio", "state": "covered"', page)
                self.assertIn('"name": "Typhoid", "state": "not_listed"', page)
        detail = json.dumps(
            pages.props(self.client, reverse("travel:todo_detail", args=[todo.code]))
        )
        self.assertIn("Polio: covered", detail)

    def test_one_that_is_done_stays_done_as_the_trip_comes_closer(self):
        [todo] = self.todo()
        todo.state = "done"
        todo.save()
        agent_rules.sync(self.robin, date(2027, 6, 1))
        todo.refresh_from_db()
        self.assertEqual(todo.state, "done")

    def test_too_near_for_a_date_it_says_as_soon_as_you_can(self):
        # A trip in nine days: a month ahead was weeks ago, and "was due" helps nobody.
        self.stay(self.kenya, "2027-01-03")
        self.rules("KE", rule("typhoid"))
        todo = next(t for t in self.todo() if t.country == "KE")
        self.assertIsNone(todo.due)
        self.assertEqual(
            todo.detail.splitlines()[0],
            "As soon as you can: a travel clinic asks for about a month.",
        )
        # The same the next day: no date that moves, so it is not news again.
        before = todo.fingerprint
        agent_rules.sync(self.robin, TODAY + timedelta(1))
        todo.refresh_from_db()
        self.assertEqual(todo.fingerprint, before)
        # The one with time enough keeps its day.
        [india] = [t for t in self.todo() if t.country == "IN"]
        self.assertEqual(india.due, date(2027, 6, 10) - timedelta(35))

    def test_a_vaccine_required_for_some_and_recommended_is_said_as_which(self):
        self.stay(self.kenya, "2027-07-10")
        self.rules(
            "KE",
            rule("yellow_fever", "required", "arriving_from", from_countries=[]),
            rule("yellow_fever", applies="some", who="Travel outside Nairobi"),
        )
        todo = next(t for t in self.todo() if t.country == "KE")
        self.assertIn(
            "Required for some: Yellow fever (depends on where you arrive from).", todo.detail
        )
        self.assertIn(
            "Recommended, not required: Yellow fever (Travel outside Nairobi).", todo.detail
        )
        # Beside the to-do, their record has one line for it, not two alike.
        said = vaccine_checks.remarks(self.robin, [todo])[todo.pk]["health"]
        self.assertEqual([row["name"] for row in said], ["Yellow fever"])

    def test_the_look_up_is_asked_for_the_ones_for_some_and_the_countrys_own_page(self):
        text = "\n".join(vaccine_rules.ask(["GH"]))
        self.assertIn("down to the ones for a few travellers only", text)
        self.assertIn("is two rules", text)
        self.assertIn("never one about another country or region", text)
        self.assertIn(
            "always say that a travel clinic may advise others",
            next(t for t in mcp_vaccines.TOOLS if t.name == "check_vaccinations").description,
        )

    def test_going_back_soon_isnt_said_twice(self):
        self.stay(self.spain, "2027-06-30", 5)
        self.stay(self.india, "2027-07-05", 5)
        self.assertEqual([t.title for t in self.todo()], ["Vaccinations for India"] * 2)
        second = Finding.objects.get(user=self.robin, due__gt=date(2027, 6, 1))
        self.assertNotIn("Typhoid", second.detail)  # only what is required, each time

    def test_a_country_nobody_looked_up_is_said_to_be_so(self):
        self.stay(self.kenya, "2027-07-10")
        rows = {t["country"]: t["checked"] for t in vaccine_checks.trips(self.robin)}
        self.assertIsNone(rows["Kenya"])
        self.assertIsNotNone(rows["India"])

    def test_off_there_is_none(self):
        self.todo()
        with override_settings(VACCINATIONS_ENABLED=False):
            self.assertEqual(self.todo(), [])


class ReminderTests(Base):
    def test_sixty_days_before_and_without_saying_what(self):
        self.dose(until="2027-02-23")  # sixty days on
        self.dose("rabies", until="2027-02-24")
        [todo] = self.todo("vaccine-due:")
        self.assertEqual(todo.title, "A health reminder is due")
        stored = json.dumps(findings.as_dict(todo), default=str)
        for word in ("yphoid", "2027-02-23", "Feb"):
            self.assertNotIn(word, stored)
        page = pages.text(pages.page(self.client, reverse("travel:todo")))
        self.assertIn("Typhoid: Booster or renewal due on", page.replace("\xa0", " "))

    def test_earlier_when_a_trip_needs_it(self):
        self.rules("IN", rule("typhoid"))
        self.dose(until="2027-04-01")
        self.assertEqual(self.todo("vaccine-due:"), [])
        self.stay(self.india, "2027-02-10", 60)  # it runs out while there
        [todo] = self.todo("vaccine-due:")
        self.assertEqual(todo.urgency, "soon")
        page = pages.text(pages.page(self.client, reverse("travel:todo")))
        self.assertIn("needed for your trip to India", page)

    def test_it_goes_when_the_next_dose_is_in_and_comes_back_for_a_new_date(self):
        d = self.dose(until="2027-01-10")
        [todo] = self.todo("vaccine-due:")
        todo.state = "done"
        todo.save()
        self.assertEqual(self.todo("vaccine-due:")[0].state, "done")
        vaccines.save(self.robin, {"until": "2027-01-20"}, d.code)
        self.assertEqual(
            [t.state for t in Finding.objects.filter(key__startswith="vaccine-due:")].count("open"),
            1,
        )
        self.dose(on="2026-12-20", until="2030-01-10")
        open_ones = Finding.objects.filter(key__startswith="vaccine-due:", state="open")
        self.assertFalse(open_ones.exists())  # at once, not the next day


# What must never reach anyone else, from the record or from a to-do about it.
WORDS = ("Typhoid", "Polio", "not on your list", "Secret-note", "health reminder", "Vaccinations f")


class NobodyElseTests(Base):
    """The record, and what it says to a trip, at every way in for others."""

    def setUp(self):
        super().setUp()
        self.rules("IN", rule("typhoid"), rule("polio", "required"))
        self.dose(until="2027-01-10", note="Secret-note")
        self.trip = self.stay(self.india, "2027-02-10", visibility="friends")
        self.assertEqual(len(self.todo("vaccin")), 2)

    def clean(self, text, where):
        for word in WORDS:
            self.assertNotIn(word, text, where)

    def seen(self, client, address, where=None):
        response = client.get(address, follow=True)
        self.assertEqual(response.status_code, 200, address)
        self.clean(response.content.decode(), where or address)

    def call(self, tool, user, scopes=("read", "write", "budget"), channel="mcp:X", **arguments):
        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
        reply = mcp.handle(message, user, set(scopes), channel)
        self.assertFalse(reply["result"].get("isError"), reply)
        return json.dumps(reply, default=str)

    def test_no_follower_at_any_level(self):
        self.client.force_login(self.kit)
        link = share(self.robin, self.kit)
        for level in ("busy", "location", "details", "full"):
            link.level = level
            link.save()
            if level != "busy":
                self.seen(self.client, reverse("travel:stay_detail", args=[self.trip.code]), level)
            self.seen(self.client, reverse("travel:dashboard"), level)
            person = reverse("travel:person_detail", args=[self.robin.person.code])
            self.seen(self.client, person, level)
            for tool in ("get_overview", "list_todo", "list_people", "list_changes"):
                self.clean(self.call(tool, self.kit), (level, tool))

    def test_no_one_on_the_same_trip_or_in_the_same_pot(self):
        trip = make_group_trip(self.robin, "Made-up tour", [self.kit])
        make_stop(trip, self.india, date(2027, 2, 10), date(2027, 2, 20))
        pot = make_group_trip(self.robin, "Made-up pot", [self.kit])
        type(pot).objects.filter(pk=pot.pk).update(pot=True, pot_currency="EUR")
        self.client.force_login(self.kit)
        for one, tool in ((trip, "get_group_trip"), (pot, "get_pot")):
            self.seen(self.client, reverse("travel:group_trip", args=[one.code]))
            self.clean(self.call(tool, self.kit, code=one.code), tool)

    def test_no_one_asked_to_compare_options(self):
        follow(self.kit, self.robin, "full")
        decision = Decision.objects.create(
            owner=self.robin,
            title="Where in February",
            start_date=date(2027, 2, 1),
            end_date=date(2027, 2, 28),
        )
        option = Option.objects.create(decision=decision, title="Made-up coast")
        OptionStop.objects.create(option=option, place=self.india, position=0, nights=9)
        decide_share.share(self.robin, decision, [self.kit])
        self.client.force_login(self.kit)
        self.seen(self.client, reverse("travel:decision_detail", args=[decision.code]))
        self.clean(self.call("get_shared_decision", self.kit, decision=decision.code), "tool")

    def test_no_shared_link_and_no_calendar(self):
        invite_to(self.robin, "boards")
        _board, token = boards.create(self.robin, "India in February", "Ana")
        visitor = Client()
        self.seen(visitor, reverse("travel:board_link", args=[token]))
        self.robin.profile.calendar_key = calendar.new_key()
        self.robin.profile.save()
        feed = calendar.token_for(self.robin.profile)
        self.seen(visitor, reverse("travel:calendar_feed", args=[feed]))

    def test_only_these_files_read_the_record(self):
        """Anything new that does belongs here only if its one reader is the owner."""
        may = {"vaccines", "vaccine_checks", "vaccine_rules", "views_vaccines", "mcp_vaccines"}
        may |= {"models", "models_vaccines", "apps", "nav", "urls", "account_data"}
        # The owner's own to-dos and pages; the prompt, by country; the quiet emails.
        may |= {"agent", "agent_rules", "pagedata", "pagedata_detail", "notify", "testset"}
        may |= {"health_consent"}  # whether they agreed to it being stored, never what it holds
        found = {
            p.stem
            for p in Path(vaccines.__file__).parent.glob("*.py")
            if re.search(r"vaccine(s|_checks|_rules)\b|VaccineDose", p.read_text("utf-8"))
        }
        self.assertEqual(found - may, set())

    def test_an_app_without_the_permission_and_vee_get_only_the_countrys_rules(self):
        for channel in ("mcp:X", "assistant"):
            message = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "list_todo", "arguments": {}},
            }
            reply = mcp.handle(message, self.robin, {"read", "write", "budget"}, channel)
            text = json.dumps(reply, default=str)
            self.assertIn("Vaccinations for India", text)
            for word in ("not on your list", "Secret-note", "runs out", "2027-01-10"):
                self.assertNotIn(word, text, channel)

    def test_emails_and_notifications_only_say_that_there_is_one(self):
        self.robin.email = "robin@example.org"
        self.robin.save()
        with mock.patch("travel.notify.vee.write") as told:
            notifications.send_findings(self.robin, digest=True)
        [message] = mail.outbox
        text = message.subject + message.body + repr(told.call_args)
        self.assertIn("A health to-do is due", text)
        for word in ("yphoid", "Polio", "accin", "India", "health.example"):
            self.assertNotIn(word, text)


class ToolTests(Base):
    def test_the_check_behind_its_own_permission(self):
        self.rules("IN", rule("typhoid"))
        self.stay(self.india, "2027-02-10")
        self.dose(until="2027-02-12")
        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "check_vaccinations", "arguments": {}},
        }
        reply = mcp.handle(message, self.robin, {"read", "vaccinations"}, "mcp:X")
        [trip] = reply["result"]["structuredContent"]["trips"]
        self.assertEqual(trip["vaccines"][0]["your_record"], "runs_out")
        self.assertEqual(trip["vaccines"][0]["level"], "recommended")
        self.assertIn("error", mcp.handle(message, self.robin, {"read", "write"}, "mcp:X"))


class ResearchTests(Base):
    def setUp(self):
        super().setUp()
        self.stay(self.kenya, "2027-02-01")
        self.stay(self.india, "2027-02-11")

    def prompt(self):
        """What the model is sent in a run: for the to-do list, and for the rules."""
        stays = agent.upcoming(self.robin)
        wanted = vaccine_rules.wanted(stays, self.robin)
        text = agent.build_prompt(self.robin, stays, [], TODAY, wanted)
        return text + "\n" + "\n".join(vaccine_rules.ask(wanted) if wanted else []), wanted

    def test_asked_by_country_and_nothing_of_the_record(self):
        self.dose("other", name="Made-up fever", note="Secret-note", until="2027-01-10")
        self.dose("cholera", until="2027-01-10")
        agent_rules.sync(self.robin)
        text, wanted = self.prompt()
        self.assertEqual(wanted, ["KE", "IN"])
        self.assertIn("one entry in `vaccines` each: KE, IN.", text)
        for word in ("Made-up fever", "Secret-note", "holera", "2027-01-10", "health reminder"):
            self.assertNotIn(word, text)

    def test_the_same_whatever_is_on_the_record(self):
        before = self.prompt()
        self.dose(until="2027-01-10")
        agent_rules.sync(self.robin)
        self.assertEqual(self.prompt(), before)

    def test_only_what_nobody_has_looked_up_lately(self):
        row = self.rules("KE", rule("typhoid"))
        self.assertEqual(self.prompt()[1], ["IN"])
        row.checked_at = row.tried_at = timezone.now() - timedelta(days=61)
        row.save()
        self.assertEqual(self.prompt()[1], ["KE", "IN"])

    @override_settings(VACCINATIONS_ENABLED=False)
    def test_off_nothing_is_asked(self):
        text, wanted = self.prompt()
        self.assertIsNone(wanted)
        self.assertNotIn("accination rules", text)

    @override_settings(AGENT_ENABLED=True)
    def test_a_run_keeps_what_it_was_asked_for(self):
        found = [
            {"country": "IN", "rules": [yellow("KE")], "sources": WHO},
            {"country": "ES", "rules": [], "sources": WHO},  # not asked
        ]
        tools = []

        def call(prompt, run, **more):
            tools.append(more.get("tool", agent.RECORD_TOOL))
            rules = tools[-1]["name"] == "record_rules"
            if rules:
                return {"vaccines": found, "nothing_found": ["ke"]}
            return {"findings": [], "briefs": []}

        with (
            mock.patch("travel.agent.call", side_effect=call),
            self.assertLogs("travel.agent", "INFO") as logs,
        ):
            agent.research(self.robin)
        self.assertEqual(list(vaccine_rules.held(["IN", "KE", "ES"], self.robin)), ["IN"])
        self.assertEqual(
            list(tools[0]["input_schema"]["properties"]), ["vaccines", "nothing_found"]
        )
        self.assertNotIn("vaccines", agent.RECORD_TOOL["input_schema"]["properties"])
        self.assertEqual(self.says()["Yellow fever"][0], "yes")
        # Kenya was looked for and no official source found: logged, and marked as tried.
        self.assertIn(
            "vaccines asked=KE searches=0 kept=- nothing_found=KE not_finished=- notes=-",
            "\n".join(logs.output),
        )
        self.assertEqual(vaccine_rules.tried(["KE", "IN"], self.robin), {"KE": TODAY})
        self.assertEqual(vaccine_rules.wanted(agent.upcoming(self.robin), self.robin), [])
        trips = {t["visit"].country: t for t in vaccine_checks.trips(self.robin, TODAY)}
        self.assertEqual((trips["KE"]["checked"], trips["KE"]["tried"]), (None, TODAY))
        page = pages.props(self.client, reverse("travel:vaccines"))["trips"]
        kenya = next(t for t in page if t["country"] == "Kenya")
        self.assertEqual((kenya["checked"], kenya["tried"]), ("", "25 Dec 2026"))
        data = {t["country"]: t for t in vaccine_checks.as_data(self.robin)}
        self.assertEqual(
            (data["Kenya"]["looked_up"], data["Kenya"]["nothing_found_on"]), (False, TODAY)
        )

    def test_a_country_that_came_back_as_neither_found_nor_missing_is_asked_again(self):
        def call(prompt, run, **more):
            if more.get("tool", agent.RECORD_TOOL)["name"] == "record_rules":
                return {"vaccines": [], "nothing_found": ["IN"]}  # nothing said of Kenya
            return {"findings": [], "briefs": [], "not_reached": []}

        with mock.patch("travel.agent.call", side_effect=call), self.assertLogs("travel.agent"):
            run = agent.research(self.robin)
        self.assertEqual(vaccine_rules.tried(["KE", "IN"], self.robin), {"IN": TODAY})
        self.assertEqual(vaccine_rules.failed(["KE", "IN"], self.robin), {"KE": TODAY})
        self.assertEqual(vaccine_rules.wanted(agent.upcoming(self.robin), self.robin), ["KE"])
        self.assertEqual(run.not_reached, ["KE"])
        page = pages.props(self.client, reverse("travel:vaccines"))["trips"]
        kenya = next(t for t in page if t["country"] == "Kenya")
        self.assertEqual((kenya["tried"], kenya["failed"]), ("", "25 Dec 2026"))

    def test_one_page_is_one_source_whatever_tracking_hangs_on_it(self):
        page = "https://health.example.org/travel/kenya"
        same = [page, page + "?s_cid=abc", page + "/?utm_source=x&utm_medium=y", page + "?s_cid=z"]
        for address in same:
            self.assertEqual(findings.same_page(address), "health.example.org/travel/kenya")
        # What says which page it is stays.
        self.assertEqual(
            findings.same_page(page + "?id=7&s_cid=a"), findings.same_page(page + "?id=7")
        )
        self.assertNotEqual(findings.same_page(page + "?id=7"), findings.same_page(page + "?id=8"))
        listed = [{"title": "Kenya", "url": u} for u in same]
        self.assertEqual(findings.clean_sources(listed), [{"title": "Kenya", "url": page}])
        self.stay(self.kenya, "2027-07-10")
        self.rules(
            "KE",
            *(
                rule(v, sources=[{"title": "Kenya", "url": u}])
                for v, u in zip(("typhoid", "rabies", "cholera", "polio"), same, strict=True)
            ),
        )
        todo = next(t for t in self.todo() if t.country == "KE")
        self.assertEqual(len(todo.sources), 1)
        self.client.force_login(self.robin)
        shown = pages.props(self.client, reverse("travel:vaccines"))["trips"]
        kenya = next(t for t in shown if t["country"] == "Kenya")
        # That page once, beside the one the whole entry stands on.
        self.assertEqual([s["url"] for s in kenya["sources"]], [page, WHO[0]["url"]])

    def test_a_trip_under_way_is_on_the_page_and_asks_for_no_to_do(self):
        self.stay(self.kenya, "2026-12-20", 8)
        self.rules("KE", rule("typhoid", "required"))
        first = vaccine_checks.trips(self.robin, TODAY)[0]
        self.assertEqual(
            (first["visit"].start.isoformat(), first["under_way"]), ("2026-12-20", True)
        )
        starts = [v.start.isoformat() for v in vaccine_checks.visits(self.robin, TODAY)]
        self.assertNotIn("2026-12-20", starts)  # what the to-do list is written from

    def test_routine_vaccines_are_one_known_entry_however_worded(self):
        kept = self.rules(
            "IN",
            yellow("KE"),
            rule("other", name="Routine vaccines (up to date)"),
            rule("other", name="Routine vaccines up to date"),
            rule("routine"),
        )
        self.assertEqual([r["vaccine"] for r in kept.rules], ["yellow_fever", "routine"])
        self.assertEqual(self.says()["Routine vaccines, up to date"], ("yes", ""))
        self.assertIn('vaccine "routine", once', "\n".join(vaccine_rules.ask(["IN"])))
        # Two kept as free text before there was one are said once, as the known one.
        kept.rules = [rule("other", name=n) for n in ("Routine vaccines (up to date)", "routine")]
        kept.save()
        self.assertEqual(list(self.says()), ["Routine vaccines, up to date"])
        with translation.override("es"):
            self.assertNotIn("Routine", vaccine_rules.label(kept.rules[0]))

    def test_a_required_vaccine_with_only_routine_ones_recommended_may_be_incomplete(self):
        self.rules("IN", yellow("KE"), rule("routine"))
        trip = next(
            t for t in vaccine_checks.trips(self.robin, TODAY) if t["visit"].country == "IN"
        )
        self.assertTrue(trip["incomplete"])
        page = pages.props(self.client, reverse("travel:vaccines"))["trips"]
        self.assertTrue(next(t for t in page if t["country"] == "India")["incomplete"])
        data = {t["country"]: t for t in vaccine_checks.as_data(self.robin)}
        self.assertTrue(data["India"]["list_may_be_incomplete"])
        # With more recommended, or nothing required, there is no reason to think so.
        self.rules("IN", yellow("KE"), rule("routine"), rule("hepatitis_a"))
        self.assertFalse(self.trip("IN")["incomplete"])
        self.rules("IN", rule("routine"))
        self.assertFalse(self.trip("IN")["incomplete"])
        text = "\n".join(vaccine_rules.ask(["IN"]))
        self.assertIn("WHOLE list of the page you cite", text)
        self.assertIn("malaria tablets", text)

    def trip(self, country):
        return next(
            t for t in vaccine_checks.trips(self.robin, TODAY) if t["visit"].country == country
        )

    def test_what_the_page_advises_beside_vaccines_is_kept_as_a_note(self):
        item = {"country": "IN", "rules": [rule()], "sources": WHO}
        vaccine_rules.save(item | {"note": "Malaria tablets are advised for most travellers."})
        self.assertEqual(
            self.trip("IN")["note"], "Malaria tablets are advised for most travellers."
        )
        page = pages.props(self.client, reverse("travel:vaccines"))["trips"]
        self.assertIn("Malaria", next(t for t in page if t["country"] == "India")["note"])

    def test_one_page_cited_twice_counts_once(self):
        twice = [
            {"title": "Made-up advice", "url": "https://health.example.org/nauru.html"},
            {"title": "Made-up advice", "url": "https://www.health.example.org/nauru"},
            {"title": "Another", "url": "https://health.example.org/nauru/entry"},
        ]
        kept = vaccine_rules.save({"country": "IN", "rules": [], "sources": twice})
        self.assertEqual([s["url"][-10:] for s in kept.sources], ["nauru.html", "auru/entry"])
        # One kept before, with both: the page shows it once.
        kept.sources = twice
        kept.save()
        page = pages.props(self.client, reverse("travel:vaccines"))["trips"]
        self.assertEqual(len(next(t for t in page if t["country"] == "India")["sources"]), 2)

    @override_settings(AGENT_ENABLED=True)
    def test_a_look_up_that_broke_off_is_said_and_asked_again(self):
        def call(prompt, run, **more):
            if more.get("tool", agent.RECORD_TOOL)["name"] == "record_rules":
                raise agent.AgentError("The model declined this request.")
            return {"findings": [], "briefs": [], "not_reached": []}

        with mock.patch("travel.agent.call", side_effect=call), self.assertLogs("travel.agent"):
            agent.research(self.robin)
        self.assertEqual(vaccine_rules.tried(["KE", "IN"], self.robin), {})
        self.assertEqual(vaccine_rules.failed(["KE", "IN"], self.robin), {"KE": TODAY, "IN": TODAY})
        self.assertEqual(vaccine_rules.wanted(agent.upcoming(self.robin), self.robin), ["KE", "IN"])
        self.assertEqual((self.trip("KE")["failed"], self.trip("KE")["tried"]), (TODAY, None))
        page = pages.props(self.client, reverse("travel:vaccines"))["trips"]
        self.assertEqual(next(t for t in page if t["country"] == "Kenya")["failed"], "25 Dec 2026")

        # Looked, and ended in the ordinary way with nothing recorded: a try.
        def nothing(prompt, run, **more):
            if more.get("tool", agent.RECORD_TOOL)["name"] == "record_rules":
                raise agent.NothingRecorded("No findings", searched=True)
            return {"findings": [], "briefs": [], "not_reached": []}

        with mock.patch("travel.agent.call", side_effect=nothing), self.assertLogs("travel.agent"):
            agent.research(self.robin)
        self.assertEqual(vaccine_rules.failed(["KE", "IN"], self.robin), {})
        self.assertEqual(set(vaccine_rules.tried(["KE", "IN"], self.robin)), {"KE", "IN"})

    def test_a_trade_site_is_no_source_on_health(self):
        trade = [{"title": "Country guide", "url": "https://www.trade.gov/guides/in-health"}]
        # A requirement that stands on it alone: nothing is kept, and it says why.
        item = {"country": "IN", "rules": [yellow("KE", sources=trade)], "sources": WHO}
        self.assertEqual(vaccine_rules.keep(item), (None, "requirement_unusable"))
        kept = self.rules("IN", yellow("KE", sources=[*trade, *WHO]))
        self.assertEqual(kept.rules[0]["sources"], WHO)
        self.assertIn("Never a trade", "\n".join(vaccine_rules.ask(["IN"])))
        # One stored before, with such a source, is looked up again.
        kept.rules[0]["sources"] = trade
        kept.tried_at = None
        kept.save()
        self.assertIn("IN", vaccine_rules.wanted(agent.upcoming(self.robin), self.robin))

    def test_what_cant_be_relied_on_isnt_kept(self):
        save = vaccine_rules.save
        self.assertIsNone(self.rules("XX", rule()))
        self.assertIsNone(save({"country": "IN", "rules": [], "sources": []}))
        # A requirement without a source: nothing, rather than "asks for nothing".
        self.assertIsNone(self.rules("IN", rule("polio", "required", sources=[])))
        self.assertIsNone(self.rules("IN", rule("potion", "required")))
        kept = self.rules("IN", rule("polio", sources=[]), rule("typhoid"), yellow("KE", "??"))
        self.assertEqual([r["vaccine"] for r in kept.rules], ["typhoid", "yellow_fever"])
        self.assertEqual(kept.rules[1]["from_countries"], ["KE"])
        self.assertEqual(self.rules("IN").rules, [])  # read, and it asks for nothing

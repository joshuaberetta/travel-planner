"""The to-dos and reminders about visas, and that nobody but the traveller
learns from them what they hold. The test clock is 25 Dec 2026, and every name,
place, rule and visa here is made up."""

import json
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.test import Client, override_settings
from django.urls import reverse

from travel import (
    agent,
    agent_rules,
    calendar,
    findings,
    mcp,
    notifications,
    visa,
    visa_checks,
    visa_rules,
)
from travel.models import Finding

from . import pages
from .factories import make_group_trip, make_stop, share
from .test_visa_checks import TODAY
from .test_visa_checks import Base as Checks

NEUTRAL = "A travel document needs a look"


class Base(Checks):
    def setUp(self):
        super().setUp()
        self.passports("AU")

    def todo(self, today=TODAY, start="visa:"):
        agent_rules.sync(self.robin, today)
        found = Finding.objects.filter(user=self.robin, key__startswith=start)
        return list(found.exclude(key__startswith="visa:details").order_by("pk"))

    def one(self, today=TODAY):
        (item,) = self.todo(today)
        return item


class ApplyTests(Base):
    def test_the_item_that_asks_becomes_the_one_that_says_to_apply(self):
        self.stay("TH", "2027-02-20", "2027-03-01")
        asks = self.one()
        self.assertIn("Check whether you need", asks.title)
        self.rule("TH", "AU", latest_days=30, processing_days=10)
        says = self.one()
        self.assertEqual((says.pk, says.key), (asks.pk, asks.key))
        self.assertIn("Apply by 21 Jan 2027 for Thailand", says.title)
        self.assertEqual((says.due, says.urgency), (TODAY + timedelta(27), "soon"))
        self.assertTrue(says.sources)

    def test_when_the_window_opens_and_when_two_weeks_are_left(self):
        self.stay("TH", "2027-06-01", "2027-06-10")
        self.rule("TH", "AU", earliest_days=90, latest_days=30)
        opens, by = visa.date(2027, 3, 3), visa.date(2027, 5, 2)
        self.assertEqual(self.todo(opens - timedelta(1)), [])
        self.assertEqual(self.one(opens).urgency, "soon")
        self.assertEqual(self.one(by - timedelta(15)).urgency, "soon")
        self.assertEqual(self.one(by - timedelta(14)).urgency, "urgent")
        Finding.objects.update(state="done")
        self.assertEqual(self.one(by).state, "done")

    def test_done_early_isnt_brought_back_by_the_calendar(self):
        self.stay("TH", "2027-06-01", "2027-06-10")
        self.rule("TH", "AU", earliest_days=90, latest_days=30)
        self.one(visa.date(2027, 3, 3))
        Finding.objects.update(state="done")
        self.assertEqual(self.one(visa.date(2027, 5, 2)).state, "done")

    def test_nothing_when_nothing_is_needed(self):
        self.stay("TH", "2027-01-20", "2027-02-20")  # long enough to be asked about
        self.assertEqual(len(self.todo()), 1)
        self.rule("TH", "AU", "free", days=60)
        self.assertEqual(self.todo(), [])
        self.rule("TH", "AU", "on_arrival", days=60)
        self.assertEqual(self.todo(), [])
        self.rule("TH", "AU")
        self.visa()
        self.assertEqual(self.todo(), [])

    def test_not_beside_one_that_a_connected_app_saved(self):
        stay = self.stay("TH", "2027-02-01", "2027-02-10")
        self.rule("TH", "AU", latest_days=30)
        self.assertEqual(len(self.todo()), 1)
        saved = {"source": Finding.Source.CONNECTOR, "kind": "entry", "country": "TH"}
        findings.save(self.robin, "th", title="Visa", stay=stay, **saved)
        self.assertEqual(self.todo(), [])

    def test_a_note_about_entering_is_no_proof_that_the_visa_was_looked_up(self):
        stay = self.stay("TH", "2027-02-20", "2027-03-01")
        about = {"kind": "entry", "country": "TH", "stay": stay}
        findings.save(
            self.robin, "agent:th-form", source="agent", title="Fill in the arrival card", **about
        )
        asks = [f for f in self.todo() if "Check whether you need" in f.title]
        self.assertEqual(len(asks), 1)  # no visa rule was found, so it still asks
        # Nor does a connected app's item about something else.
        saved, _new = findings.save(
            self.robin, "th-card", source="connector", title="Arrival card", **about
        )
        self.assertEqual(len([f for f in self.todo() if "Check whether" in f.title]), 1)
        # One about the visa itself does, and so does a rule for their passport.
        saved.title = "E-visa for Thailand: apply online"
        saved.save()
        self.assertEqual([f for f in self.todo() if "Check whether" in f.title], [])
        saved.delete()
        self.rule("TH", "AU", "free", days=30)
        self.assertEqual([f for f in self.todo() if "Check whether" in f.title], [])

    def test_visa_free_with_something_left_open_is_to_check_and_not_fine(self):
        self.stay("FR", "2027-02-01", "2027-02-10")
        self.rule("schengen", "AU", "free", days=90, unsure=True, note="ETIAS may apply")
        trip = self.only()
        self.assertEqual((trip.status, str(trip.says)), ("check", "Visa-free for 90 days"))
        row = visa_checks.row(self.robin, trip, TODAY)
        self.assertEqual(row["status_label"], "Check before you go")
        self.assertIn(
            "A travel authorisation may apply, and its status wasn't confirmed.", row["lines"]
        )
        self.assertIn("ETIAS may apply.", row["lines"])
        item = self.one()
        self.assertIn("check whether a travel authorisation applies", item.title)
        self.assertEqual(item.urgency, "soon")
        self.assertIn("Check the official site before you go.", item.detail)
        # With nothing open it is "Not needed", and there is nothing to do.
        self.rule("schengen", "AU", "free", days=90)
        self.assertEqual(self.only().status, "not_needed")
        self.assertEqual(self.todo(), [])

    def test_check_before_you_go_in_every_place_it_is_said(self):
        self.stay("FR", "2027-02-01", "2027-02-10")
        self.rule("schengen", "AU", "free", days=90, unsure=True, note="ETIAS may apply")
        item = self.one()
        self.assertEqual((item.kind, item.due, item.country), ("entry", None, "FR"))
        self.assertEqual(
            item.detail.splitlines(),
            [
                "A travel authorisation may apply, and its status wasn't confirmed.",
                "ETIAS may apply.",
                "Check the official site before you go.",
            ],
        )
        self.assertTrue(item.sources)
        # The Visas page and the connector say the same, and never "not needed".
        page = pages.props(self.client, reverse("travel:visas"))
        (row,) = [r for r in page["trips"] if r["status"] == "check"]
        self.assertEqual(row["status_label"], "Check before you go")
        listed = self.call("check_visas")["structuredContent"]
        self.assertEqual([t["status"] for t in listed["trips"]], ["check"])
        # Saved again, it is the same item and is not announced twice.
        first = item.fingerprint
        self.assertEqual(self.one().fingerprint, first)
        # Under way, there is nothing left to check before going.
        self.assertEqual(self.todo(TODAY.replace(year=2027, month=2, day=5)), [])
        # Done, it stays done.
        item = self.one()
        item.state = "done"
        item.save()
        self.assertEqual(self.one().state, "done")

    def test_check_before_you_go_for_a_contact_names_nothing(self):
        self.passports("BR", self.ana)
        self.stay("FR", "2027-02-10", "2027-02-15", self.ana)
        self.rule("schengen", "BR", "free", days=90, unsure=True, note="ETIAS may apply")
        item = self.one()
        self.assertEqual((item.title, item.urgency), (NEUTRAL, "soon"))
        self.assertNotIn("ETIAS", item.detail)
        # One that has to be applied for is "needed" whatever is unsure, and says so too.
        self.rule("schengen", "BR", "e_visa", days=90, unsure=True, latest_days=30)
        (trip,) = visa_checks.trips(self.robin, TODAY)
        self.assertEqual(trip.status, "needed")

    def test_one_to_apply_for_that_rests_on_an_older_page_says_so(self):
        self.stay("TH", "2027-02-10", "2027-02-15")
        self.rule("TH", "AU", "eta", latest_days=3, unsure=True, note="From an older embassy page")
        warning = "This couldn't be confirmed on a current official page: check before you apply."
        (trip,) = visa_checks.trips(self.robin, TODAY)
        self.assertEqual(trip.status, "needed")
        self.assertEqual(trip.lines[0], warning)
        self.assertIn(warning, self.one().detail)
        # One that is sure says nothing of it.
        self.rule("TH", "AU", "eta", latest_days=3)
        self.assertNotIn(warning, self.one().detail)
        text = "\n".join(visa_rules.ask([("TH", "AU")]))
        self.assertIn("Also true when all you read is an embassy page or a page with no date", text)
        self.assertIn("never a source, for passport validity", agent.SYSTEM)

    def test_a_visa_free_stay_that_is_too_long(self):
        self.stay("TH", "2027-01-20", "2027-02-20")
        self.rule("TH", "AU", "free", days=30)
        self.assertIn("Visa-free only until 18 Feb 2027", self.one().title)

    def test_the_reminders_of_a_typed_day_stay_as_they_are(self):
        stay = self.stay("TH", "2027-01-05", "2027-01-20")
        self.rule("TH", "AU")
        visa.save_permit(self.robin, stay, self.robin.person, visa.date(2027, 1, 15))
        with override_settings(VISAS_ENABLED=False):
            before = {(f.key, f.title, f.urgency) for f in self.todo()}
        self.assertTrue(before)
        self.assertEqual({(f.key, f.title, f.urgency) for f in self.todo()}, before)

    def test_off_it_is_as_it_was(self):
        self.stay("TH", "2027-02-20", "2027-03-01")
        self.rule("TH", "AU", latest_days=30)
        with override_settings(VISAS_ENABLED=False):
            self.assertIn("Check whether you need", self.one().title)


class HeldTests(Base):
    def setUp(self):
        super().setUp()
        self.rule("TH", "AU", latest_days=30)

    def test_a_visa_that_ends_mid_trip(self):
        self.stay("TH", "2027-05-01", "2027-05-20")
        self.visa(end="2027-05-10")
        item = self.one()
        self.assertEqual((item.title, item.sources), (NEUTRAL, []))
        page = json.dumps(pages.props(self.client, reverse("travel:todo")))
        self.assertIn("ends on 10 May 2027, during this trip", page)
        self.assertIn('"about": "visas"', page)
        address = reverse("travel:todo_detail", args=[item.code])
        detail = json.dumps(pages.props(self.client, address))
        self.assertIn("ends on 10 May 2027, during this trip", detail)
        self.assertIn("/visas/", detail)

    def test_entries_used_up_by_the_trip_before(self):
        self.stay("TH", "2027-02-01", "2027-02-05")
        second = self.stay("TH", "2027-03-01", "2027-03-05")
        self.visa(entries="single")
        self.assertEqual(self.one().stay, second)

    def test_it_doesnt_go_away_on_arrival(self):
        self.stay("TH", "2026-12-20", "2027-02-20")
        self.visa(start="2026-12-01", end="2027-01-20")
        item = self.one()
        self.assertEqual((item.title, item.urgency), (NEUTRAL, "soon"))
        self.assertEqual(self.one(visa.date(2027, 1, 6)).urgency, "urgent")
        page = json.dumps(pages.props(self.client, reverse("travel:todo")))
        self.assertIn("last legal day 20 Jan 2027", page)

    def test_a_contacts_need_is_said_to_the_owner_alone(self):
        self.passports("BR", self.ana)
        self.stay("TH", "2027-02-10", "2027-02-15", self.ana)
        self.rule("TH", "BR", latest_days=30)
        self.assertEqual(self.one().title, NEUTRAL)
        page = json.dumps(pages.props(self.client, reverse("travel:todo")))
        self.assertIn("Ana: Thailand", page)


class NobodyElseTests(Base):
    WORDS = ("embassy-note", "10 May", "2027-05-10", "during this trip", "Tourist ·")

    def setUp(self):
        super().setUp()
        self.trip = self.stay("TH", "2027-05-01", "2027-05-20", visibility="friends")
        self.rule("TH", "AU", latest_days=30)
        self.visa(end="2027-05-10", note="embassy-note")
        self.one()

    def clean(self, text, where):
        for word in self.WORDS:
            self.assertNotIn(word, text, where)

    def tool(self, name, user, channel="mcp:X", **arguments):
        params = {"name": name, "arguments": arguments}
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
        reply = mcp.handle(message, user, {"read", "write", "budget"}, channel)
        self.assertFalse(reply["result"].get("isError"), reply)
        return json.dumps(reply, default=str)

    def test_vee_and_an_app_without_the_permission(self):
        for channel in ("mcp:X", "assistant"):
            for name in ("list_todo", "list_stay_limits", "get_overview"):
                self.clean(self.tool(name, self.robin, channel), (channel, name))
        self.assertIn(NEUTRAL, self.tool("list_todo", self.robin))

    def test_the_research_agent(self):
        stays = agent.upcoming(self.robin)
        text = agent.build_prompt(self.robin, stays, [], TODAY, None, [("TH", "AU")])
        self.clean(text, "prompt")
        self.assertNotIn(NEUTRAL, text)

    def test_a_follower_a_trip_member_and_a_contact_with_an_account(self):
        share(self.robin, self.kit, "full")
        self.ana.linked_user = self.kit
        self.ana.save()
        trip = make_group_trip(self.robin, "Made-up tour", [self.kit])
        make_stop(trip, self.trip.place, visa.date(2027, 5, 1), visa.date(2027, 5, 20))
        self.client.force_login(self.kit)
        for address in (
            reverse("travel:stay_detail", args=[self.trip.code]),
            reverse("travel:dashboard"),
            reverse("travel:todo"),
            reverse("travel:person_detail", args=[self.robin.person.code]),
            reverse("travel:group_trip", args=[trip.code]),
        ):
            answer = self.client.get(address, follow=True)
            self.assertEqual(answer.status_code, 200, address)
            self.clean(answer.content.decode(), address)
            self.assertNotIn(NEUTRAL, answer.content.decode())
        for name in ("get_overview", "list_todo", "list_people"):
            self.clean(self.tool(name, self.kit), name)

    def test_the_calendar_feed(self):
        self.robin.profile.calendar_key = calendar.new_key()
        self.robin.profile.save()
        feed = calendar.token_for(self.robin.profile)
        answer = Client().get(reverse("travel:calendar_feed", args=[feed]))
        self.assertEqual(answer.status_code, 200)
        self.clean(answer.content.decode(), "feed")
        self.assertNotIn(NEUTRAL, answer.content.decode())

    def test_emails_and_notifications_only_say_that_there_is_one(self):
        self.robin.email = "robin@example.org"
        self.robin.save()
        self.stay("JP", "2027-02-01", "2027-02-10")
        self.rule("JP", "AU", "e_visa", latest_days=20)
        agent_rules.sync(self.robin, TODAY)
        with mock.patch("travel.notify.vee.write") as told:
            notifications.send_findings(self.robin, digest=True)
        [message] = mail.outbox
        text = message.subject + message.body + repr(told.call_args)
        self.assertIn(NEUTRAL, text)
        self.clean(text, "email")
        for word in ("Japan", "Thailand", "isa ", "visas.example"):
            self.assertNotIn(word, text)

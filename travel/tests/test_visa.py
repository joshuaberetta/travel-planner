"""Stay limits: the last legal day a traveller typed in, the reminders
before it, day counting across stays, and who may see any of it."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import agent_rules, contacts, mcp, visa
from travel.models import Finding, KnownPerson, KnownPlace, Person, StayPermit

from . import pages
from .factories import follow, make_booking, make_place, make_stay, make_user

TODAY = date(2027, 3, 1)
URGENT, SOON, INFO = Finding.Urgency.URGENT, Finding.Urgency.SOON, Finding.Urgency.INFO


def day(n: int) -> date:
    return TODAY + timedelta(days=n)


class Base(TestCase):
    def setUp(self):
        self.ana = make_user("ana")
        profile = self.ana.profile
        profile.nationalities, profile.passport_expiry = "GB", date(2036, 1, 1)
        profile.save()
        self.cape = make_place("Cape Town", -33.92, 18.42, "ZA")
        self.client.force_login(self.ana)

    def stay(self, place=None, start=10, days=20, person=None, **kw):
        """A stay of `days` days, entry and exit days both counted."""
        return make_stay(
            person or self.ana.person,
            place or self.cape,
            start=day(start),
            end=day(start + days - 1),
            **kw,
        )

    def contact(self, name="Ben", nationalities=""):
        return Person.objects.create(owner=self.ana, name=name, nationalities=nationalities)

    def sync(self, n=0):
        return agent_rules.sync(self.ana, day(n))

    def found(self, start: str):
        return Finding.objects.filter(user=self.ana, key__startswith=start).first()

    def call(self, tool, /, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            self.ana,
            {"read", "write"},
            "mcp:Claude",
        )
        return reply.get("error") or reply["result"]

    def ok(self, tool, /, **arguments):
        result = self.call(tool, **arguments)
        self.assertFalse(result.get("isError") or "code" in result, result)
        return result["structuredContent"]


class NotCheckedTests(Base):
    def test_a_long_stay_with_no_last_day_is_not_checked_never_fine(self):
        stay = self.stay(days=190)
        self.sync()
        f = self.found("visa:unchecked")
        self.assertEqual((f.urgency, f.stay), (SOON, stay))
        self.assertIn("not checked: 190 days in South Africa", f.title)
        pos = visa.for_stay(self.ana, stay)[0]
        self.assertEqual((pos["status"], pos["reason"]), (visa.NOT_CHECKED, "no_rule"))
        for text in (f.title + f.detail, visa.message(self.ana, pos)):
            self.assertNotIn("fine", text.lower())
            self.assertNotIn(" ok", text.lower())

    def test_a_short_stay_is_not_checked_on_its_page_without_a_to_do(self):
        stay = self.stay(days=5)
        self.sync()
        self.assertIsNone(self.found("visa:unchecked"))
        self.assertEqual(visa.for_stay(self.ana, stay)[0]["status"], visa.NOT_CHECKED)

    def test_home_and_ideas_are_left_alone(self):
        self.stay(make_place("London", 51.5, -0.12, "GB"), days=60)
        self.stay(start=100, days=60, status="idea")
        self.sync()
        self.assertFalse(Finding.objects.filter(user=self.ana).exists())

    def test_nothing_is_checked_until_the_details_are_in_and_it_says_so(self):
        profile = self.ana.profile
        profile.nationalities, profile.passport_expiry = "", None
        profile.save()
        stay = self.stay(days=5)
        self.sync()
        f = self.found("visa:details")
        self.assertIn("nothing is checked until then", f.title)
        self.assertNotIn("passport number", f.title)
        self.assertEqual(visa.for_stay(self.ana, stay)[0]["reason"], "no_nationality")
        profile.nationalities = "GB"
        profile.save()
        self.sync()
        self.assertIn("passport expiry", self.found("visa:details").title)
        profile.passport_expiry = date(2036, 1, 1)
        profile.save()
        self.sync()
        self.assertIsNone(self.found("visa:details"))


class LastLegalDayTests(Base):
    def test_it_covers_the_whole_visit_and_only_that_visit(self):
        first = self.stay(start=10, days=10)
        second = self.stay(make_place("Durban", -29.86, 31.02, "ZA"), start=19, days=10)
        later = self.stay(start=200, days=10)
        visa.save_permit(self.ana, second, self.ana.person, day(60))
        for stay in (first, second):
            self.assertEqual(visa.for_stay(self.ana, stay)[0]["status"], visa.ENTERED)
        self.assertEqual(visa.for_stay(self.ana, later)[0]["status"], visa.NOT_CHECKED)
        # Entering it again from the other stay changes the one, not a second.
        visa.save_permit(self.ana, first, self.ana.person, day(61))
        self.assertEqual(StayPermit.objects.count(), 1)

    def test_reminders_at_thirty_fourteen_and_three_days_each_once(self):
        stay = self.stay(start=0, days=100)
        visa.save_permit(self.ana, stay, self.ana.person, day(99))
        make_booking(self.ana, starts_at=datetime(2027, 6, 8, 9, tzinfo=UTC), start_tz="UTC")
        self.sync(0)
        self.assertIsNone(self.found("visa:last"))
        seen = []
        for n, urgency in ((69, SOON), (85, SOON), (96, URGENT)):
            self.assertEqual(self.sync(n), 1, n)  # news once, on the day it comes within range
            f = self.found("visa:last")
            self.assertEqual(f.urgency, urgency)
            self.assertIsNone(f.notified_at)
            seen.append(f.title)
            Finding.objects.filter(pk=f.pk).update(notified_at=datetime.now(UTC))
            self.assertEqual(self.sync(n + 1), 0, n)  # and not again the day after
            self.assertIsNotNone(self.found("visa:last").notified_at)
        self.assertEqual(
            [title.split("(")[1] for title in seen],
            ["within 30 days)", "within 14 days)", "within 3 days)"],
        )

    def test_a_stay_that_runs_past_it_is_urgent_at_once(self):
        stay = self.stay(start=40, days=30)
        visa.save_permit(self.ana, stay, self.ana.person, day(60))
        self.sync()
        f = self.found("visa:over")
        self.assertEqual((f.urgency, f.due), (URGENT, day(60)))
        self.assertIn("9 days after the last legal day", f.detail)

    def test_still_there_after_the_last_day(self):
        stay = self.stay(start=-20, days=40)
        visa.save_permit(self.ana, stay, self.ana.person, day(-2))
        self.sync()
        self.assertEqual(self.found("visa:last").urgency, URGENT)
        self.assertIn("was", self.found("visa:last").title)

    def test_an_extension_moves_the_day_and_starts_the_reminders_again(self):
        stay = self.stay(start=0, days=30)
        permit = visa.save_permit(self.ana, stay, self.ana.person, day(29))
        self.sync(27)
        first = self.found("visa:last")
        self.assertEqual(first.urgency, URGENT)
        Finding.objects.filter(pk=first.pk).update(
            notified_at=datetime.now(UTC), state=Finding.State.DONE
        )
        permit = visa.save_permit(self.ana, stay, self.ana.person, day(50))
        self.assertEqual(
            (permit.last_day, permit.previous_last_day, permit.basis),
            (day(50), day(29), StayPermit.Basis.EXTENSION),
        )
        self.sync(27)
        again = self.found("visa:last")
        self.assertEqual((again.urgency, again.state), (SOON, Finding.State.OPEN))
        self.assertIsNone(again.notified_at)
        self.assertIn("within 30 days", again.title)

    def test_clearing_it_goes_back_to_not_checked(self):
        stay = self.stay(days=40)
        visa.save_permit(self.ana, stay, self.ana.person, day(60))
        visa.save_permit(self.ana, stay, self.ana.person, None)
        self.assertEqual(visa.for_stay(self.ana, stay)[0]["status"], visa.NOT_CHECKED)

    def test_what_is_refused(self):
        stay = self.stay()
        with self.assertRaises(visa.VisaError):
            visa.save_permit(self.ana, stay, self.ana.person, day(0))  # before it begins
        with self.assertRaises(visa.VisaError):  # a document number in the note
            visa.save_permit(self.ana, stay, self.ana.person, day(60), note="visa 5123456789")
        visa.save_permit(self.ana, stay, self.ana.person, day(60), note="tourist stamp, 2027")
        other = make_user("eve")
        with self.assertRaises(visa.VisaError):
            visa.save_permit(self.ana, make_stay(other.person, self.cape), self.ana.person, day(60))
        with self.assertRaises(visa.VisaError):
            visa.traveller(self.ana, other.person.pk)
        self.assertFalse(hasattr(StayPermit, "passport_number"))


class OnwardTravelTests(Base):
    def setUp(self):
        super().setUp()
        self.stay_ = self.stay(start=0, days=20)  # leaves on day 19
        visa.save_permit(self.ana, self.stay_, self.ana.person, day(21))

    def flight(self, local: datetime, zone: str, **kw):
        return make_booking(
            self.ana, starts_at=local.replace(tzinfo=ZoneInfo(zone)), start_tz=zone, **kw
        )

    def test_none_booked_is_said_once_the_day_is_near(self):
        self.sync(0)
        f = self.found("visa:leave")
        self.assertEqual(f.urgency, SOON)
        self.assertIn("No travel booked out of South Africa", f.title)
        self.sync(10)
        self.assertEqual(self.found("visa:leave").urgency, URGENT)

    def test_a_booking_in_time_quiets_it(self):
        self.flight(datetime(2027, 3, 20, 18, 0), "Africa/Johannesburg")
        self.sync(0)
        self.assertIsNone(self.found("visa:leave"))
        self.assertIsNone(self.found("visa:onward"))

    def test_leaving_just_after_midnight_is_a_day_late(self):
        # 00:30 on the 23rd in Cape Town is still the 22nd in UTC: it is the
        # local day that counts, and the last legal day is the 22nd.
        booking = self.flight(datetime(2027, 3, 23, 0, 30), "Africa/Johannesburg")
        self.assertEqual(booking.starts_at.astimezone(UTC).date(), date(2027, 3, 22))
        self.sync(0)
        f = self.found("visa:onward")
        self.assertEqual(f.urgency, URGENT)
        self.assertIn("after the last legal day", f.title)

    def test_leaving_just_before_midnight_is_in_time(self):
        # 23:30 on the 22nd in Auckland is the 22nd there, the 23rd nowhere
        # that matters; in UTC it is still the morning of the 22nd.
        auckland = make_place("Auckland", -36.85, 174.76, "NZ")
        self.stay_.place = auckland
        self.stay_.save()
        self.flight(datetime(2027, 3, 22, 23, 30), "Pacific/Auckland")
        self.sync(0)
        self.assertIsNone(self.found("visa:onward"))
        # And in Honolulu 23:30 on the 22nd is already the 23rd in UTC.
        self.stay_.place = make_place("Honolulu", 21.31, -157.86, "US")
        self.stay_.save()
        Finding.objects.all().delete()
        booking = self.flight(datetime(2027, 3, 22, 23, 30), "Pacific/Honolulu")
        self.assertEqual(booking.starts_at.astimezone(UTC).date(), date(2027, 3, 23))
        self.sync(0)
        self.assertIsNone(self.found("visa:onward"))

    def test_a_booking_for_someone_else_is_not_the_users_way_out(self):
        ben = self.contact()
        booking = self.flight(datetime(2027, 3, 20, 18, 0), "Africa/Johannesburg")
        booking.people.add(ben)
        self.sync(0)
        self.assertIsNotNone(self.found("visa:leave"))


class CalendarTests(Base):
    def test_today_is_the_date_at_the_place(self):
        now = datetime(2027, 3, 1, 10, 30, tzinfo=UTC)
        auckland = make_place("Auckland", -36.85, 174.76, "NZ")
        honolulu = make_place("Honolulu", 21.31, -157.86, "US")
        self.assertEqual(str(visa.zone_of_place(auckland)), "Pacific/Auckland")
        self.assertEqual(str(visa.zone_of_place(honolulu)), "Pacific/Honolulu")
        self.assertEqual(visa.today_at(auckland, now), date(2027, 3, 1))
        self.assertEqual(visa.today_at(honolulu, now), date(2027, 3, 1))
        late = datetime(2027, 3, 1, 11, 30, tzinfo=UTC)  # past midnight in Auckland
        self.assertEqual(visa.today_at(auckland, late), date(2027, 3, 2))
        self.assertEqual(visa.today_at(honolulu, late), date(2027, 3, 1))

    def test_days_left_turn_over_at_local_midnight(self):
        auckland = make_place("Auckland", -36.85, 174.76, "NZ")
        stay = self.stay(auckland, start=-5, days=30)
        visa.save_permit(self.ana, stay, self.ana.person, date(2027, 3, 4))
        visit = visa.visits(self.ana.person, [stay])[0]
        before = visa.position(self.ana, visit, now=datetime(2027, 3, 1, 10, 59, tzinfo=UTC))
        after = visa.position(self.ana, visit, now=datetime(2027, 3, 1, 11, 1, tzinfo=UTC))
        self.assertEqual((before["days_left"], after["days_left"]), (3, 2))

    def test_a_place_with_no_country_gets_a_zone_from_its_longitude(self):
        sea = make_place("At sea", 0, 150, "")
        self.assertEqual(visa.today_at(sea, datetime(2027, 3, 1, 15, tzinfo=UTC)), date(2027, 3, 2))


class RollingWindowTests(Base):
    """90 days in any 180, entry and exit days counted, past stays included."""

    def setUp(self):
        super().setUp()
        self.rule = visa.BY_ZONE["schengen"]
        self.paris = make_place("Paris", 48.85, 2.35, "FR")
        self.berlin = make_place("Berlin", 52.52, 13.40, "DE")
        self.ben = self.contact(nationalities="ZA")

    def count(self, stays, since=TODAY):
        return visa.count(visa.days_in(stays, self.rule), self.rule, since)

    def test_entry_and_exit_days_both_count(self):
        one = self.stay(self.paris, start=0, days=1)
        self.assertEqual(len(visa.days_in([one], self.rule)), 1)
        trip = make_stay(self.ana.person, self.paris, start=day(10), end=day(12))
        self.assertEqual(len(visa.days_in([trip], self.rule)), 3)

    def test_ninety_is_allowed_and_ninety_one_is_over(self):
        ninety = self.stay(self.paris, start=0, days=90)
        self.assertEqual(self.count([ninety]), {"used": 90, "on": day(89), "first_over": None})
        ninety.end_date = day(90)
        self.assertEqual(self.count([ninety])["first_over"], day(90))

    def test_a_shared_changeover_day_counts_once(self):
        a = self.stay(self.paris, start=0, days=10)
        b = self.stay(self.berlin, start=9, days=10)  # arrives the day the other ends
        self.assertEqual(self.count([a, b])["used"], 19)

    def test_past_stays_count_and_drop_out_after_180_days(self):
        past = self.stay(self.paris, start=-100, days=60)  # days -100..-41
        soon = self.stay(self.berlin, start=20, days=40)  # days 20..59
        self.assertEqual(
            self.count([past, soon]), {"used": 100, "on": day(59), "first_over": day(50)}
        )
        # A day later the window (180 days ending day 80) has let go of the
        # first of the old days: -100 is 181 days before 80.
        later = self.stay(self.berlin, start=80, days=1)
        present = visa.days_in([past, later], self.rule)
        self.assertEqual(visa.used_on(present, day(79), self.rule), 60)
        self.assertEqual(visa.used_on(present, day(80), self.rule), 60)  # lost one, gained one
        self.assertEqual(visa.used_on(present, day(139), self.rule), 1)

    def test_days_elsewhere_do_not_count(self):
        self.assertEqual(self.count([self.stay(days=120)])["used"], 0)

    def test_each_traveller_is_counted_on_their_own_passport(self):
        profile = self.ana.profile
        profile.nationalities = "PT"  # moves freely
        profile.save()
        stay = self.stay(self.paris, start=10, days=95)
        stay.companions.add(self.ben)
        self.sync()
        mine, his = visa.for_stay(self.ana, stay)
        self.assertEqual((mine["status"], his["status"]), (visa.NOT_NEEDED, visa.GENERAL))
        f = self.found("visa:rule:schengen-90-180")
        self.assertEqual(f.urgency, URGENT)
        self.assertTrue(f.title.startswith("Ben: Over the 90-day limit in the Schengen area"))
        self.assertTrue(f.sources[0]["url"].startswith("https://eur-lex"))
        self.assertIn("confirm with the official source", f.detail)
        self.assertIn("have not re-read the official source", f.detail)
        self.assertIsNone(self.found("rules:schengen-90-180"))  # nothing for the user

    def test_a_last_legal_day_beats_the_general_rule(self):
        profile = self.ana.profile
        profile.nationalities = "ZA"
        profile.save()
        stay = self.stay(self.paris, start=10, days=120)
        self.sync()
        self.assertEqual(self.found(f"rules:schengen-90-180:{stay.pk}").urgency, URGENT)
        visa.save_permit(self.ana, stay, self.ana.person, day(200), StayPermit.Basis.VISA)
        self.sync()
        self.assertIsNone(self.found(f"rules:schengen-90-180:{stay.pk}"))
        self.assertEqual(visa.for_stay(self.ana, stay)[0]["status"], visa.ENTERED)

    def test_a_contact_with_no_nationality_is_not_checked(self):
        cara = self.contact("Cara")
        stay = self.stay(self.paris, start=10, days=95)
        stay.companions.add(cara)
        self.sync()
        # Not checked, and not nagged about either: a contact is opted in by
        # giving them a nationality.
        [row] = [r for r in visa.for_stay(self.ana, stay) if r["person"].pk == cara.pk]
        self.assertEqual(row["status"], visa.NOT_CHECKED)
        self.assertIsNone(self.found(f"visa:details:{cara.pk}"))
        self.assertIsNone(self.found(f"visa:unchecked:{cara.pk}"))

    def test_with_no_nationality_there_is_one_item_not_one_per_stay(self):
        profile = self.ana.profile
        profile.nationalities = ""
        profile.save()
        self.stay(self.paris, start=10, days=40)
        self.stay(make_place("Tbilisi", 41.71, 44.79, "GE"), start=60, days=40)
        self.sync()
        titles = [f.title for f in Finding.objects.filter(user=self.ana, key__startswith="visa:")]
        self.assertEqual(
            titles, ["Add your nationality and passport expiry: nothing is checked until then"]
        )


class PrivacyTests(Base):
    def setUp(self):
        super().setUp()
        self.ben = self.contact(nationalities="ZA")
        self.stay_ = self.stay(days=40, visibility="friends")
        self.stay_.companions.add(self.ben)
        visa.save_permit(self.ana, self.stay_, self.ana.person, day(60), note="tourist stamp")
        visa.save_permit(self.ana, self.stay_, self.ben, day(45))
        self.url = reverse("travel:stay_detail", args=[self.stay_.code])

    def test_the_owner_sees_each_traveller(self):
        limits = pages.props(self.client, self.url)["limits"]
        self.assertEqual([r["name"] for r in limits["rows"]], ["ana", "Ben"])
        self.assertEqual(limits["rows"][1]["last_legal_day"], day(45).isoformat())

    def test_a_follower_with_full_access_sees_none_of_it(self):
        eve = make_user("eve")
        follow(eve, self.ana, level="full")
        self.client.force_login(eve)
        page = pages.page(self.client, self.url)
        self.assertNotIn("limits", page["props"])
        text = pages.text(page)
        for hidden in (day(60).isoformat(), day(45).isoformat(), "tourist stamp", "last_legal_day"):
            self.assertNotIn(hidden, text)
        self.assertEqual(
            self.client.post(
                reverse("travel:stay_limit", args=[self.stay_.code]),
                {"last_day": day(70).isoformat()},
            ).status_code,
            302,
        )
        self.assertEqual(StayPermit.objects.get(person=self.ana.person).last_day, day(60))
        self.assertFalse(Finding.objects.filter(user=eve).exists())

    def test_a_contacts_nationality_stays_with_whoever_entered_it(self):
        eve = make_user("eve")
        follow(eve, self.ana, level="full")
        people = mcp.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "list_people", "arguments": {}}},
            eve, {"read"}, "mcp:Claude",
        )  # fmt: skip
        self.assertNotIn("nationalities", pages.text(people))
        self.assertNotIn("Ben", pages.text(people))
        mine = self.ok("list_people")
        self.assertEqual(
            [p["nationalities"] for p in mine["people"] if p["name"] == "Ben"], [["ZA"]]
        )

    def test_when_a_contact_joins_their_passport_details_do_not_follow(self):
        ben_user = make_user("ben")
        contacts.link(self.ben, ben_user)
        contacts.share_plans(self.ben)
        self.assertEqual(ben_user.profile.nationalities, "")
        self.assertFalse(StayPermit.objects.filter(person=ben_user.person).exists())
        # What the user entered for Ben stays on the user's private record.
        self.assertEqual(StayPermit.objects.exclude(person=self.ben).count(), 1)


class ConnectorTests(Base):
    def test_read_set_extend_and_clear(self):
        stay = self.stay(days=40)
        row = self.ok("list_stay_limits")["stay_limits"][0]
        self.assertEqual((row["status"], row["last_legal_day"]), ("not_checked", None))
        self.assertIn("Not checked", row["message"])
        out = self.ok("save_stay_limit", stay_id=stay.pk, last_legal_day=day(60).isoformat())
        self.assertEqual(out["stay_limit"]["last_legal_day"], day(60).isoformat())
        out = self.ok(
            "save_stay_limit", stay_id=stay.pk, last_legal_day=day(90).isoformat(), dry_run=True
        )
        self.assertTrue(out["dry_run"])
        self.assertEqual(StayPermit.objects.get().last_day, day(60))
        out = self.ok("save_stay_limit", stay_id=stay.pk, last_legal_day=day(90).isoformat())
        self.assertEqual(out["stay_limit"]["extended_from"], day(60).isoformat())
        self.ok("save_stay_limit", stay_id=stay.pk, last_legal_day=None)
        self.assertFalse(StayPermit.objects.exists())

    def test_a_contact_and_their_nationality(self):
        ben = self.contact()
        stay = self.stay(make_place("Paris", 48.85, 2.35, "FR"), days=40)
        stay.companions.add(ben)
        self.ok("update_contact", id=ben.pk, nationalities=["za"])
        ben.refresh_from_db()
        self.assertEqual(ben.nationality_codes, ["ZA"])
        self.assertTrue(
            self.call("update_contact", id=ben.pk, nationalities=["England"])["isError"]
        )
        rows = self.ok("list_stay_limits", person_id=ben.pk)["stay_limits"]
        self.assertEqual(rows[0]["general_rule"]["days_used"], 40)
        self.assertIsNone(rows[0]["general_rule"]["source_checked"])
        self.ok(
            "save_stay_limit", stay_id=stay.pk, person_id=ben.pk, last_legal_day=day(80).isoformat()
        )
        self.assertEqual(StayPermit.objects.get().person, ben)

    def test_refusals(self):
        stay = self.stay()
        theirs = make_stay(make_user("eve").person, self.cape)
        for args in (
            {"stay_id": theirs.pk, "last_legal_day": day(60).isoformat()},
            {"stay_id": stay.pk, "last_legal_day": day(60).isoformat(), "note": "No. 512345678"},
            {"stay_id": stay.pk},
        ):
            result = self.call("save_stay_limit", **args)
            self.assertTrue(result.get("isError") or "code" in result, result)
        self.assertFalse(StayPermit.objects.exists())
        props = mcp.TOOLS["save_stay_limit"].input_schema["properties"]
        self.assertFalse([name for name in props if "number" in name or "passport" in name])


class PageTests(Base):
    def test_enter_and_clear_from_the_stays_page(self):
        stay = self.stay(days=40)
        url = reverse("travel:stay_limit", args=[stay.code])
        self.client.post(
            url,
            {
                "person": str(self.ana.person.pk),  # as the page's form sends it
                "last_day": day(60).isoformat(),
                "basis": "visa",
                "note": "e-visa",
            },
        )
        permit = StayPermit.objects.get()
        self.assertEqual((permit.last_day, permit.basis, permit.note), (day(60), "visa", "e-visa"))
        row = pages.props(self.client, reverse("travel:stay_detail", args=[stay.code]))["limits"]
        self.assertEqual(row["rows"][0]["status"], "entered")
        self.client.post(url, {"last_day": "not a date"})
        self.assertEqual(StayPermit.objects.get().last_day, day(60))
        self.client.post(url, {"last_day": day(60).isoformat(), "clear": "1"})
        self.assertFalse(StayPermit.objects.exists())


class EntryReminderTests(Base):
    """A visit abroad for which no entry rule is held is said to be unchecked."""

    def setUp(self):
        super().setUp()
        self.london = make_place("London", 51.5, -0.12, "GB")
        self.nationality("ZA")

    def nationality(self, codes):
        self.ana.profile.nationalities = codes
        self.ana.profile.save()

    def reminders(self):
        return list(
            Finding.objects.filter(user=self.ana, key__startswith="visa:entry").order_by("pk")
        )

    def test_one_reminder_that_grows_nearer_and_never_says_none_is_needed(self):
        stay = self.stay(self.london, start=60, days=10)
        self.sync(-31)  # 91 days before
        self.assertEqual(self.reminders(), [])
        self.sync(-30)
        [f] = self.reminders()
        # To do soon from the first day: nothing is known of getting in.
        self.assertEqual((f.kind, f.urgency, f.stay), ("entry", SOON, stay))
        self.assertEqual(
            f.title, "Check whether you need a visa or travel permit for United Kingdom"
        )
        self.assertIn("hasn't checked the entry rules", f.detail)
        self.assertNotIn("not needed", (f.title + f.detail).lower())
        self.assertEqual(self.sync(14), 0)
        self.assertEqual(self.sync(15), 0)  # the same item, and not news again
        self.assertEqual(self.reminders()[0].urgency, SOON)
        self.sync(61)  # there already
        self.assertEqual(self.reminders(), [])

    def test_not_where_a_passport_or_free_movement_covers_it(self):
        spain, cork = make_place("Seville", 37.4, -6, "ES"), make_place("Cork", 51.9, -8.5, "IE")
        for held, place, asked in (
            ("IT", spain, 0),
            ("IT", cork, 0),
            ("IT", self.london, 1),
            ("ZA GB", self.london, 0),
            ("ZA", spain, 1),  # the 90-day count says nothing about getting in
            ("", self.london, 0),  # "add your nationality" is enough
        ):
            with self.subTest(held=held, place=place.name):
                self.ana.person.stays.all().delete()
                Finding.objects.all().delete()
                self.nationality(held)
                self.stay(place, start=60, days=10)
                self.sync()
                self.assertEqual(len(self.reminders()), asked)
        self.nationality("ZA")
        self.ana.profile.home_base = self.london
        self.ana.profile.save()
        self.sync()
        self.assertEqual(self.reminders(), [])

    def test_settled_holds_until_the_stay_moves(self):
        for state in (Finding.State.DONE, Finding.State.DISMISSED):
            with self.subTest(state):
                self.ana.person.stays.all().delete()
                Finding.objects.all().delete()
                stay = self.stay(self.london, start=60, days=10)
                self.sync()
                Finding.objects.update(state=state)
                self.sync(20)  # nearer, so more urgent: still settled
                self.assertEqual([f.state for f in self.reminders()], [state])
                stay.end_date += timedelta(days=1)
                stay.save()
                self.sync(20)
                self.assertEqual([f.state for f in self.reminders()], [state, "open"])

    def test_one_at_a_time_for_a_country_and_one_item_for_a_long_stay(self):
        self.stay(self.london, start=30, days=5)
        second = self.stay(self.london, start=60, days=5)
        self.sync()
        self.assertEqual(len(self.reminders()), 1)
        Finding.objects.filter(key__startswith="visa:entry").update(state="done")
        self.sync()
        self.assertEqual(self.reminders()[1].stay, second)
        self.ana.person.stays.all().delete()
        Finding.objects.all().delete()
        self.stay(self.london, start=30, days=20)
        self.sync()
        self.assertIsNotNone(self.found("visa:unchecked"))
        self.assertEqual(self.reminders(), [])
        Finding.objects.update(state="done")
        self.sync()
        self.assertEqual(self.reminders(), [])

    def test_a_last_legal_day_or_a_saved_entry_finding_replaces_it(self):
        stay = self.stay(self.london, start=30, days=5)
        self.sync()
        self.assertEqual(len(self.reminders()), 1)
        saved = {
            "kind": "entry",
            "title": "Visa needed",
            "sources": [{"title": "Official", "url": "https://example.gov/visa"}],
        }
        self.ok("save_finding", stay_id=stay.pk, **saved)
        self.sync()
        self.assertEqual(self.reminders(), [])
        Finding.objects.all().delete()
        visa.save_permit(self.ana, stay, self.ana.person, day(90))
        self.sync()
        self.assertEqual(self.reminders(), [])

    def test_the_schengen_area_is_one_border(self):
        lisbon = make_place("Lisbon", 38.7, -9.1, "PT")
        seville = make_place("Seville", 37.4, -6, "ES")
        stay = self.stay(lisbon, start=6, days=4)
        self.stay(seville, start=10, days=5)  # one visit
        self.stay(seville, start=40, days=5)  # a later one waits its turn
        self.sync()
        [f] = self.reminders()
        self.assertEqual((f.urgency, f.stay), (SOON, stay))
        self.assertEqual(
            f.title,
            "Check whether you need a visa or travel permit for the Schengen area (Portugal)",
        )
        # The day count is there too, on the stay.
        self.assertEqual(visa.for_stay(self.ana, stay)[0]["status"], visa.GENERAL)
        # Looked up for either country, it is looked up for the area.
        Finding.objects.create(
            user=self.ana, kind="entry", country="ES", source="agent", state="open",
            title="Visa needed", key="x", checked_at=timezone.now(),
        )  # fmt: skip
        self.sync()
        self.assertEqual(self.reminders(), [])

    def test_no_schengen_reminder_with_a_last_legal_day_or_a_home_there(self):
        lisbon = make_place("Lisbon", 38.7, -9.1, "PT")
        stay = self.stay(lisbon, start=6, days=4)
        visa.save_permit(self.ana, stay, self.ana.person, day(20))
        self.sync()
        self.assertEqual(self.reminders(), [])
        StayPermit.objects.all().delete()
        self.sync()
        self.assertEqual(len(self.reminders()), 1)
        self.ana.profile.home_base = make_place("Seville", 37.4, -6, "ES")
        self.ana.profile.save()
        self.sync()
        self.assertEqual(self.reminders(), [])

    def test_a_long_visit_soon_says_entry_too(self):
        self.stay(self.london, start=60, days=20)
        self.sync()
        f = self.found("visa:unchecked")
        self.assertEqual(f.urgency, INFO)
        self.sync(40)
        f = self.found("visa:unchecked")
        self.assertEqual(f.urgency, SOON)
        self.assertIn("Entry and stay limit not checked: 20 days in United Kingdom", f.title)
        self.assertEqual(self.reminders(), [])
        page = str(pages.props(self.client, f"/todo/{f.code}/"))
        self.assertIn("Worked out from your plan on", page)
        self.assertNotIn(", checked ", page)
        self.sync(62)  # there: only the limit is left to look up
        self.assertTrue(self.found("visa:unchecked").title.startswith("Stay limit not checked"))

    def test_a_contact_is_named_and_their_home_is_no_trip_abroad(self):
        cara = self.contact("Cara", "ZA")
        self.nationality("GB")
        self.stay(self.london, start=30, days=5).companions.add(cara)
        self.sync()
        [f] = self.reminders()
        self.assertEqual(
            f.title, "Check whether Cara needs a visa or travel permit for United Kingdom"
        )
        known = KnownPerson.objects.create(owner=self.ana, person=cara)
        KnownPlace.objects.create(known=known, place=self.london)
        self.sync()
        self.assertEqual(self.reminders(), [])

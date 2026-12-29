"""The read-only page of each item: its own link, what it shows and to whom."""

from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import costs, findings, loans, mcp, services
from travel.models import Event, Expense, Finding, KnownPerson, KnownPlace, Person
from travel.models_group import TripTask

from . import pages
from .factories import (
    make_contact,
    make_group_trip,
    make_place,
    make_stay,
    make_stop,
    make_user,
    share,
)

ALL = frozenset({"read", "write", "budget"})
NOTE = "Ask for the quiet side"


class Base(TestCase):
    def setUp(self):
        self.ana, self.bo, self.kit = (make_user(n) for n in ("ana", "bo", "kit"))
        self.stay = make_stay(
            self.ana.person,
            make_place("Porto", 41.15, -8.61, "PT"),
            title="Tile week",
            visibility="friends",
            status="confirmed",
        )
        self.client.force_login(self.ana)

    def url(self, name, *args):
        return reverse(f"travel:{name}", args=args)

    def booking(self, **more):
        day = self.stay.start_date
        return services.save_booking(
            self.ana,
            {
                "kind": "train",
                "title": "Coast line 12",
                "provider": "Coast Rail",
                "reference": "QX7-TEST",
                "origin": "Lisbon",
                "destination": "Porto",
                "starts_at": f"{day}T10:05",
                "start_tz": "Europe/Lisbon",
                "ends_at": f"{day}T13:20",
                "phone": "+351 220 000 000",
                "cost": "42.50",
                "currency": "EUR",
                "notes": NOTE,
                "stay": self.stay.pk,
                **more,
            },
        )

    def expense(self, user=None, **more):
        return Expense.objects.create(
            owner=user or self.ana,
            **{
                "description": "Tile workshop",
                "actual": Decimal("60"),
                "currency": "EUR",
                "date": date(2026, 12, 20),
                "category": "activities",
                **more,
            },
        )

    def see(self, user, url):
        """The page's data for `user`, or None when it isn't there for them."""
        self.client.force_login(user)
        got = self.client.get(url, HTTP_X_PAGE="1")
        if got.status_code == 404:
            return None
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.json()["component"], "Detail")
        return got.json()["props"]

    def facts(self, data) -> dict:
        return {f["label"]: f["value"] for f in data["facts"]}

    def call(self, tool, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            self.ana,
            ALL,
            "mcp:Claude",
        )
        return reply["result"]["structuredContent"]


class BookingTests(Base):
    def test_its_owner_reads_everything_and_edits_from_a_button(self):
        b = self.booking()
        data = self.see(self.ana, self.url("booking_detail", b.code))
        facts = self.facts(data)
        self.assertEqual(facts["Reference"], "QX7-TEST")
        self.assertIn("10:05 WET", facts["Departs"])
        self.assertEqual(facts["Phone"], "+351 220 000 000")
        self.assertEqual(facts["Cost"], "42.50 EUR")
        self.assertEqual(facts["Stay"][0]["url"], self.url("stay_detail", self.stay.code))
        self.assertEqual(data["edit"], self.url("booking_edit", b.code))

    def test_empty_fields_are_left_out(self):
        b = self.booking(phone="", notes="", ends_at="", cost="", currency="", reference="")
        facts = self.facts(self.see(self.ana, self.url("booking_detail", b.code)))
        for label in ("Phone", "Notes", "Arrives", "Cost", "Reference", "Ticket", "Seat or room"):
            self.assertNotIn(label, facts)

    def test_a_follower_with_full_sees_it_without_the_cost(self):
        b = self.booking()
        follow = share(self.ana, self.bo, "full")
        url = self.url("booking_detail", b.code)
        data = self.see(self.bo, url)
        said = pages.text(data)
        self.assertIn(NOTE, said)
        for hidden in ("42.50", "+351", "edit/", "delete/", "money/"):
            self.assertNotIn(hidden, said)
        self.assertIsNone(data["edit"])
        follow.level = "details"
        follow.save()
        self.assertIsNone(self.see(self.bo, url))

    def test_a_group_trip_member_sees_only_what_is_shared_there(self):
        trip = make_group_trip(self.ana, "Tiles together", members=[self.bo])
        b = self.booking(stay="", trip=trip.pk, link="https://example.com/mine")
        url = self.url("booking_detail", b.code)
        self.assertIsNone(self.see(self.bo, url))
        b.shared_with_group = True
        b.save()
        said = pages.text(self.see(self.bo, url))
        self.assertIn("QX7-TEST", said)
        for hidden in ("42.50", "+351", NOTE, "example.com", "edit/"):
            self.assertNotIn(hidden, said)
        self.assertIsNone(self.see(self.kit, url))

    def test_saving_and_leaving_an_edit_come_back_to_it(self):
        b = self.booking()
        here, edit = self.url("booking_detail", b.code), self.url("booking_edit", b.code)
        form = pages.props(self.client, edit)
        self.assertEqual(form["cancel"], here)
        values = {
            k: f["value"] for k, f in form["form"]["fields"].items() if f["value"] not in (None, [])
        }
        got = self.client.post(edit, values | {"seat": "14A"})
        self.assertRedirects(got, here)
        self.assertEqual(self.facts(pages.props(self.client, here))["Seat or room"], "14A")

    def test_home_opens_the_page_and_not_the_form(self):
        now = timezone.now()
        b = self.booking(
            starts_at=(now + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M"),
            start_tz="UTC",
            ends_at="",
        )
        home = pages.props(self.client, self.url("dashboard"))
        self.assertEqual(
            home["handovers"][0]["items"][0]["url"], self.url("booking_detail", b.code)
        )


class EventTests(Base):
    def setUp(self):
        super().setUp()
        self.event = Event.objects.create(
            person=self.ana.person,
            stay=self.stay,
            title="Tile fair",
            start_date=self.stay.start_date,
            end_date=self.stay.start_date,
            notes=NOTE,
        )
        self.link = self.url("event_detail", self.event.code)

    def test_each_level_sees_what_it_sees_elsewhere(self):
        self.assertIn(NOTE, pages.text(self.see(self.ana, self.link)))
        follow = share(self.ana, self.bo, "location")
        self.assertIsNone(self.see(self.bo, self.link))
        follow.level = "details"
        follow.save()
        data = self.see(self.bo, self.link)
        self.assertEqual(data["title"], "Tile fair")
        self.assertNotIn(NOTE, pages.text(data))
        self.assertNotIn("Visible to", self.facts(data))
        self.assertIsNone(data["edit"])
        follow.level = "full"
        follow.save()
        self.assertIn(NOTE, pages.text(self.see(self.bo, self.link)))
        self.assertIsNone(self.see(self.kit, self.link))

    def test_deleting_goes_back_to_the_stay(self):
        data = self.see(self.ana, self.link)
        got = self.client.post(data["delete"]["url"], {"next": data["delete"]["next"]})
        self.assertRedirects(got, self.url("stay_detail", self.stay.code))


class OwnThingsTests(Base):
    """What only its owner ever opens."""

    def alone(self, link):
        data = self.see(self.ana, link)
        self.assertTrue(data["only_you"])
        share(self.ana, self.bo, "full")
        for other in (self.bo, self.kit):
            self.assertIsNone(self.see(other, link))
        self.client.logout()
        got = self.client.get(link)
        self.assertEqual(got.status_code, 302)
        self.assertIn("/accounts/login/", got["Location"])
        return data

    def test_a_cost(self):
        e = self.expense(
            is_work=True, work_for="Tile guild", claim="claimed", notes=NOTE, stay=self.stay
        )
        e.split_with.add(make_contact(self.ana, "Sam"))
        data = self.alone(self.url("expense_detail", e.code))
        facts = self.facts(data)
        self.assertEqual(facts["Spent"], "60.00 EUR")
        self.assertEqual(facts["Paid back by"], "Tile guild")
        self.assertEqual(facts["Split"], ["You: 30.00 EUR", "Sam: 30.00 EUR"])

    def test_a_cost_comes_back_to_its_page_after_a_change(self):
        e = self.expense()
        here, edit = self.url("expense_detail", e.code), self.url("expense_edit", e.code)
        form = pages.props(self.client, edit)
        self.assertEqual(form["cancel"], here)
        got = self.client.post(
            edit,
            {
                "description": "Tile class",
                "category": "activities",
                "date": "2026-12-20",
                "actual": "61",
                "currency": "EUR",
                "split_mode": "equal",
            },
        )
        self.assertRedirects(got, here)

    def test_a_step_of_ones_own(self):
        f = findings.save_own(
            self.ana, title="Book the kiln", due=None, detail=NOTE, stay=self.stay
        )
        here = self.url("todo_detail", f.code)
        data = self.alone(here)
        self.assertEqual(self.facts(data)["Your note"], NOTE)
        self.client.force_login(self.ana)
        self.assertEqual(pages.props(self.client, data["edit"])["next"], here)
        done = data["actions"][0]
        self.assertRedirects(self.client.post(done["post"], {"next": done["next"]}), here)
        self.assertEqual(pages.props(self.client, here)["pills"], ["Done"])

    def test_something_worked_out_for_them_has_no_edit(self):
        f = Finding.objects.create(
            user=self.ana,
            key="agent:x",
            source="agent",
            title="Bring an adapter",
            checked_at=timezone.now(),
            sources=[{"title": "Plugs", "url": "https://example.com/plugs"}],
        )
        data = self.alone(self.url("todo_detail", f.code))
        self.assertIsNone(data["edit"])
        self.assertIsNone(data["delete"])

    def test_a_contact(self):
        sam = make_contact(self.ana, "Sam")
        sam.notes = NOTE
        sam.save()
        record = KnownPerson.objects.create(
            owner=self.ana, person=sam, reach_out="+351 220 000 001"
        )
        KnownPlace.objects.create(known=record, place=self.stay.place)
        data = self.alone(self.url("person_detail", sam.code))
        self.assertEqual(self.facts(data)["Where they're based"], ["Porto, PT"])
        self.assertEqual(self.facts(data)["Notes"], NOTE)
        self.assertEqual(data["edit"], self.url("contact_edit", sam.pk))

    def test_the_one_who_left_has_no_page(self):
        gone = Person.objects.create(owner=self.ana, name="Someone who left", left=True)
        self.assertIsNone(self.see(self.ana, self.url("person_detail", gone.code)))

    def test_money_lent(self):
        loan = loans.save(self.ana, to="Sam", amount=Decimal("90"), currency="EUR")
        loans.repay(self.ana, loan, Decimal("30"), "2026-12-21", "")
        data = self.alone(self.url("loan_detail", loan.code))
        self.assertEqual(self.facts(data)["Still owed to you"], "60.00 EUR")
        self.client.force_login(self.ana)
        # The link from before still opens the form.
        self.assertEqual(self.client.get(self.url("loan_edit", loan.pk)).status_code, 200)

    def test_notes_on_someone_followed_are_each_followers_own(self):
        share(self.bo, self.ana, "details")
        share(self.bo, self.kit, "details")
        KnownPerson.objects.create(owner=self.ana, person=self.bo.person, how_known=NOTE)
        link = self.url("person_detail", self.bo.person.code)
        self.assertIn(NOTE, pages.text(self.see(self.ana, link)))
        self.assertNotIn(NOTE, pages.text(self.see(self.kit, link)))
        self.assertIsNone(self.see(self.bo, link))


class GroupTests(Base):
    def setUp(self):
        super().setUp()
        self.trip = make_group_trip(self.ana, "Tiles together", [self.bo])

    def test_everyone_on_the_trip_opens_them_and_nobody_else(self):
        stop = make_stop(self.trip, notes=NOTE)
        task = TripTask.objects.create(trip=self.trip, title="Find a kiln", notes=NOTE)
        me = costs.people(self.trip)[0]
        cost = costs.save_cost(
            self.ana,
            self.trip,
            {
                "description": "Clay",
                "amount": Decimal("20"),
                "currency": "EUR",
                "date": date(2026, 12, 20),
                "category": "other",
                "paid_by": me.pk,
                "split": "equal",
                "parts": {m.pk: None for m in costs.people(self.trip)},
            },
        )
        for name, pk in (
            ("group_stop", stop.pk),
            ("group_task", task.pk),
            ("group_cost", cost.pk),
        ):
            with self.subTest(name):
                link = self.url(name, self.trip.code, pk)
                self.assertEqual(
                    self.see(self.ana, link)["edit"], self.url(f"{name}_edit", self.trip.code, pk)
                )
                self.assertIsNotNone(self.see(self.bo, link))
                self.assertIsNone(self.see(self.kit, link))


class ConnectorTests(Base):
    def opens(self, link):
        """A full link, and there is a page to read behind it."""
        self.assertTrue(link.startswith("http"), link)
        path = "/" + link.split("/", 3)[3]
        self.assertIsNotNone(self.see(self.ana, path))
        return path

    def test_what_it_adds_and_changes_comes_with_its_link(self):
        got = self.call(
            "add_expense", description="Clay", actual=12, currency="EUR", date="2026-12-20"
        )
        path = self.opens(got["item"]["url"])
        got = self.call("add_expense", id=got["id"], notes=NOTE)
        self.assertTrue(got["item"]["url"].endswith(path))
        for name, arguments, at in (
            (
                "add_booking",
                {"kind": "train", "starts_at": "2027-01-15T10:05", "start_tz": "UTC"},
                "item",
            ),
            (
                "add_event",
                {"title": "Fair", "start": "2027-01-16", "stay_id": self.stay.pk},
                "item",
            ),
            ("save_finding", {"own_step": True, "title": "Book the kiln"}, "saved"),
            ("add_contact", {"name": "Sam"}, "person"),
        ):
            with self.subTest(name):
                got = self.call(name, **arguments)
                self.opens(got[at]["url"])

    def test_a_dry_run_gives_no_link_to_a_page_that_is_not_there(self):
        got = self.call(
            "add_expense",
            description="Clay",
            actual=12,
            currency="EUR",
            date="2026-12-20",
            dry_run=True,
        )
        self.assertIsNone(got["item"]["url"])

    def test_lists_carry_them_too(self):
        findings.save_own(self.ana, title="Book the kiln", due=None, detail="")
        make_contact(self.ana, "Sam")
        self.opens(self.call("list_todo")["findings"][0]["url"])
        sam = next(p for p in self.call("list_people")["people"] if p["name"] == "Sam")
        self.opens(sam["url"])
        self.booking()
        self.opens(self.call("list_bookings")["bookings"][0]["url"])

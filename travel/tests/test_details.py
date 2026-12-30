"""The read-only page of each item: its own link, what it shows and to whom."""

import json
from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import access, calendar, costs, findings, loans, mcp, pots, services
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

    def test_a_venue_opens_in_maps_with_the_town_it_is_in(self):
        def link(user, b):
            data = self.see(user, self.url("booking_detail", b.code))
            return next(f["url"] for f in data["facts"] if f["label"] == "Where")

        search = "https://www.google.com/maps/search/?api=1&query="
        table = {"kind": "restaurant", "origin": "", "stay": self.stay.pk}
        b = self.booking(**table, destination="Casa Inventada")
        self.assertEqual(link(self.ana, b), f"{search}Casa%20Inventada%2C%20Porto%2C%20Portugal")
        b = self.booking(
            **table, reference="OTHER-1", destination="Casa Inventada, Porto, Portugal"
        )
        self.assertEqual(link(self.ana, b), f"{search}Casa%20Inventada%2C%20Porto%2C%20Portugal")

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

    def test_the_manage_link_is_its_owners_alone(self):
        manage = "https://example.com/manage/QX"
        trip = make_group_trip(self.ana, "Tiles together", members=[self.kit])
        lia = make_user("lia")
        b = self.booking(link=manage, trip=trip.pk)
        b.shared_with_group = True
        b.save()
        share(self.ana, self.bo, "full")
        share(self.ana, lia, "details")
        urls = [
            self.url("booking_detail", b.code),
            self.url("stay_detail", self.stay.code),
            self.url("group_trip", trip.code) + "?tab=bookings",
            self.url("dashboard"),
            self.url("bookings"),
        ]

        def seen(user):
            """All each page says to them, and all the connector does."""
            self.client.force_login(user)
            out = [self.client.get(u, HTTP_X_PAGE="1").content.decode() for u in urls]
            out += [self.client.get(u).content.decode() for u in urls]
            for tool, arguments in (
                ("get_item", {"kind": "stay", "id": self.stay.pk}),
                ("get_item", {"kind": "booking", "id": b.pk}),
                ("search", {"query": "Coast"}),
                ("list_bookings", {}),
                ("get_group_trip", {"code": trip.code}),
                ("get_overview", {}),
            ):
                body = {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": tool, "arguments": arguments},
                }
                out.append(json.dumps(mcp.handle(body, user, ALL, "mcp:Claude")))
            return out

        mine = seen(self.ana)
        self.assertIn(manage, mine[0])
        self.assertIn(manage, mine[1])
        self.assertIn(manage, mine[11])  # get_item on the booking
        for user in (self.bo, lia, self.kit):
            for said in seen(user):
                self.assertNotIn(manage, said, user)
        # A follower with Full still has the rest of it, the reference included.
        theirs = seen(self.bo)
        for said in (theirs[0], theirs[1], theirs[10]):
            self.assertIn("QX7-TEST", said)
            self.assertNotIn("42.50", said)
        for page in theirs[:2]:
            self.assertIn(NOTE, page)
        # Details shows no booking; the group trip shows its reference.
        self.assertFalse([s for s in seen(lia) if "QX7-TEST" in s])
        self.assertIn("QX7-TEST", seen(self.kit)[2])

    def test_no_feed_or_connector_answer_gives_a_follower_the_manage_link(self):
        manage = "https://example.com/manage/QX"
        trip = make_group_trip(self.ana, "Tiles together", members=[self.bo])
        b = self.booking(link=manage, trip=trip.pk)
        b.shared_with_group = True
        b.save()
        share(self.ana, self.bo, "full")
        # The calendar, with everything it can hold turned on.
        prof = self.bo.profile
        prof.calendar_key = calendar.new_key()
        prof.calendar_include_following = prof.calendar_include_bookings = True
        prof.save()
        self.client.logout()
        ics = self.client.get(self.url("calendar_feed", calendar.token_for(prof)))
        ics = ics.content.decode().replace("\r\n ", "")  # long lines are folded
        self.assertIn("Tile week", ics)
        self.assertNotIn("example.com/manage", ics)
        # Every tool that only reads, asked about everything of hers.
        known = {
            "id": b.pk,
            "stay": self.stay.pk,
            "code": trip.code,
            "trip": trip.code,
            "person": self.ana.person.pk,
            "query": "Coast",
            "place": "Porto",
            "date": str(self.stay.start_date),
        }

        more = {
            "get_item": [
                {"kind": "booking", "id": b.pk},
                {"kind": "stay", "id": self.stay.pk},
                {"kind": "trip", "id": trip.pk},
            ],
            "who_is_near": [{"stay_id": self.stay.pk}],
            "who_is_along": [{"stay_ids": [self.stay.pk]}],
        }

        def answers(user):
            out = {}
            for tool in mcp.TOOLS.values():
                if not tool.read_only or tool.scope not in ("read", "budget"):
                    continue
                needs = tool.input_schema.get("required", [])
                asked = more.get(tool.name) or [{k: known[k] for k in needs if k in known}]
                for arguments in asked:
                    body = {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": tool.name, "arguments": arguments},
                    }
                    out[tool.name] = out.get(tool.name, "") + json.dumps(
                        mcp.handle(body, user, ALL, "mcp:Claude")
                    )
            return out

        theirs = answers(self.bo)
        for name, said in theirs.items():
            self.assertNotIn("example.com/manage", said, name)
        # It is the link that is left out, not the booking; and its owner has it.
        self.assertIn("QX7-TEST", theirs["get_item"])
        self.assertIn("QX7-TEST", theirs["get_group_trip"])
        hers = answers(self.ana)
        for name in ("get_item", "list_bookings"):
            self.assertIn(manage, hers[name])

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

    def test_its_place_opens_in_maps_by_name(self):
        self.event.place = make_place("Azulejo Hall", 41.15, -8.61, "PT")
        self.event.place.city = "Porto"
        self.event.place.save()
        self.event.save()
        facts = self.see(self.ana, self.link)["facts"]
        self.assertEqual(
            next(f["url"] for f in facts if f["label"] == "Where").split("query=")[1],
            "Azulejo%20Hall%2C%20Porto%2C%20Portugal",
        )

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


class FollowUpTests(Base):
    """What trying the pages with several accounts showed."""

    def cost(self, trip, **more):
        everyone = costs.people(trip)
        return costs.save_cost(
            self.ana,
            trip,
            {
                "description": "Clay",
                "amount": Decimal("30"),
                "currency": "EUR",
                "date": date(2026, 12, 20),
                "category": "other",
                "paid_by": everyone[0].pk,
                "split": "equal",
                "parts": {m.pk: None for m in everyone},
                **more,
            },
        )

    def event(self, **more):
        day = self.stay.start_date
        return Event.objects.create(
            **{
                "person": self.ana.person,
                "stay": self.stay,
                "title": "Tile fair",
                "start_date": day,
                "end_date": day,
                "notes": NOTE,
                **more,
            }
        )

    def test_an_event_says_who_really_sees_it(self):
        inside = self.event()  # left at "Only me", in a stay followers see
        alone = self.event(stay=None)
        share(self.ana, self.bo, "full")
        share(self.ana, self.kit, "details")
        data = self.see(self.ana, self.url("event_detail", inside.code))
        self.assertEqual(self.facts(data)["Who sees this"], ["bo, with your notes", "kit"])
        self.assertFalse(data["only_you"])
        self.assertNotIn(
            "Who sees this",
            self.facts(self.see(self.bo, self.url("event_detail", inside.code))),
        )
        data = self.see(self.ana, self.url("event_detail", alone.code))
        self.assertEqual(self.facts(data)["Who sees this"], ["Only you"])
        self.assertTrue(data["only_you"])
        self.stay.visibility = "private"
        self.stay.save()
        data = self.see(self.ana, self.url("event_detail", inside.code))
        self.assertTrue(data["only_you"])
        self.assertIsNone(self.see(self.bo, self.url("event_detail", inside.code)))

    def test_those_named_are_those_it_opens_for(self):
        event = self.event()
        lia = make_user("lia")
        for user, level in ((self.bo, "full"), (self.kit, "location"), (lia, "details")):
            share(self.ana, user, level)
        named = {f.follower_id for f, _level in access.event_viewers(event)}
        for user in (self.bo, self.kit, lia):
            opens = self.see(user, self.url("event_detail", event.code)) is not None
            self.assertEqual(opens, user.pk in named, user)

    def test_the_connector_says_who_sees_an_event(self):
        event = self.event()
        share(self.ana, self.bo, "full")
        got = self.call("get_item", kind="event", id=event.pk)
        self.assertEqual(got["seen_by"], [{"name": self.bo.person.name, "level": "full"}])
        theirs = services.event_detail(self.bo, event.pk)
        self.assertNotIn("seen_by", theirs)

    def test_whoever_has_a_task_ticks_it_off_on_its_page(self):
        trip = make_group_trip(self.ana, "Tiles together", members=[self.bo])
        task = TripTask.objects.create(
            trip=trip, title="Find a kiln", created_by=self.ana, assignee=self.bo
        )
        here = self.url("group_task", trip.code, task.pk)
        data = self.see(self.bo, here)
        self.assertIsNone(data["edit"])
        self.assertIsNone(data["delete"])
        (tick,) = data["actions"]
        got = self.client.post(tick["post"], {**tick["data"], "next": tick["next"]})
        self.assertRedirects(got, here)
        data = self.see(self.bo, here)
        self.assertEqual(data["pills"], ["Done"])
        self.assertEqual(data["actions"][0]["label"], "Not done after all")

    def test_delete_works_from_each_page_that_can_be_changed(self):
        trip = make_group_trip(self.ana, "Tiles together", members=[self.bo])
        stop = make_stop(trip, make_place("Porto", 41.15, -8.61, "PT"))
        cost = self.cost(trip)
        loan = loans.save(
            self.ana, to="Kiln club", amount="50", currency="EUR", day="2026-12-01", note=""
        )
        for page in (
            self.url("group_stop", trip.code, stop.pk),
            self.url("group_cost", trip.code, cost.pk),
            self.url("loan_detail", loan.code),
        ):
            with self.subTest(page):
                gone = self.see(self.ana, page)["delete"]
                got = self.client.post(gone["url"], {**gone["data"], "next": gone["next"]})
                self.assertEqual(got.status_code, 302)
                self.assertIsNone(self.see(self.ana, page))

    def test_a_pot_cost_says_what_it_counts_as_and_opens_from_money(self):
        pot = pots.create(self.ana, "Flat")
        pot.pot_currency = "EUR"
        pot.save()
        cost = self.cost(pot, currency="GBP", charged=(Decimal("36"), "EUR"))
        page = self.url("group_cost", pot.code, cost.pk)
        self.assertIn("36.00 EUR", self.facts(self.see(self.ana, page))["In the pot"])
        rows = pages.props(self.client, self.url("money") + "?year=2026")["rows"]
        self.assertEqual([r["url"] for r in rows], [page])

    def test_a_new_contact_leads_to_their_page(self):
        got = self.client.post(self.url("contact_create"), {"name": "Sam", "colour": "#1f6f8b"})
        sam = Person.objects.get(name="Sam")
        self.assertIn("?new=1", got["Location"])
        data = pages.props(self.client, got["Location"])
        self.assertTrue(data["new"])
        self.assertEqual(data["back"], self.url("person_detail", sam.code))
        got = self.client.post(
            got["Location"],
            {
                "add_place": "1",
                "kp-scope": "city",
                "kp-place_name": "Porto",
                "kp-place_city": "Porto",
                "kp-place_country": "PT",
                "kp-place_lat": "41.15",
                "kp-place_lng": "-8.61",
            },
        )
        self.assertRedirects(got, self.url("person_detail", sam.code))

    def test_late_check_out_has_its_zone_and_the_source_shows(self):
        b = self.booking(
            kind="lodging",
            late_checkout="yes",
            late_checkout_time="14:00",
            source="A forwarded email",
        )
        facts = self.facts(self.see(self.ana, self.url("booking_detail", b.code)))
        self.assertIn("until 14:00 WET", " ".join(facts["Arriving and leaving"]))
        self.assertEqual(facts["Where it comes from"], "A forwarded email")
        share(self.ana, self.bo, "full")
        theirs = self.facts(self.see(self.bo, self.url("booking_detail", b.code)))
        self.assertNotIn("Where it comes from", theirs)

    def test_sums_read_one_way_in_arabic(self):
        self.ana.profile.language = "ar"
        self.ana.profile.save()
        e = self.expense()
        data = self.see(self.ana, self.url("expense_detail", e.code))
        big = next(f["value"] for f in data["facts"] if f["kind"] == "big")
        self.assertEqual(big, "\u200f60.00 EUR")

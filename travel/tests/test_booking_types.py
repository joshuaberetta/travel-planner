"""Bookings by type, on their page and through the connector. The test clock is
25 Dec 2026, 12:00 UTC; every name and place here is made up."""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import booking_types, mcp
from travel.models import Booking

from . import pages
from .factories import make_booking, make_user, share


class BookingTypesTests(TestCase):
    def setUp(self):
        self.robin = make_user("robin")
        self.url = reverse("travel:bookings")
        self.client.force_login(self.robin)

    def one_of_each(self):
        for kind in Booking.Kind.values:
            make_booking(self.robin, kind=kind, title=f"A {kind}")

    def page(self, kind=""):
        return pages.props(self.client, self.url + (f"?type={kind}" if kind else ""))

    def test_every_kind_is_in_one_type(self):
        inside = [k for key in booking_types.TYPES for k in booking_types.kinds(key)]
        self.assertEqual(sorted(inside), sorted(Booking.Kind.values))

    def test_each_type_shows_its_own(self):
        self.one_of_each()
        self.assertEqual([k["key"] for k in self.page()["types"]], list(booking_types.TYPES))
        for key in booking_types.TYPES:
            page = self.page(key)
            self.assertEqual(page["type"], key)
            self.assertEqual(
                {b["kind"] for b in page["upcoming"]}, set(booking_types.kinds(key)), key
            )
        # Something else in the address shows them all.
        self.assertEqual(len(self.page("boats")["upcoming"]), len(Booking.Kind.values))

    def test_only_types_in_use_are_offered_and_none_for_a_single_one(self):
        make_booking(self.robin, kind="train", title="Morning train")
        self.assertEqual(self.page()["types"], [])
        # One that is over counts too.
        long_ago = timezone.now() - timedelta(days=90)
        make_booking(self.robin, kind="restaurant", title="Old table", starts_at=long_ago)
        self.assertEqual([k["key"] for k in self.page()["types"]], ["transport", "restaurants"])
        # An old bookmark for a type with nothing in it: still there, and empty.
        page = self.page("car")
        self.assertEqual((page["upcoming"], page["past"], page["past_total"]), ([], [], 0))
        self.assertIn("car", [k["key"] for k in page["types"]])

    def test_past_is_filtered_before_it_is_paged(self):
        start = timezone.now() - timedelta(days=400)
        for n in range(80):
            make_booking(
                self.robin,
                kind="lodging" if n % 2 else "train",
                title=f"No {n}",
                starts_at=start + timedelta(days=n),
            )
        page = self.page("stays")
        self.assertEqual((len(page["past"]), page["past_total"]), (30, 40))
        self.assertEqual({b["kind"] for b in page["past"]}, {"lodging"})
        more = pages.props(self.client, page["pager"]["next"].split("#")[0])
        self.assertEqual((more["type"], len(more["past"])), ("stays", 10))
        self.assertEqual({b["kind"] for b in more["past"]}, {"lodging"})

    def test_a_new_booking_starts_as_the_type_where_that_is_one_kind(self):
        self.one_of_each()
        self.assertTrue(self.page("restaurants")["add_url"].endswith("?kind=restaurant"))
        form = pages.props(self.client, self.page("restaurants")["add_url"])["form"]
        self.assertEqual(form["fields"]["kind"]["value"], "restaurant")
        self.assertNotIn("?", self.page("transport")["add_url"])

    def test_a_free_cancellation_shows_only_while_it_is_ahead(self):
        now = timezone.now()
        make_booking(self.robin, title="Ahead", cancel_by=now + timedelta(days=2))
        make_booking(self.robin, title="Gone", cancel_by=now - timedelta(days=2))
        ahead = {b["name"]: b["cancel_ahead"] for b in self.page()["upcoming"]}
        self.assertEqual(ahead, {"Ahead": True, "Gone": False})

    def test_someone_who_follows_sees_none_of_them_here(self):
        self.one_of_each()
        sam = make_user("sam")
        share(self.robin, sam, "full")
        self.client.force_login(sam)
        for key in ("", "stays"):
            page = self.page(key)
            self.assertEqual((page["upcoming"], page["past"]), ([], []))
        self.assertEqual(self.page()["types"], [])
        self.assertEqual(self.ask(sam, type="stays")["bookings"], [])

    def ask(self, user, **arguments):
        answer = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "list_bookings", "arguments": arguments},
            },
            user,
            {"read", "budget"},
        )
        return answer["result"].get("structuredContent") if "result" in answer else answer["error"]

    def test_a_new_booking_starts_as_the_type_looked_at(self):
        self.one_of_each()
        add = reverse("travel:booking_create")
        starts = {"transport": "", "activities": "?kind=experience", "car": "?kind=car"}
        for key, kind in starts.items():
            self.assertEqual(self.page(key)["add_url"], add + kind, key)
        self.assertEqual(self.page()["add_url"], add)
        form = pages.props(self.client, self.page("activities")["add_url"])
        self.assertIn('"experience"', str(form).replace("'", '"'))

    def test_a_dinner_with_no_end_is_on_until_the_same_hour_everywhere(self):
        now = timezone.now()
        for hours, title in ((1, "Began an hour ago"), (5, "Began five hours ago")):
            make_booking(
                self.robin,
                kind="restaurant",
                title=title,
                starts_at=now - timedelta(hours=hours),
                ends_at=None,
            )
        page = self.page()
        self.assertEqual([b["label"] for b in page["upcoming"]], ["Began an hour ago"])
        self.assertEqual([b["label"] for b in page["past"]], ["Began five hours ago"])
        found = self.ask(self.robin)["bookings"]
        self.assertEqual([b["title"] for b in found], ["Began an hour ago"])

    def test_the_connector_has_the_same_types(self):
        self.one_of_each()
        now = timezone.now()
        for kind in ("car", "lodging"):  # both end tomorrow
            make_booking(
                self.robin,
                kind=kind,
                title="Ends soon",
                starts_at=now - timedelta(days=2),
                ends_at=now + timedelta(days=1),
            )
        self.assertEqual(len(self.ask(self.robin)["bookings"]), len(Booking.Kind.values) + 2)
        self.assertEqual(len(self.ask(self.robin)["handovers"]), 2)
        for key in booking_types.TYPES:
            found = self.ask(self.robin, type=key)["bookings"]
            self.assertEqual({b["kind"] for b in found}, set(booking_types.kinds(key)), key)
        self.assertEqual(len(self.ask(self.robin, type="car")["handovers"]), 1)
        self.assertNotIn("bookings", self.ask(self.robin, type="boats") or {})

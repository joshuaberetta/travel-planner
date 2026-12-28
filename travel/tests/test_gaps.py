"""Small gaps after D1-D3: loose events in trips, bookings in the calendar
feed, undo relinking a stay's bookings, and settling up splits."""

from datetime import UTC, timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import calendar, money, present, services, trips
from travel.access import Level
from travel.models import Booking, Change, Event, Expense, Trip

from .factories import make_contact, make_place, make_stay, make_user
from .pages import props


class GapTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.d = timezone.localdate() + timedelta(days=20)
        self.stay = make_stay(
            self.jody.person,
            make_place("London", 51.5, -0.12, "GB"),
            self.d,
            self.d + timedelta(days=3),
            title="Forum",
        )
        self.trip = Trip.objects.create(owner=self.jody, title="UK")
        self.client.force_login(self.jody)
        patcher = mock.patch.object(money, "_fetch", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def event_data(self, **extra):
        return {
            "person": self.jody.person.pk,
            "title": "Day trip to Bath",
            "start_date": (self.d + timedelta(days=5)).isoformat(),
            "end_date": (self.d + timedelta(days=5)).isoformat(),
            "category": "personal",
            "visibility": "private",
            "trip": self.trip.pk,
            **extra,
        }

    def test_loose_event_joins_trip(self):
        self.client.post(reverse("travel:event_create"), self.event_data())
        event = Event.objects.get()
        self.assertEqual(event.trip, self.trip)
        s = trips.trip_summary(self.jody, self.trip)
        self.assertEqual(s.loose_events, [event])
        self.assertEqual(s.end, self.d + timedelta(days=5))
        page = self.client.get(reverse("travel:trip_detail", args=[self.trip.code]))
        self.assertContains(page, "Day trip to Bath")
        self.assertNotIn("trip", present.event_dict(event, Level.DETAILS))

    def test_event_in_a_stay_goes_with_the_stay(self):
        self.client.post(reverse("travel:event_create"), self.event_data(stay=self.stay.pk))
        self.assertIsNone(Event.objects.get().trip)

    def booking(self, kind="flight", **kw):
        start = timezone.now() + timedelta(days=20)
        kw.setdefault("reference", "ABC123")
        return Booking.objects.create(
            owner=self.jody,
            kind=kind,
            title="TP1350",
            starts_at=start,
            ends_at=start + timedelta(hours=2),
            start_tz="Europe/Lisbon",
            **kw,
        )

    def feed(self):
        return calendar.feed(
            self.jody,
            False,
            "example.org",
            "https://example.org",
            self.jody.profile.calendar_include_bookings,
        )

    def test_bookings_in_calendar_only_when_asked(self):
        b = self.booking()
        self.booking(kind="lodging", reference="H1")
        self.assertNotIn("ABC123", self.feed())
        self.jody.profile.calendar_key = calendar.new_key()
        self.jody.profile.save()
        self.client.post(
            reverse("travel:calendar_settings"), {"action": "bookings", "include": "1"}
        )
        self.jody.profile.refresh_from_db()
        body = self.feed()
        self.assertIn("ABC123", body)
        self.assertIn(f"DTSTART:{b.starts_at.astimezone(UTC):%Y%m%dT%H%M%SZ}", body)
        self.assertIn("Check in", body)
        self.assertIn("Check out", body)
        url = reverse("travel:calendar_feed", args=[calendar.token_for(self.jody.profile)])
        self.assertContains(self.client.get(url), "ABC123")

    def test_undo_stay_delete_relinks(self):
        b = self.booking(stay=self.stay)
        e = Expense.objects.create(
            owner=self.jody,
            description="Hotel",
            date=self.d,
            actual=Decimal(1),
            currency="EUR",
            stay=self.stay,
        )
        services.delete(self.jody, self.stay)
        b.refresh_from_db()
        self.assertIsNone(b.stay)
        change = Change.objects.get(action="delete")
        self.assertNotIn("linked", services.diff(change.before, change.after))
        result = services.undo(self.jody, change)
        b.refresh_from_db()
        e.refresh_from_db()
        self.assertEqual(b.stay_id, result["id"])
        self.assertEqual(e.stay_id, result["id"])

    def test_settle_up(self):
        lian, eve = make_contact(self.jody, "Lian"), make_contact(self.jody, "Eve")
        me = self.jody.person
        dinner = Expense.objects.create(
            owner=self.jody,
            description="Dinner",
            date=self.d,
            actual=Decimal(90),
            currency="EUR",
            paid_by=me,
        )
        dinner.split_with.set([lian, eve])
        taxi = Expense.objects.create(
            owner=self.jody,
            description="Taxi",
            date=self.d,
            actual=Decimal(40),
            currency="EUR",
            paid_by=lian,
        )
        taxi.split_with.set([lian])
        owed, missing = money.balances(self.jody, "EUR")
        self.assertEqual(missing, 0)
        # What Lian owes and what Lian is owed stand apart: never netted.
        got = sorted((b.person.name, b.amount) for b in owed)
        self.assertEqual(
            got,
            [("Eve", Decimal("30.00")), ("Lian", Decimal("-20.00")), ("Lian", Decimal("30.00"))],
        )
        rows = props(self.client, reverse("travel:money"))["balances"]
        self.assertEqual(len(rows), 3)
        self.assertContains(self.client.get(reverse("travel:money")), "Eve")
        self.client.post(reverse("travel:settle", args=[lian.pk]))
        # Lian is squared up on both; Eve still owes her share of dinner.
        got = {b.person.name: b.amount for b in money.balances(self.jody, "EUR")[0]}
        self.assertEqual(got, {"Eve": Decimal("30.00")})
        self.assertEqual(list(dinner.settled_with.all()), [lian])
        self.assertTrue(Change.objects.filter(kind="expense", action="update").exists())

"""The private dashboard (D4)."""

from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import dashboard, money
from travel.models import Booking, Expense, Trip

from . import pages
from .factories import make_place, make_stay, make_user, share


def kinds(user):
    return [a.kind for a in dashboard.actions(user)]


class DashboardTests(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.today = timezone.localdate()
        self.london = make_place("London", 51.5, -0.12, "GB")
        self.d = self.today + timedelta(days=20)
        self.stay = make_stay(self.josh.person, self.london, self.d, self.d + timedelta(days=3))
        self.client.force_login(self.josh)
        patcher = mock.patch.object(money, "_fetch", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def booking(self, **kw):
        start = timezone.make_aware(timezone.datetime.combine(self.d, timezone.datetime.min.time()))
        return Booking.objects.create(
            owner=self.josh,
            kind="lodging",
            starts_at=start + timedelta(hours=15),
            ends_at=start + timedelta(days=3, hours=11),
            start_tz="UTC",
            **kw,
        )

    def test_missing_lodging(self):
        self.assertEqual(kinds(self.josh), ["lodging"])
        self.booking(stay=self.stay)
        self.assertEqual(kinds(self.josh), [])

    def test_no_lodging_needed(self):
        self.stay.no_lodging_needed = True
        self.stay.save()
        self.assertEqual(kinds(self.josh), [])

    def test_lodging_covering_the_night_counts(self):
        self.booking()  # not linked, but covers the first night
        self.assertEqual(kinds(self.josh), [])

    def test_lodging_expense_counts(self):
        Expense.objects.create(
            owner=self.josh,
            description="Airbnb",
            category="lodging",
            date=self.d,
            actual=Decimal(100),
            currency="EUR",
            stay=self.stay,
        )
        self.assertEqual(kinds(self.josh), [])

    def test_no_lodging_needed_at_home_or_rough_dates(self):
        self.josh.profile.home_base = make_place("Hackney", 51.54, -0.05, "GB")
        self.josh.profile.save()
        self.assertEqual(kinds(self.josh), [])
        self.josh.profile.home_base = None
        self.josh.profile.save()
        self.stay.date_precision = "month"
        self.stay.save()
        self.assertEqual(kinds(self.josh), [])

    def test_tentative_soon(self):
        self.stay.status = "tentative"
        self.stay.save()
        self.assertEqual(kinds(self.josh), ["confirm"])

    def test_claims_and_chasing(self):
        e = Expense.objects.create(
            owner=self.josh,
            description="Taxi",
            date=self.today,
            actual=Decimal(40),
            currency="EUR",
            is_work=True,
            claim="reimbursable",
            stay=self.stay,
            category="lodging",
        )
        claim = [a for a in dashboard.actions(self.josh) if a.kind == "claim"]
        self.assertEqual(claim[0].amount, "40.00 EUR")
        e.claim = "claimed"
        e.save()
        Expense.objects.filter(pk=e.pk).update(updated=timezone.now() - timedelta(days=40))
        self.assertIn("chase", kinds(self.josh))
        rows = pages.props(self.client, reverse("travel:money") + "?claim=claimed")["rows"]
        self.assertEqual([r["description"] for r in rows], ["Taxi"])

    def test_over_budget_trip(self):
        trip = Trip.objects.create(owner=self.josh, title="UK")
        self.stay.trip = trip
        self.stay.save()
        self.booking(stay=self.stay)
        Expense.objects.create(
            owner=self.josh,
            description="All",
            date=self.d,
            planned=Decimal(100),
            actual=Decimal(150),
            currency="EUR",
            trip=trip,
        )
        actions = dashboard.actions(self.josh)
        self.assertEqual([a.kind for a in actions], ["over_budget"])
        self.assertEqual(actions[0].amount, "50.00 EUR")

    def test_page_and_privacy(self):
        self.booking(stay=self.stay, reference="ZZ9")
        page = self.client.get(reverse("travel:dashboard"))
        self.assertContains(page, "ZZ9")
        eve = make_user("eve")
        share(self.josh, eve)
        self.client.force_login(eve)
        page = self.client.get(reverse("travel:dashboard"))
        self.assertFalse(pages.mentions(page, "ZZ9"))
        props = pages.props(self.client, reverse("travel:dashboard"))
        self.assertEqual(props["actions"], [])
        self.assertEqual(props["bookings"], [])

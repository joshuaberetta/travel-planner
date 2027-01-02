"""The private dashboard (D4)."""

from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import budgets, dashboard, money
from travel.models import Booking, Expense, Trip

from . import pages
from .factories import follow, make_place, make_stay, make_user, share


def kinds(user):
    return [a.kind for a in dashboard.actions(user)]


class DashboardTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.today = timezone.localdate()
        self.london = make_place("London", 51.5, -0.12, "GB")
        self.d = self.today + timedelta(days=20)
        self.stay = make_stay(self.jody.person, self.london, self.d, self.d + timedelta(days=3))
        self.client.force_login(self.jody)
        patcher = mock.patch.object(money, "_fetch", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def booking(self, **kw):
        start = timezone.make_aware(timezone.datetime.combine(self.d, timezone.datetime.min.time()))
        return Booking.objects.create(
            owner=self.jody,
            kind="lodging",
            starts_at=start + timedelta(hours=15),
            ends_at=start + timedelta(days=3, hours=11),
            start_tz="UTC",
            **kw,
        )

    def test_missing_lodging(self):
        self.assertEqual(kinds(self.jody), ["lodging"])
        self.booking(stay=self.stay)
        self.assertEqual(kinds(self.jody), [])

    def test_no_lodging_needed(self):
        self.stay.no_lodging_needed = True
        self.stay.save()
        self.assertEqual(kinds(self.jody), [])

    def test_lodging_covering_the_night_counts(self):
        self.booking()  # not linked, but covers the first night
        self.assertEqual(kinds(self.jody), [])

    def test_lodging_expense_counts(self):
        Expense.objects.create(
            owner=self.jody,
            description="Airbnb",
            category="lodging",
            date=self.d,
            actual=Decimal(100),
            currency="EUR",
            stay=self.stay,
        )
        self.assertEqual(kinds(self.jody), [])

    def test_no_lodging_needed_at_home_or_rough_dates(self):
        self.jody.profile.home_base = make_place("Hackney", 51.54, -0.05, "GB")
        self.jody.profile.save()
        self.assertEqual(kinds(self.jody), [])
        self.jody.profile.home_base = None
        self.jody.profile.save()
        self.stay.date_precision = "month"
        self.stay.save()
        self.assertEqual(kinds(self.jody), [])

    def test_tentative_soon(self):
        self.stay.status = "tentative"
        self.stay.save()
        self.assertEqual(kinds(self.jody), ["confirm"])

    def test_claims_and_chasing(self):
        e = Expense.objects.create(
            owner=self.jody,
            description="Taxi",
            date=self.today,
            actual=Decimal(40),
            currency="EUR",
            is_work=True,
            claim="reimbursable",
            stay=self.stay,
            category="lodging",
        )
        claim = [a for a in dashboard.actions(self.jody) if a.kind == "claim"]
        self.assertEqual(claim[0].amount, "40.00 EUR")
        e.claim = "claimed"
        e.save()
        Expense.objects.filter(pk=e.pk).update(updated=timezone.now() - timedelta(days=40))
        self.assertIn("chase", kinds(self.jody))
        rows = pages.props(self.client, reverse("travel:money") + "?claim=claimed")["rows"]
        self.assertEqual([r["description"] for r in rows], ["Taxi"])

    def test_over_budget_trip(self):
        trip = Trip.objects.create(owner=self.jody, title="UK")
        self.stay.trip = trip
        self.stay.save()
        self.booking(stay=self.stay)
        Expense.objects.create(
            owner=self.jody,
            description="All",
            date=self.d,
            planned=Decimal(100),
            actual=Decimal(150),
            currency="EUR",
            trip=trip,
        )
        # More than was planned on single expenses is not a budget passed.
        self.assertEqual(dashboard.actions(self.jody), [])
        budgets.save_line(self.jody, 120, "EUR", trip=trip)
        actions = dashboard.actions(self.jody)
        self.assertEqual([a.kind for a in actions], ["over_budget"])
        self.assertEqual(actions[0].amount, "30.00 EUR")

    def test_page_and_privacy(self):
        self.booking(stay=self.stay, reference="ZZ9")
        page = self.client.get(reverse("travel:dashboard"))
        self.assertContains(page, "ZZ9")
        eve = make_user("eve")
        share(self.jody, eve)
        self.client.force_login(eve)
        page = self.client.get(reverse("travel:dashboard"))
        self.assertFalse(pages.mentions(page, "ZZ9"))
        props = pages.props(self.client, reverse("travel:dashboard"))
        self.assertEqual(props["actions"], [])
        self.assertEqual(props["bookings"], [])


class FirstVisitTests(TestCase):
    """Home says only what it checked, and a new account gets first steps."""

    def setUp(self):
        self.kit = make_user("kit")
        self.client.force_login(self.kit)
        patcher = mock.patch.object(money, "_fetch", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def props(self):
        return pages.props(self.client, reverse("travel:dashboard"))

    def test_an_empty_account_is_not_told_lodging_is_booked(self):
        props = self.props()
        self.assertEqual(props["actions"], [])
        self.assertEqual(props["all_clear"], [])
        self.assertEqual([s["done"] for s in props["first_steps"]], [False, False, False])
        # The welcome page has the same list, in the same order.
        welcome = pages.props(self.client, reverse("travel:welcome"))
        self.assertEqual(welcome["first_steps"], props["first_steps"])

    def test_each_line_needs_something_it_was_checked_against(self):
        today = timezone.localdate()
        porto = make_place("Porto", 41.15, -8.61, "PT")
        stay = make_stay(
            self.kit.person, porto, today + timedelta(days=9), today + timedelta(days=12)
        )
        start = timezone.make_aware(
            timezone.datetime.combine(stay.start_date, timezone.datetime.min.time())
        )
        Booking.objects.create(
            owner=self.kit, kind="lodging", stay=stay, starts_at=start, start_tz="UTC"
        )
        self.assertEqual(
            dashboard.all_clear(self.kit, True), ["Lodging is sorted for your coming stays."]
        )
        trip = Trip.objects.create(owner=self.kit, title="North")
        Expense.objects.create(
            owner=self.kit,
            trip=trip,
            description="Train",
            date=stay.start_date,
            planned=Decimal("80"),
            currency="EUR",
        )
        stay.trip = trip
        stay.save()
        # A planned amount is no budget, so nothing is said about budgets.
        self.assertNotIn("No trip is over budget.", dashboard.all_clear(self.kit, True))
        budgets.save_line(self.kit, 200, "EUR", trip=trip)
        said = dashboard.all_clear(self.kit, True)
        self.assertIn("No trip is over budget.", said)
        self.assertNotIn("Your work claims are in.", said)
        # Without the money pages, nothing about money is claimed.
        self.assertEqual(dashboard.all_clear(self.kit, False), said[:1])

    def test_steps_tick_off_and_then_go(self):
        make_stay(self.kit.person, make_place("Ghent", 51.05, 3.72, "BE"))
        steps = self.props()["first_steps"]
        self.assertEqual([s["done"] for s in steps], [True, False, False])
        profile = self.kit.profile
        profile.home_base = make_place("Leuven", 50.88, 4.7, "BE")
        profile.save()
        follow(self.kit, make_user("ana"))
        self.assertEqual(self.props()["first_steps"], [])

    def test_someone_asking_to_follow_you_is_not_your_step(self):
        ana = make_user("ana")
        asked = follow(ana, self.kit, approved=False)
        self.assertFalse(self.props()["first_steps"][2]["done"])
        asked.status = "approved"
        asked.save()
        self.assertTrue(self.props()["first_steps"][2]["done"])

    def test_no_steps_for_an_older_account_with_plans(self):
        self.kit.date_joined = timezone.now() - timedelta(days=90)
        self.kit.save()
        self.assertEqual(len(self.props()["first_steps"]), 3)  # still nothing added
        make_stay(self.kit.person, make_place("Ghent", 51.05, 3.72, "BE"))
        self.assertEqual(self.props()["first_steps"], [])

    def test_no_lodging_opens_the_form_on_lodging(self):
        today = timezone.localdate()
        make_stay(
            self.kit.person,
            make_place("Porto", 41.15, -8.61, "PT"),
            today + timedelta(days=9),
            today + timedelta(days=12),
        )
        action = self.props()["actions"][0]
        self.assertIn("kind=lodging", action["url"])
        form = pages.props(self.client, action["url"])["form"]
        self.assertEqual(form["fields"]["kind"]["value"], "lodging")

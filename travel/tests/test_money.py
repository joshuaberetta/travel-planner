"""Budgets and expenses (D3): rates, totals, privacy."""

from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import money, services
from travel.models import Booking, Change, ExchangeRate, Expense, Trip

from . import pages
from .factories import make_contact, make_place, make_stay, make_user, share

RATES = {"USD": Decimal("1.10"), "GBP": Decimal("0.85")}


def fake_fetch(day):
    return dict(RATES)


class MoneyTests(TestCase):
    def setUp(self):
        cache.clear()
        self.jody = make_user("jody")
        self.eve = make_user("eve")
        share(self.jody, self.eve)
        self.trip = Trip.objects.create(owner=self.jody, title="UK")
        self.d = date(2026, 7, 10)
        self.stay = make_stay(
            self.jody.person,
            make_place("London", 51.5, -0.12, "GB"),
            self.d,
            self.d + timedelta(days=4),
            category="work",
            trip=self.trip,
            visibility="friends",
        )
        self.client.force_login(self.jody)
        patcher = mock.patch.object(money, "_fetch", side_effect=fake_fetch)
        self.fetch = patcher.start()
        self.addCleanup(patcher.stop)

    def add(self, **extra):
        data = {
            "description": "Hotel",
            "category": "lodging",
            "date": self.d.isoformat(),
            "planned": "300",
            "actual": "255",
            "currency": "GBP",
            "stay": self.stay.pk,
            "paid_by": self.jody.person.pk,
            **extra,
        }
        return self.client.post(reverse("travel:expense_create"), data)

    def test_convert_and_cache(self):
        self.assertEqual(money.convert(Decimal("85"), "GBP", "EUR", self.d), Decimal("100"))
        self.assertEqual(money.convert(Decimal("100"), "EUR", "USD", self.d), Decimal("110.0"))
        money.convert(Decimal("1"), "GBP", "USD", self.d)
        self.assertEqual(self.fetch.call_count, 1)  # cached after the first
        self.assertTrue(ExchangeRate.objects.filter(date=self.d, currency="GBP").exists())

    def test_future_uses_today(self):
        later = timezone.localdate() + timedelta(days=100)
        money.convert(Decimal("1"), "GBP", "EUR", later)
        self.fetch.assert_called_with(timezone.localdate())

    def test_no_rate_left_out_not_guessed(self):
        self.fetch.side_effect = lambda day: None
        self.add()
        t = money.total(money.rows_for(self.jody), "EUR")
        self.assertEqual(t.not_converted, 1)
        self.assertEqual(t.actual, 0)
        # The failure is remembered for a while: no second request.
        money.total(money.rows_for(self.jody), "EUR")
        self.assertEqual(self.fetch.call_count, 1)

    def test_falls_back_to_earlier_cached_day(self):
        ExchangeRate.objects.create(date=self.d - timedelta(days=3), currency="GBP", per_euro=1)
        self.fetch.side_effect = lambda day: None
        self.assertEqual(money.convert(Decimal("5"), "GBP", "EUR", self.d), Decimal("5"))

    def test_create_and_totals(self):
        r = self.add()
        e = Expense.objects.get()
        self.assertRedirects(r, reverse("travel:money") + f"?trip={self.trip.pk}")
        self.assertEqual(e.owner, self.jody)
        self.assertEqual(e.paid_by, self.jody.person)
        self.assertEqual(Change.objects.get().kind, "expense")
        t = money.total(money.rows_for(self.jody, trip=self.trip), "EUR")
        self.assertEqual(t.planned, Decimal("352.94"))
        self.assertEqual(t.actual, Decimal("300.00"))
        self.assertEqual(t.by_category["lodging"], [Decimal("352.94"), Decimal("300.00")])
        page = self.client.get(reverse("travel:trip_detail", args=[self.trip.code]))
        self.assertEqual(page.status_code, 200)
        totals = pages.props(self.client, reverse("travel:trip_detail", args=[self.trip.code]))[
            "totals"
        ]
        self.assertEqual((totals["actual"], totals["home"]), ("300.00", "EUR"))

    def test_split_counts_your_share(self):
        lian = make_contact(self.jody)
        self.add(split_with=[lian.pk], currency="EUR", actual="200", planned="")
        t = money.total(money.rows_for(self.jody), "EUR")
        self.assertEqual(t.actual, Decimal("100.00"))

    def test_work_personal_and_owed(self):
        self.add(currency="EUR", actual="100", planned="", is_work="on", claim="claimed")
        self.add(currency="EUR", actual="40", planned="", description="Dinner", claim="")
        self.add(
            currency="EUR",
            actual="60",
            planned="",
            is_work="on",
            claim="reimbursed",
            description="Taxi",
        )
        t = money.total(money.rows_for(self.jody), "EUR")
        # What an employer pays back, or has, is not your own spending.
        self.assertEqual((t.actual, t.work, t.personal), (Decimal(40), Decimal(0), Decimal(40)))
        self.assertEqual((t.owed, t.paid_back), (Decimal(100), Decimal(60)))

    def test_over_budget(self):
        self.add(currency="EUR", planned="100", actual="130")
        t = money.total(money.rows_for(self.jody), "EUR")
        self.assertTrue(t.over_budget)
        self.assertEqual(t.over, Decimal(30))

    def test_booking_costs_count_unless_tracked(self):
        b = Booking.objects.create(
            owner=self.jody,
            kind="flight",
            title="BA1",
            stay=self.stay,
            starts_at=timezone.make_aware(timezone.datetime(2026, 7, 10, 8)),
            start_tz="Europe/London",
            cost=Decimal("150"),
            currency="EUR",
        )
        t = money.total(money.rows_for(self.jody, trip=self.trip), "EUR")
        self.assertEqual(t.actual, Decimal(150))
        self.assertEqual(t.work, Decimal(150))  # its stay is a work stay
        form = pages.props(self.client, reverse("travel:expense_create") + f"?booking={b.pk}")[
            "form"
        ]
        self.assertEqual(Decimal(form["fields"]["actual"]["value"]), Decimal("150"))
        self.add(booking=b.pk, currency="EUR", actual="150", planned="", split_with=[])
        t = money.total(money.rows_for(self.jody, trip=self.trip), "EUR")
        self.assertEqual(t.actual, Decimal(150))  # counted once

    def test_needs_an_amount_and_valid_currency(self):
        r = self.add(planned="", actual="", currency="E1")
        self.assertContains(r, "Give a budget", status_code=422)
        self.assertContains(r, "three-letter", status_code=422)
        self.assertFalse(Expense.objects.exists())

    def test_overview_by_year(self):
        self.add(currency="EUR")
        self.add(currency="EUR", date="2025-03-01", description="Old")
        props = pages.props(self.client, reverse("travel:money") + "?year=2026")
        self.assertEqual([row["description"] for row in props["rows"]], ["Hotel"])
        self.assertEqual(props["years"][:2], [2025, 2026])

    def test_others_never_see_money(self):
        # An amount no row's number comes to: "255" also stood in the page as an id, now and then.
        self.add(actual="98765")
        e = Expense.objects.get()
        self.client.force_login(self.eve)
        for name in ("expense_edit", "expense_delete"):
            self.assertEqual(
                self.client.get(reverse(f"travel:{name}", args=[e.code])).status_code, 404
            )
        self.assertEqual(
            self.client.get(reverse("travel:money") + f"?trip={self.trip.pk}").status_code, 404
        )
        self.assertEqual(
            pages.props(self.client, reverse("travel:money") + "?year=2026")["rows"], []
        )
        page = self.client.get(reverse("travel:stay_detail", args=[self.stay.code]))
        for figure in ("98765", "98,765", "98 765", "98.765"):
            self.assertFalse(pages.mentions(page, figure), figure)

    def test_delete_and_undo_keeps_split(self):
        lian = make_contact(self.jody)
        self.add(split_with=[lian.pk])
        e = Expense.objects.get()
        self.client.post(reverse("travel:expense_delete", args=[e.code]))
        services.undo(self.jody, Change.objects.get(action="delete"))
        e = Expense.objects.get()
        self.assertEqual(list(e.split_with.all()), [lian])
        self.assertEqual(e.actual, Decimal("255"))

    def test_home_currency_on_profile(self):
        self.jody.profile.home_currency = "USD"
        self.jody.profile.save()
        form = pages.props(self.client, reverse("travel:expense_create"))["form"]
        self.assertEqual(form["fields"]["currency"]["value"], "USD")


class WhatIsStillToComeTests(TestCase):
    """A booking for later is in "spent", and the page says how much of it is."""

    def test_upcoming_and_unsplit_bookings_are_said(self):
        from travel import money

        from .factories import make_booking, make_contact, make_place, make_stay, make_user

        user = make_user("noor")
        today = timezone.localdate()
        stay = make_stay(
            user.person,
            make_place(),
            start=today + timedelta(days=30),
            end=today + timedelta(days=35),
        )
        stay.companions.add(make_contact(user, "Sami"))
        make_booking(user, stay=stay, cost=Decimal("40019"), currency=user.profile.home_currency)
        make_booking(
            user,
            cost=Decimal("10007"),
            currency=user.profile.home_currency,
            starts_at=timezone.now() - timedelta(days=3),
        )
        rows = money.rows_for(user)
        totals = money.total(rows, user.profile.home_currency)
        self.assertEqual((totals.actual, totals.upcoming), (Decimal("50026"), Decimal("40019")))
        self.assertEqual(sorted(r.others for r in rows), [0, 1])


class EndedBookingsTests(TestCase):
    def test_a_booking_that_has_ended_is_no_longer_upcoming(self):
        from .factories import make_booking, make_user

        user = make_user("nora")
        now, hours = timezone.now(), lambda n: timedelta(hours=n)
        for kind, title, start, end in (
            ("lodging", "Room, ended at noon", -72, -2),
            ("restaurant", "Dinner last night", -18, None),
            ("lodging", "Room, still in it", -24, 5),
            ("restaurant", "Lunch, at the table", -1, None),
        ):
            make_booking(
                user,
                kind=kind,
                title=title,
                starts_at=now + hours(start),
                ends_at=now + hours(end) if end else None,
            )
        self.client.force_login(user)
        props = pages.props(self.client, reverse("travel:bookings"))
        self.assertEqual(
            sorted(b["name"] for b in props["upcoming"]),
            ["Lunch, at the table", "Room, still in it"],
        )
        self.assertEqual(len(props["past"]), 2)

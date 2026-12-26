"""Long lists come a page at a time; what is added up comes from all of it."""

from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from travel import money, paging
from travel.models import Booking, Expense

from . import pages
from .factories import make_user
from .test_pots import Base as PotBase


class CutTests(SimpleTestCase):
    def cut(self, address, n, **more):
        return paging.cut(RequestFactory().get(address), list(range(n)), **more)

    def test_a_short_list_has_no_pager(self):
        self.assertEqual(self.cut("/x/", 50), (list(range(50)), None))

    def test_pages_and_their_links_keep_the_rest_of_the_address(self):
        shown, pager = self.cut("/x/?year=2026&page=2", 120, anchor="items")
        self.assertEqual((shown[0], shown[-1]), (50, 99))
        self.assertEqual((pager["first"], pager["last"], pager["total"]), (51, 100, 120))
        self.assertEqual(pager["prev"], "/x/?year=2026#items")
        self.assertEqual(pager["next"], "/x/?page=3&year=2026#items")

    def test_a_page_that_does_not_exist_gives_the_nearest(self):
        self.assertEqual(self.cut("/x/?page=99", 120)[1]["page"], 3)
        self.assertEqual(self.cut("/x/?page=0", 120)[1]["page"], 1)
        self.assertEqual(self.cut("/x/?page=abc", 120)[1]["page"], 1)
        self.assertIsNone(self.cut("/x/?page=3", 120)[1]["next"])


class MoneyPagesTests(TestCase):
    def setUp(self):
        self.alex = make_user("alex")
        self.alex.profile.home_currency = "EUR"
        self.alex.profile.save()
        self.client.force_login(self.alex)
        patcher = mock.patch.object(money, "_fetch", side_effect=lambda day: {})
        patcher.start()
        self.addCleanup(patcher.stop)
        for n in range(120):
            Expense.objects.create(
                owner=self.alex,
                description=f"Thing {n}",
                actual=Decimal(1),
                currency="EUR",
                date=date(2026, 1, 1) + timedelta(days=n),
            )

    def test_the_newest_come_first_and_totals_cover_every_page(self):
        url = reverse("travel:money") + "?year=2026"
        first = pages.props(self.client, url)
        self.assertEqual(len(first["rows"]), 50)
        self.assertEqual(first["rows"][0]["description"], "Thing 119")
        self.assertEqual(first["totals"]["actual"], "120.00")
        self.assertEqual(sum(float(m["actual"]) for m in first["months"]), 120)
        last = pages.props(self.client, first["pager"]["next"].split("#")[0] + "&page=3")
        self.assertEqual(len(last["rows"]), 20)
        self.assertEqual(last["rows"][-1]["description"], "Thing 0")
        self.assertEqual(last["totals"]["actual"], "120.00")

    def test_past_bookings_come_thirty_at_a_time(self):
        start = timezone.now() - timedelta(days=400)
        for n in range(40):
            Booking.objects.create(
                owner=self.alex,
                kind="train",
                title=f"Train {n}",
                starts_at=start + timedelta(days=n),
                start_tz="UTC",
            )
        page = pages.props(self.client, reverse("travel:bookings"))
        self.assertEqual((len(page["past"]), page["past_total"]), (30, 40))
        self.assertIn("Train 39", page["past"][0]["label"])
        self.assertEqual(len(pages.props(self.client, page["pager"]["next"])["past"]), 10)


class PotPagesTests(PotBase):
    def test_a_long_pot_shows_a_page_and_balances_count_everything(self):
        for n in range(60):
            self.cost(
                self.alex,
                description=f"Shop {n}",
                amount=10 + n,
                date=str(date(2026, 1, 1) + timedelta(days=n)),
            )
        self.client.force_login(self.robin)
        page = pages.props(self.client, reverse("travel:group_costs", args=[self.pot.code]))
        self.assertEqual((len(page["costs"]), page["costs_total"]), (50, 60))
        self.assertEqual(page["costs"][0]["description"], "Shop 59")
        self.assertEqual(self.net(), {"alex": Decimal("1185.00"), "robin": Decimal("-1185.00")})
        more = pages.props(self.client, page["pager"]["next"])
        self.assertEqual(len(more["costs"]), 10)
        self.assertEqual(more["balances"], page["balances"])

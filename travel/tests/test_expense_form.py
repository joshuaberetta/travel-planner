"""The expense page keeps what an old expense holds, and an empty Money page says so."""

from datetime import date

from django.core import serializers
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import services
from travel.models import Expense, Trip
from travel.models_budget import Bucket

from . import pages
from .factories import make_contact, make_place, make_stay, make_user


def stored(expense) -> dict:
    """Every stored field of an expense, by name."""
    (row,) = serializers.serialize("python", [Expense.objects.get(pk=expense.pk)])
    return row["fields"]


def as_sent(client, edit) -> dict:
    """What the browser sends when the page is saved untouched."""
    out = {}
    for name, field in pages.props(client, edit)["form"]["fields"].items():
        if field["type"] == "checkbox":
            if field["value"]:
                out[name] = "on"
        else:
            out[name] = field["value"]
    return out


class KeepsEverythingTests(TestCase):
    def setUp(self):
        self.alex = make_user("alex")
        self.client.force_login(self.alex)
        self.robin, self.sam = (make_contact(self.alex, n) for n in ("Robin", "Sam"))
        self.trip = Trip.objects.create(owner=self.alex, title="Coast")
        self.stay = make_stay(
            self.alex.person,
            make_place("Porto", 41.15, -8.6, "PT"),
            date(2026, 11, 1),
            date(2026, 11, 8),
            trip=self.trip,
        )
        self.bucket = Bucket.objects.create(owner=self.alex, name="Side work", currency="EUR")

    def unchanged(self, **data):
        expense = services.save_expense(
            self.alex, {"currency": "EUR", "date": "2026-11-02", "category": "food"} | data
        )
        edit = reverse("travel:expense_edit", args=[expense.code])
        before = stored(expense)
        response = pages.post_page(self.client, edit, as_sent(self.client, edit))
        self.assertEqual(response.status_code, 302, response.content[:500])
        after = stored(expense)
        for name, value in before.items():
            if name != "updated":
                self.assertEqual(value, after[name], name)

    def test_split_for_work_and_in_a_named_budget(self):
        self.unchanged(
            description="Dinner",
            actual="120.50",
            planned="100",
            own_category="Team",
            is_work=True,
            work_for="A client",
            work_part="60",
            claim="claimed",
            back_got="20",
            back_date="2026-11-20",
            covers_from="2026-11-01",
            covers_to="2026-11-08",
            split_with=[self.robin.pk, self.sam.pk],
            split_mode="shares",
            split_parts={"me": "2", str(self.robin.pk): "1", str(self.sam.pk): "1"},
            settled_with=[self.robin.pk],
            lost_with=[self.sam.pk],
            bucket=self.bucket.pk,
            trip=self.trip.pk,
            stay=self.stay.pk,
            notes="A note",
            purpose="Meeting",
            work_event="Fair",
            attendees="Robin, Sam",
            charged="130",
            charged_currency="USD",
            rate="1.0788",
        )

    def test_the_other_kinds(self):
        me = self.alex.person.pk
        for data in (
            {"split_ways": 4, "split_unnamed_back": 1, "split_unnamed_lost": 1, "paid_by": me},
            {"given": "treat", "given_table": 3, "given_treated": 1},
            {"given": "gift", "given_amount": "20"},
            {"claim": "reimbursed", "back_from": "An insurer", "back_part": "50", "back_got": "45"},
            {"paid_by": self.robin.pk, "split_with": [self.robin.pk]},
        ):
            with self.subTest(data):
                self.unchanged(description="Lunch", actual="80", **data)


class EmptyMoneyTests(TestCase):
    def setUp(self):
        self.alex = make_user("alex")
        self.client.force_login(self.alex)
        self.url = reverse("travel:money")

    def empty(self, query=""):
        return pages.props(self.client, self.url + query)["empty"]

    def test_empty_until_something_is_entered_in_any_year(self):
        self.assertTrue(self.empty())
        trip = Trip.objects.create(owner=self.alex, title="Coast")
        self.assertFalse(self.empty(f"?trip={trip.pk}"))  # a trip's page keeps its own words
        last_year = timezone.localdate().year - 1
        services.save_expense(
            self.alex,
            {
                "description": "Coffee",
                "actual": "3",
                "currency": "EUR",
                "date": f"{last_year}-05-01",
                "category": "food",
            },
        )
        self.assertFalse(self.empty())

"""Categories the user makes up, beside the fixed ones."""

from unittest import mock

from django.urls import reverse

from travel import money
from travel.models import Expense

from . import pages
from .test_pots import Base as PotBase


class OwnCategoryTests(PotBase):
    def setUp(self):
        super().setUp()
        self.alex.profile.home_currency = "EUR"
        self.alex.profile.save()
        self.client.force_login(self.alex)
        patcher = mock.patch.object(money, "_fetch", side_effect=lambda day: {})
        patcher.start()
        self.addCleanup(patcher.stop)

    def spend(self, what, amount, own="", category="food", day="2026-06-01"):
        return self.client.post(
            reverse("travel:expense_create"),
            {
                "description": what,
                "category": category,
                "own_category": own,
                "date": day,
                "actual": amount,
                "currency": "EUR",
            },
        )

    def test_it_gets_its_own_line_and_is_spelled_as_before(self):
        self.spend("Flat white", "4", own="coffee")
        self.spend("Espresso", "2", own=" COFFEE ", day="2026-06-02")
        self.spend("Lunch", "12", day="2026-06-03")
        self.assertEqual(
            sorted(Expense.objects.values_list("own_category", flat=True)), ["", "Coffee", "Coffee"]
        )
        page = pages.props(self.client, reverse("travel:money") + "?year=2026")
        lines = {c["label"]: c["actual"] for c in page["categories"]}
        self.assertEqual(lines, {"Eating out": "12.00", "Coffee": "6.00"})
        self.assertEqual({r["category"] for r in page["rows"]}, {"Eating out", "Coffee"})
        self.assertEqual(
            {c["label"] for c in page["charts"]["categories"]}, {"Eating out", "Coffee"}
        )

    def test_the_name_of_a_fixed_category_is_just_that_category(self):
        self.spend("Bus", "3", own="Transport", category="other")
        saved = Expense.objects.get()
        self.assertEqual((saved.category, saved.own_category), ("transport", ""))

    def test_the_form_offers_the_ones_used_before_and_only_ones_own(self):
        self.spend("Negroni", "9", own="Alcohol")
        page = pages.props(self.client, reverse("travel:expense_create"))
        self.assertEqual(page["own_categories"], ["Alcohol"])
        self.client.force_login(self.sam)
        self.assertEqual(
            pages.props(self.client, reverse("travel:expense_create"))["own_categories"], []
        )

    def test_through_the_connector(self):
        saved = self.call(
            self.alex,
            "add_expense",
            description="Flat white",
            actual=4,
            currency="EUR",
            date="2026-06-01",
            category="food",
            own_category="coffee",
        )
        self.assertFalse(self.failed(saved), saved)
        self.assertEqual(Expense.objects.get().own_category, "Coffee")
        budget = self.call(self.alex, "get_budget", year=2026)
        self.assertEqual(budget["totals"]["by_category"]["Coffee"]["spent"], "4.00")
        self.assertEqual(budget["own_categories"], ["Coffee"])
        self.assertEqual(budget["items"][0]["own_category"], "Coffee")
        changed = self.call(self.alex, "add_expense", id=Expense.objects.get().pk, own_category="")
        self.assertFalse(self.failed(changed), changed)
        self.assertEqual(Expense.objects.get().own_category, "")

    def test_in_a_pot_everyone_sees_it_and_it_is_added_up(self):
        cost = self.cost(self.alex, description="Wine", amount=20, own_category="alcohol")
        self.assertEqual(cost["own_category"], "Alcohol")
        self.client.force_login(self.robin)
        page = pages.props(self.client, reverse("travel:group_costs", args=[self.pot.code]))
        self.assertEqual(page["costs"][0]["category"], "Alcohol")
        self.assertEqual(page["form"]["own_categories"], ["Alcohol"])
        mine = pages.props(self.client, reverse("travel:money") + "?year=2027")
        self.assertIn("Alcohol", {c["label"] for c in mine["categories"]})


class KeptListTests(PotBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.alex)

    def test_a_list_kept_before_use_is_offered_and_is_ones_own(self):
        done = self.call(
            self.alex, "save_expense_categories", add=["coffee", "Gifts", "Food", "COFFEE"]
        )
        self.assertEqual(
            (done["added"], done["skipped"]), (["Coffee", "Gifts"], ["Food", "COFFEE"])
        )
        page = pages.props(self.client, reverse("travel:expense_create"))
        self.assertEqual(page["own_categories"], ["Coffee", "Gifts"])
        self.client.force_login(self.robin)
        theirs = pages.props(self.client, reverse("travel:expense_create"))
        self.assertEqual(theirs["own_categories"], [])

    def test_the_page_adds_and_takes_off_but_keeps_what_is_in_use(self):
        address = reverse("travel:money_categories")
        self.client.post(address, {"do": "add", "name": "laundry"})
        self.client.post(address, {"do": "add", "name": "Coffee"})
        self.call(
            self.alex,
            "add_expense",
            description="Flat white",
            actual=4,
            currency="EUR",
            category="food",
            own_category="coffee",
        )
        own = pages.props(self.client, address)["own"]
        self.assertEqual(
            own,
            [
                {"name": "Coffee", "used": True, "kept": True},
                {"name": "Laundry", "used": False, "kept": True},
            ],
        )
        self.client.post(address, {"do": "remove", "name": "Laundry"})
        self.client.post(address, {"do": "remove", "name": "Coffee"})
        left = pages.props(self.client, address)["own"]
        self.assertEqual(left, [{"name": "Coffee", "used": True, "kept": False}])

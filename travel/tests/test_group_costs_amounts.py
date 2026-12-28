"""Shared costs read an amount as the expense form does."""

from decimal import Decimal as D

from django.test import TestCase

from travel import costs


class AmountTests(TestCase):
    def test_a_typed_amount_in_any_of_the_apps_languages(self):
        for typed, meant in (
            ("1.500", "1500"),
            ("1 500,50", "1500.50"),
            ("1,500.50", "1500.50"),
            ("12,50", "12.50"),
            ("12.5", "12.5"),
            (12.5, "12.5"),
            (D("1.50"), "1.50"),
        ):
            self.assertEqual(costs._amount(typed), D(meant), typed)
        for wrong in ("", "abc", "0", "1.2345"):
            with self.assertRaises(costs.CostError):
                costs._amount(wrong)

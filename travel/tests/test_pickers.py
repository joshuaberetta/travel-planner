"""Fields that are chosen from a list, never typed: currencies, and times of day."""

import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from travel.currencies import CURRENCIES
from travel.forms_json import CURRENCY_FIELDS
from travel.models import Expense

from . import pages
from .factories import make_user


class CurrencyPickerTests(TestCase):
    def setUp(self):
        self.alex = make_user("alex")
        self.client.force_login(self.alex)

    def test_every_currency_field_is_a_list(self):
        seen = set()
        for name in ("expense_create", "booking_create", "profile"):
            fields = pages.props(self.client, reverse(f"travel:{name}"))["form"]["fields"]
            for key, field in fields.items():
                if "currency" in key:
                    seen.add(key)
                    self.assertEqual(field["picker"], "currency", key)
                    self.assertEqual(len(field["choices"]), len(CURRENCIES))
        self.assertEqual(seen, {"currency", "charged_currency", "home_currency"})
        self.assertLessEqual(seen, CURRENCY_FIELDS)

    def test_the_users_own_currencies_come_first(self):
        for code in ("THB", "GEL", "THB"):
            Expense.objects.create(
                owner=self.alex,
                description="x",
                actual=1,
                currency=code,
                date="2026-03-07",
                paid_by=self.alex.person,
            )
        shared = pages.page(self.client, reverse("travel:profile"))["shared"]
        home = self.alex.profile.home_currency
        self.assertEqual(shared["user"]["currencies"], [home, "THB", "GEL"])

    def test_a_home_currency_not_on_the_list_is_refused(self):
        page = reverse("travel:profile")
        fields = pages.props(self.client, page)["form"]["fields"]
        posted = {k: f["value"] for k, f in fields.items() if f["value"] not in (None, False, [])}
        self.client.post(page, {**posted, "home_currency": "ZZZ"})
        self.alex.profile.refresh_from_db()
        self.assertNotEqual(self.alex.profile.home_currency, "ZZZ")

    def test_the_page_offers_the_same_codes_as_the_server(self):
        source = Path(settings.BASE_DIR, "frontend/src/app/lib/currencies.ts").read_text()
        codes = re.search(r'"([A-Z ]+)"', source).group(1).split()
        self.assertEqual(codes, sorted(CURRENCIES))

    def test_a_time_of_day_is_a_time_picker(self):
        fields = pages.props(self.client, reverse("travel:booking_create"))["form"]["fields"]
        self.assertEqual(fields["early_checkin_time"]["type"], "time")

"""Money read by when things are used, not paid; and one payment that was
only partly for work."""

from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from travel import mcp, money
from travel.models import Expense

from . import pages
from .factories import make_user

EUR = "EUR"


class Base(TestCase):
    def setUp(self):
        self.alex = make_user("alex")
        self.alex.profile.home_currency = EUR
        self.alex.profile.save()
        self.client.force_login(self.alex)
        patcher = mock.patch.object(money, "_fetch", side_effect=lambda day: {"USD": Decimal(2)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def spend(self, what, amount, day, **more):
        return Expense.objects.create(
            owner=self.alex,
            description=what,
            actual=Decimal(amount),
            currency=EUR,
            date=day,
            **more,
        )

    def months(self, year, by_use):
        rows = money.rows_for(self.alex, date(year, 1, 1), date(year, 12, 31), by_use=by_use)
        totals = money.total(rows, EUR)
        return {m.month: v[1] for m, v in totals.by_month.items()}


class SpreadTests(Base):
    def test_rent_paid_ahead_counts_in_the_months_it_is_for(self):
        # Paid in December for 16 March to 15 April: 16 days of March, 15 of April.
        self.spend(
            "Flat",
            "310",
            date(2026, 12, 10),
            covers_from=date(2027, 3, 16),
            covers_to=date(2027, 4, 15),
        )
        self.assertEqual(self.months(2026, False), {12: Decimal("310.00")})
        self.assertEqual(self.months(2027, False), {})
        self.assertEqual(self.months(2026, True), {})
        self.assertEqual(self.months(2027, True), {3: Decimal("160.00"), 4: Decimal("150.00")})

    def test_a_years_subscription_adds_up_to_the_cent(self):
        self.spend(
            "Subscription",
            "100",
            date(2026, 1, 1),
            covers_from=date(2026, 1, 1),
            covers_to=date(2026, 12, 31),
        )
        spread = self.months(2026, True)
        self.assertEqual(len(spread), 12)
        self.assertEqual(sum(spread.values()), Decimal("100.00"))
        self.assertEqual(spread[2], Decimal("7.67"))  # 28 of 365 days

    def test_a_slice_keeps_the_rate_of_the_day_it_was_paid(self):
        e = self.spend(
            "Flat",
            "200",
            date(2026, 12, 10),
            covers_from=date(2027, 3, 1),
            covers_to=date(2027, 4, 30),
        )
        e.currency = "USD"
        e.save()
        rows = money.rows_for(self.alex, date(2027, 1, 1), date(2027, 12, 31), by_use=True)
        self.assertEqual({r.paid for r in rows}, {date(2026, 12, 10)})
        self.assertEqual(money.total(rows, EUR).actual, Decimal("100.00"))

    def test_the_page_switches_and_remembers(self):
        self.spend(
            "Flat",
            "310",
            date(2026, 12, 10),
            covers_from=date(2027, 3, 16),
            covers_to=date(2027, 4, 15),
        )
        url = reverse("travel:money")
        paid = pages.props(self.client, url + "?year=2026")
        self.assertEqual(paid["by"]["now"], "paid")
        self.assertEqual([m["label"] for m in paid["months"]], ["December"])
        self.assertIn(2027, paid["years"])
        used = pages.props(self.client, url + "?year=2027&by=used")
        self.assertEqual(used["by"]["now"], "used")
        self.assertEqual([(m["label"], m["actual"]) for m in used["months"]][0][0], "March")
        self.assertEqual(len(used["rows"]), 2)
        self.assertEqual(len({r["key"] for r in used["rows"]}), 2)
        self.assertIn("paid 10 Dec 2026", used["rows"][0]["note"])
        # Remembered without being asked again.
        self.assertEqual(pages.props(self.client, url + "?year=2027")["by"]["now"], "used")
        self.assertEqual(pages.props(self.client, url + "?year=2027&by=paid")["rows"], [])

    def test_the_form_takes_the_days_and_refuses_them_backwards(self):
        data = {
            "description": "Flat",
            "category": "lodging",
            "date": "2026-12-10",
            "actual": "310",
            "currency": EUR,
            "paid_by": self.alex.person.pk,
            "covers_from": "2027-03-16",
            "covers_to": "2027-04-15",
        }
        url = reverse("travel:expense_create")
        self.assertEqual(pages.post_page(self.client, url, data).status_code, 302)
        e = Expense.objects.get()
        self.assertEqual((e.covers_from, e.covers_to), (date(2027, 3, 16), date(2027, 4, 15)))
        bad = pages.post_page(
            self.client, url, {**data, "description": "Other", "covers_to": "2027-03-01"}
        )
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(Expense.objects.count(), 1)


class WorkPartTests(Base):
    def dinner(self, **more):
        # Dinner for three, two of them for work: 60 of 90.
        return self.spend(
            "Dinner",
            "90",
            date(2026, 6, 5),
            is_work=True,
            work_part=Decimal("60"),
            claim=Expense.Claim.REIMBURSABLE,
            **more,
        )

    def test_only_the_work_part_is_owed_back(self):
        self.dinner()
        rows = money.rows_for(self.alex, date(2026, 1, 1), date(2026, 12, 31))
        totals = money.total(rows, EUR)
        self.assertEqual(totals.owed, Decimal("60.00"))
        self.assertEqual(totals.actual, Decimal("30.00"))
        self.assertEqual(totals.personal, Decimal("30.00"))
        self.assertEqual(sorted(r.part for r in rows), ["personal", "work"])

    def test_a_part_that_is_work_but_not_paid_back_counts_as_work_spending(self):
        e = self.dinner()
        e.claim = ""
        e.save()
        totals = money.total(money.rows_for(self.alex), EUR)
        self.assertEqual((totals.work, totals.personal), (Decimal("60.00"), Decimal("30.00")))

    def test_the_card_charge_is_divided_the_same_way(self):
        self.dinner(charged=Decimal("99"), charged_currency=EUR)
        totals = money.total(money.rows_for(self.alex), EUR)
        self.assertEqual((totals.owed, totals.actual), (Decimal("66.00"), Decimal("33.00")))

    def test_the_page_shows_both_parts_and_claims_one(self):
        self.dinner()
        page = pages.props(self.client, reverse("travel:money") + "?year=2026")
        self.assertEqual(len(page["rows"]), 2)
        self.assertEqual(len({r["key"] for r in page["rows"]}), 2)
        self.assertEqual([i["amount"] for i in page["owed_back"]["items"]], ["60.00 EUR"])
        claims = pages.props(self.client, reverse("travel:money") + "?claim=reimbursable")
        self.assertEqual([r["actual"] for r in claims["rows"]], ["60.00 EUR"])

    def test_the_form_keeps_a_part_only_for_work_and_within_the_cost(self):
        data = {
            "description": "Dinner",
            "category": "food",
            "date": "2026-06-05",
            "actual": "90",
            "currency": EUR,
            "paid_by": self.alex.person.pk,
            "is_work": "on",
            "claim": "reimbursable",
            "work_part": "60",
        }
        url = reverse("travel:expense_create")
        self.assertEqual(pages.post_page(self.client, url, data).status_code, 302)
        self.assertEqual(Expense.objects.get().work_part, Decimal("60"))
        over = pages.post_page(self.client, url, {**data, "description": "B", "work_part": "95"})
        self.assertEqual(over.status_code, 422)
        del data["is_work"], data["claim"]
        pages.post_page(self.client, url, {**data, "description": "C", "date": "2026-06-20"})
        self.assertIsNone(Expense.objects.get(description="C").work_part)

    def test_through_the_connector(self):
        def call(name, **arguments):
            reply = mcp.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": arguments},
                },
                self.alex,
                {"read", "write", "budget"},
            )
            return reply["result"]["structuredContent"]

        call(
            "add_expense",
            description="Team dinner",
            actual=90,
            currency=EUR,
            date="2026-06-05",
            is_work=True,
            work_part=60,
        )
        call(
            "add_expense",
            description="Flat",
            actual=310,
            currency=EUR,
            date="2026-12-10",
            covers_from="2027-03-16",
            covers_to="2027-04-15",
        )
        self.assertEqual(Expense.objects.get(description="Team dinner").work_part, Decimal("60"))
        work = call("list_work_expenses")
        self.assertEqual(Decimal(str(work["owed_back"])), Decimal("60"))
        used = call("get_budget", year=2027, by="used")
        self.assertEqual(len(used["items"]), 2)
        self.assertEqual(Decimal(str(used["totals"]["spent"])), Decimal("310"))
        self.assertEqual(call("get_budget", year=2027)["items"], [])

"""Money that comes back: a cost someone pays back is not the user's own
spending, and the money is never income. Everyone and every amount here is
made up. The clock stands at 25 December 2026."""

import datetime as dt
import json
from decimal import Decimal as D

from django.urls import reverse

from travel import budgets, mcp, money
from travel.models import Expense

from . import pages
from .factories import follow
from .test_budgets import Base


class ComingBackTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.ana)

    def call(self, user, tool, **arguments):
        out = mcp._tools_call(
            user, {"read", "write", "budget"}, {"name": tool, "arguments": arguments}, "mcp"
        )
        return json.loads(out["content"][0]["text"])

    def month(self, year, month):
        start = dt.date(year, month, 1)
        rows = money.rows_for(self.ana, start, budgets._month_end(start))
        return money.total(rows, self.cur)

    def test_a_work_cost_repaid_next_month_changes_neither_month(self):
        self.spend(40, "2026-11-10", "food")
        cost = self.spend(3000, "2026-11-12", is_work=True, claim="reimbursable")
        self.assertEqual((self.month(2026, 11).actual, self.month(2026, 11).owed), (D(40), D(3000)))
        self.call(
            self.ana,
            "mark_work_expenses",
            expense_ids=[cost.pk],
            status="reimbursed",
            paid_back_on="2026-12-15",
        )
        cost.refresh_from_db()
        self.assertEqual((cost.claim, cost.back_date), ("reimbursed", dt.date(2026, 12, 15)))
        november, december = self.month(2026, 11), self.month(2026, 12)
        self.assertEqual((november.actual, november.owed, november.paid_back), (D(40), 0, D(3000)))
        self.assertEqual((december.actual, december.owed, december.paid_back), (0, 0, 0))

    def test_a_bill_partly_covered_leaves_the_rest_in_its_month(self):
        bill = self.spend(
            200,
            "2026-11-20",
            "health",
            description="Made-up clinic",
            claim="claimed",
            back_from="Made-up insurer",
            back_part=D(150),
        )
        november = self.month(2026, 11)
        self.assertEqual((november.actual, november.owed), (D(50), D(150)))
        self.assertEqual(november.by_category["health"][1], D(50))
        # 100 comes first: 50 is still owed, and the month has not moved.
        self.call(
            self.ana,
            "mark_work_expenses",
            expense_ids=[bill.pk],
            status="claimed",
            paid_back_amount=100,
        )
        november = self.month(2026, 11)
        self.assertEqual(
            (november.actual, november.owed, november.paid_back), (D(50), D(50), D(100))
        )
        # The insurer closes it at 100: the 50 that never came is hers, in November.
        self.call(self.ana, "mark_work_expenses", expense_ids=[bill.pk], status="reimbursed")
        november = self.month(2026, 11)
        self.assertEqual((november.actual, november.owed, november.paid_back), (D(100), 0, D(100)))
        self.assertEqual(self.month(2026, 12).actual, 0)

    def test_a_refused_claim_counts_in_full(self):
        bill = self.spend(200, "2026-11-20", "health", claim="claimed", back_from="Made-up insurer")
        self.assertEqual(self.month(2026, 11).actual, 0)
        self.call(self.ana, "mark_work_expenses", expense_ids=[bill.pk], status="not_reimbursable")
        bill.refresh_from_db()
        self.assertEqual((bill.claim, bill.back_from), ("", ""))
        self.assertEqual(self.month(2026, 11).actual, D(200))

    def test_part_work_and_what_was_there_before_still_add_up(self):
        # A dinner of 90, 60 of it for work and paid back; and one reimbursed long ago.
        self.spend(90, "2026-12-03", "food", is_work=True, work_part=D(60), claim="reimbursable")
        self.spend(500, "2026-12-04", is_work=True, claim="reimbursed")
        self.spend(70, "2026-12-05", is_work=True)  # work, and never paid back
        t = self.month(2026, 12)
        self.assertEqual((t.actual, t.owed, t.paid_back, t.work), (D(100), D(60), D(500), D(70)))
        rows = money.rows_for(self.ana, dt.date(2026, 12, 1), dt.date(2026, 12, 31))
        self.assertEqual(sum(r.actual for r in rows), D(660))

    def test_another_currency_and_what_the_card_was_charged(self):
        other = "USD" if self.cur != "USD" else "EUR"
        Expense.objects.create(
            owner=self.ana,
            description="Made-up scan",
            date=dt.date(2026, 12, 2),
            actual=D(400),
            currency=other,
            charged=D(360),
            charged_currency=self.cur,
            claim="claimed",
            back_part=D(300),
        )
        t = self.month(2026, 12)
        # Three quarters of what the card was charged come back; a quarter is hers.
        self.assertEqual((t.actual, t.owed), (D(90), D(270)))

    def test_owed_is_still_owed_in_the_new_year_and_only_to_its_owner(self):
        self.spend(80, "2025-12-28", claim="reimbursable", back_from="Made-up shop")
        self.spend(30, "2026-12-01", is_work=True, work_for="Made-up studio", claim="claimed")
        props = pages.props(self.client, reverse("travel:money"))
        self.assertEqual(props["owed_back"]["total"], "110.00")
        self.assertEqual(
            {b["name"]: b["total"] for b in props["owed_back"]["by"]},
            {"Made-up shop": "80.00", "Made-up studio": "30.00"},
        )
        got = self.call(self.ana, "list_owed_to_me")
        self.assertEqual(got["paid_back_costs"]["total"], "110.00")
        self.assertEqual(len(got["paid_back_costs"]["expenses"]), 2)
        follow(self.bo, self.ana, level="full")
        self.assertEqual(self.call(self.bo, "list_owed_to_me")["paid_back_costs"]["expenses"], [])
        self.client.force_login(self.bo)
        self.assertEqual(
            pages.props(self.client, reverse("travel:money"))["owed_back"]["items"], []
        )

    def test_the_form_and_the_connector_take_the_same(self):
        saved = self.call(
            self.ana,
            "add_expense",
            description="Made-up clinic",
            actual=200,
            currency=self.cur,
            date="2026-12-02",
            claim="claimed",
            paid_back_by="Made-up insurer",
            comes_back_part=150,
        )
        back = saved["item"]["comes_back"]
        self.assertEqual(
            (back["from"], back["expected"], back["still_owed"]),
            ("Made-up insurer", "150.00", "150.00"),
        )
        expense = Expense.objects.get(pk=saved["id"])
        edit = reverse("travel:expense_edit", args=[expense.code])
        data = {
            "description": "Made-up clinic",
            "actual": "200",
            "currency": self.cur,
            "date": "2026-12-02",
            "category": "health",
            "claim": "reimbursed",
            "back_from": "Made-up insurer",
            "back_part": "150",
            "back_got": "120",
            "back_date": "2026-12-20",
        }
        self.client.post(edit, data)
        expense.refresh_from_db()
        self.assertEqual((expense.back_got, expense.back_date), (D(120), dt.date(2026, 12, 20)))
        self.assertEqual(self.month(2026, 12).actual, D(80))
        # More than was to come back is refused, and nothing changes.
        self.client.post(edit, {**data, "back_got": "180"})
        expense.refresh_from_db()
        self.assertEqual(expense.back_got, D(120))
        # No longer paid back: the rest is dropped with it.
        self.client.post(edit, {**data, "claim": ""})
        expense.refresh_from_db()
        self.assertEqual((expense.back_from, expense.back_part, expense.back_got), ("", None, None))

    def test_a_plain_cost_is_not_swept_in_and_an_amount_is_for_one(self):
        plain = self.spend(25, "2026-12-01")
        a = self.spend(10, "2026-12-01", claim="reimbursable")
        b = self.spend(10, "2026-12-02", claim="reimbursable")
        with self.assertRaises(mcp.RpcError):
            self.call(self.ana, "mark_work_expenses", expense_ids=[plain.pk], status="claimed")
        with self.assertRaises(mcp.RpcError):
            self.call(
                self.ana,
                "mark_work_expenses",
                expense_ids=[a.pk, b.pk],
                status="reimbursed",
                paid_back_amount=5,
            )
        self.assertEqual(self.month(2026, 12).owed, D(20))

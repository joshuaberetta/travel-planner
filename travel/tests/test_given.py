"""What is spent on others: a treat, a gift, a donation (travel/given.py)."""

import datetime as dt
import json
from decimal import Decimal as D

from django.urls import reverse

from travel import budgets, given, mcp, money
from travel.models import ExchangeRate, Expense

from .factories import follow, make_contact
from .pages import props
from .test_budgets import Base

ALL = {"read", "write", "budget"}


def call(user, tool, **arguments):
    out = mcp._tools_call(user, ALL, {"name": tool, "arguments": arguments}, "mcp")
    return json.loads(out["content"][0]["text"])


class GivenTests(Base):
    def others(self):
        sums = given.totals(self.ana, self.cur, 2026)
        return sums["month_total"], sums["year_total"]

    def spent(self):
        rows = money.rows_for(self.ana, dt.date(2026, 12, 1), dt.date(2026, 12, 31))
        totals = money.total(rows, self.cur)
        return totals.actual, totals.owed

    def owed(self):
        return sum(b.amount for b in money.balances(self.ana, self.cur)[0] if b.owes_you)

    def add(self, **arguments):
        arguments = {"description": "Made-up dinner", "date": "2026-12-05", **arguments}
        return call(self.ana, "add_expense", **arguments)["item"]

    def test_a_dinner_for_four_my_treat(self):
        saved = self.add(actual="100", category="food", for_others="treat", at_table=4, treated=3)
        self.assertEqual((saved["for_others"], saved["for_others_amount"]), ("treat", "75.00"))
        self.assertEqual(self.others(), (D(75), D(75)))
        # All of it is the user's own spending, under Food, and nothing is owed.
        self.assertEqual((self.spent(), self.owed()), ((D(100), D(0)), 0))
        rows = money.rows_for(self.ana, dt.date(2026, 12, 1), dt.date(2026, 12, 31))
        self.assertEqual(money.total(rows, self.cur).by_category["food"][1], D(100))

    def test_only_one_of_the_two_others_was_treated(self):
        self.add(actual="90", for_others="treat", at_table=3, treated=1)
        self.assertEqual(self.others(), (D(30), D(30)))

    def test_a_gift_counts_once(self):
        self.add(actual="50", own_category="Presents", for_others="gift")
        self.assertEqual(self.others(), (D(50), D(50)))
        self.assertEqual(self.spent(), (D(50), D(0)))
        got = call(self.ana, "get_for_others", year=2026)
        self.assertEqual((got["in_the_year"]["gift"], got["in_the_year"]["total"]), ("50.00",) * 2)
        self.assertEqual([e["for_others"] for e in got["expenses"]], ["50.00"])

    def test_paid_back_after_all_it_is_owed_and_not_given(self):
        saved = self.add(actual="60", for_others="treat")
        self.assertEqual(self.others(), (D(60), D(60)))
        self.add(id=saved["id"], claim="reimbursable", paid_back_by="Kit")
        self.assertEqual(self.others(), (D(0), D(0)))
        self.assertEqual(self.spent(), (D(0), D(60)))

    def test_another_currency_and_a_named_budget(self):
        other = "USD" if self.cur != "USD" else "EUR"
        day = dt.date(2026, 12, 5)
        for code in {other, self.cur} - {"EUR"}:
            ExchangeRate.objects.create(
                date=day, currency=code, per_euro=D(2 if code == other else 1)
            )
        shop = budgets.save_bucket(self.ana, name="Made-up shop", amount=500, period="month")
        self.add(actual="40", currency=other, for_others="donation")
        self.add(actual="10", for_others="gift", budget="Made-up shop")
        there = money.convert(D(40), other, self.cur, day)
        self.assertEqual(self.others(), (there + 10, there + 10))
        self.assertEqual(Expense.objects.filter(bucket=shop, given="gift").count(), 1)

    def test_parts_that_wont_come_back_become_a_treat_in_one_press(self):
        kit = make_contact(self.ana, "Kit")
        e = self.spend(100, "2026-12-05", paid_by=self.ana.person)
        e.split_with.set([kit])
        e.lost_with.set([kit])
        before = self.spent()
        self.assertEqual(self.others(), (D(0), D(0)))
        self.client.force_login(self.ana)
        page = props(self.client, reverse("travel:expense_edit", args=[e.code]))
        self.assertEqual(page["treat_url"], reverse("travel:expense_treat", args=[e.code]))
        self.client.post(page["treat_url"])
        self.assertEqual(self.others(), (D(50), D(50)))
        self.assertEqual(self.spent(), before)  # it was own spending already
        again = props(self.client, reverse("travel:expense_edit", args=[e.code]))
        self.assertEqual(again["treat_url"], "")

    def test_it_is_never_more_than_the_users_own_part_or_the_cost(self):
        kit = make_contact(self.ana, "Kit")
        e = self.spend(100, "2026-12-05", paid_by=self.ana.person, given="gift")
        e.split_with.set([kit])  # Kit owes half: only the user's half can be given
        self.assertEqual(given.amount_of(e), D(50))
        more = call(
            self.ana,
            "add_expense",
            description="Made up",
            actual="20",
            for_others="treat",
            for_others_amount="25",
        )
        self.assertIn("for_others_amount", more["fields"])
        all_of_us = call(
            self.ana,
            "add_expense",
            description="Made up",
            actual="20",
            for_others="treat",
            at_table=2,
            treated=2,
        )
        self.assertIn("treated", all_of_us["fields"])
        self.assertEqual(Expense.objects.filter(owner=self.ana).count(), 1)

    def test_the_line_on_money_and_its_list(self):
        self.add(actual="100", for_others="treat", at_table=4, treated=3)
        self.add(actual="12", description="Made-up lunch")
        self.client.force_login(self.ana)
        page = props(self.client, reverse("travel:money"))
        self.assertEqual((page["given"]["month"], page["given"]["year"]), ("75.00", "75.00"))
        self.assertEqual(page["given"]["kinds"], [{"label": "A treat", "total": "75.00"}])
        only = props(self.client, page["given"]["url"])
        self.assertTrue(only["given_only"])
        self.assertEqual([r["description"] for r in only["rows"]], ["Made-up dinner"])
        self.assertEqual(only["rows"][0]["given"], "A treat: 75.00 of 100.00")
        # Nobody who spends nothing on others is shown an empty line.
        self.client.force_login(self.bo)
        self.assertIsNone(props(self.client, reverse("travel:money"))["given"])

    def test_nobody_else_sees_any_of_it(self):
        follow(self.bo, self.ana, level="full")
        self.add(actual="77.70", description="Made-up treat for Bo", for_others="treat")
        self.assertEqual(call(self.bo, "get_for_others")["in_the_year"]["total"], "0.00")
        seen = json.dumps(call(self.bo, "get_overview")) + json.dumps(call(self.bo, "list_people"))
        self.client.force_login(self.bo)
        for name in ("dashboard", "money", "people"):
            seen += self.client.get(reverse(f"travel:{name}")).content.decode()
        self.assertNotIn("77.70", seen)
        self.assertNotIn("Made-up treat for Bo", seen)

    def test_the_website_form(self):
        self.client.force_login(self.ana)
        page = props(self.client, reverse("travel:expense_create"))
        for name in ("given", "given_amount", "given_table", "given_treated"):
            self.assertIn(name, page["form"]["fields"])
        self.client.post(
            reverse("travel:expense_create"),
            {
                "description": "Made-up dinner",
                "category": "food",
                "date": "2026-12-05",
                "actual": "100",
                "currency": self.cur,
                "paid_by": self.ana.person.pk,
                "given": "treat",
                "given_table": "4",
                "given_treated": "3",
            },
        )
        e = Expense.objects.get(owner=self.ana)
        # The counts are kept, not an amount: a changed cost is worked out again.
        self.assertEqual((e.given_amount, e.given_table, e.given_treated), (None, 4, 3))
        self.assertEqual(given.amount_of(e), D(75))

    def test_a_changed_cost_works_the_treat_out_again_but_a_typed_amount_stays(self):
        saved = self.add(actual="100", for_others="treat", at_table=4, treated=3)
        self.assertEqual(self.add(id=saved["id"], actual="120")["for_others_amount"], "90.00")
        typed = self.add(
            actual="100", description="Made-up lunch", for_others_amount="75", for_others="treat"
        )
        self.assertEqual(self.add(id=typed["id"], actual="120")["for_others_amount"], "75.00")
        self.assertEqual(self.others(), (D(165), D(165)))

    def test_a_treat_inside_a_split_counts_nothing_twice(self):
        # 120 between four, and one of them was treated: 30 was for others,
        # the user's own is 60 and two still owe 30 each.
        saved = self.add(actual="120", split_between=4)
        self.assertEqual((self.spent(), self.owed()), ((D(30), D(0)), D(90)))
        self.add(id=saved["id"], for_others="treat", at_table=4, treated=1)
        self.assertEqual((self.spent(), self.owed()), ((D(60), D(0)), D(60)))
        self.assertEqual(self.others(), (D(30), D(30)))
        # With people named, or other numbers, it says what to do instead.
        kit = make_contact(self.ana, "Kit")
        refused = call(
            self.ana,
            "add_expense",
            actual="80",
            split_with_ids=[kit.pk],
            for_others="treat",
            at_table=2,
            treated=1,
        )
        self.assertIn("treated", refused["fields"])

    def test_marking_it_for_others_never_moves_a_total(self):
        saved = self.add(actual="100", category="food")
        before = self.spent()
        for more in (
            {"for_others": "treat", "at_table": 4, "treated": 3},
            {"for_others": "gift"},
            {"for_others": "donation", "for_others_amount": "10"},
            {"for_others": ""},
        ):
            self.add(id=saved["id"], **more)
            self.assertEqual(self.spent(), before)

    def test_the_list_leads_with_the_part_and_adds_up_to_the_line(self):
        self.add(actual="100", for_others="treat", at_table=4, treated=3)
        self.client.force_login(self.ana)
        only = props(self.client, reverse("travel:money") + "?given=1")
        self.assertEqual(only["rows"][0]["given"], "A treat: 75.00 of 100.00")
        self.assertEqual(only["given"]["year"], "75.00")

    def test_a_treat_with_named_people_saves_once_they_are_ticked(self):
        kit = make_contact(self.ana, "Kit")
        saved = self.add(
            actual="80",
            split_with_ids=[kit.pk],
            for_others="treat",
            at_table=2,
            treated=1,
            not_paying_back_ids=[kit.pk],
        )
        self.assertEqual((saved["for_others"], saved["for_others_amount"]), ("treat", "40.00"))
        e = Expense.objects.get(pk=saved["id"])
        self.assertEqual((e.given_table, e.given_treated), (None, None))
        # Reopened, the form says what counts, though its boxes are empty.
        self.client.force_login(self.ana)
        page = props(self.client, reverse("travel:expense_edit", args=[e.code]))
        self.assertEqual(page["given_part"], "40.00 EUR")

    def test_split_by_amount_reads_a_thousands_sign(self):
        kit, bo = make_contact(self.ana, "Kit"), make_contact(self.ana, "Lian")
        self.client.force_login(self.ana)
        answer = self.client.post(
            reverse("travel:expense_create"),
            {
                "description": "Made-up rental",
                "date": "2026-12-06",
                "actual": "1,500",
                "currency": self.cur,
                "category": "lodging",
                "paid_by": self.ana.person.pk,
                "split_with": [kit.pk, bo.pk],
                "split_mode": "amount",
                "split_parts": f"me: 1,000; {kit.pk}: 250; {bo.pk}: 250",
            },
        )
        self.assertEqual(answer.status_code, 302, getattr(answer, "content", b"")[:300])
        e = Expense.objects.get(description="Made-up rental")
        self.assertEqual(e.split_parts, {"me": "1000", str(kit.pk): "250", str(bo.pk): "250"})

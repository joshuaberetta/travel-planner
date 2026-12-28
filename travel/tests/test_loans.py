"""Money lent. Everyone and every amount here is made up. The clock stands
at 25 December 2026."""

import datetime as dt
import json
from decimal import Decimal as D

from django.urls import reverse

from travel import account_data, budgets, loans, mcp, money
from travel.models import Loan

from . import pages
from .factories import follow
from .test_budgets import Base


class LoanTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.ana)

    def call(self, user, tool, **arguments):
        out = mcp._tools_call(
            user, {"read", "write", "budget"}, {"name": tool, "arguments": arguments}, "mcp"
        )
        return json.loads(out["content"][0]["text"])

    def spent(self, year, month):
        start = dt.date(year, month, 1)
        return money.total(
            money.rows_for(self.ana, start, budgets._month_end(start)), self.cur
        ).actual

    def test_a_loan_partly_repaid_is_owed_and_never_spending(self):
        self.spend(40, "2026-12-02")
        loan = loans.save(self.ana, to="Made-up studio", amount="500", day="2026-12-03")
        loans.repay(self.ana, loan, "200", "2026-12-20")
        state = loans.state(loan, self.cur)
        self.assertEqual((state.back, state.left), (D(200), D(300)))
        self.assertEqual(self.spent(2026, 12), D(40))
        props = pages.props(self.client, reverse("travel:money"))
        (row,) = props["lent"]["open"]
        self.assertEqual((row["to"], row["left"]), ("Made-up studio", f"300.00 {self.cur}"))
        self.assertEqual(props["owed_back"]["total"], "300.00")
        self.assertEqual(props["totals"]["actual"], "40.00")

    def test_no_more_comes_back_than_was_lent(self):
        loan = loans.save(self.ana, to="Kit", amount="100")
        loans.repay(self.ana, loan, "60")
        with self.assertRaisesMessage(loans.LoanError, "40.00"):
            loans.repay(self.ana, loan, "50")
        with self.assertRaises(loans.LoanError):
            loans.save(self.ana, amount="30", loan=loan)
        loans.repay(self.ana, loan, "40")
        self.assertEqual(loans.state(loan, self.cur).left, 0)
        self.assertEqual(pages.props(self.client, reverse("travel:money"))["lent"]["open"], [])

    def test_a_cost_paid_for_the_business_stands_under_the_same_name_once(self):
        loans.save(self.ana, to="Made-up studio", amount="500", day="2026-12-03")
        self.spend(120, "2026-12-04", claim="reimbursable", back_from="Made-up studio")
        self.spend(80, "2026-12-05", claim="claimed", back_from="Made-up insurer")
        props = pages.props(self.client, reverse("travel:money"))
        self.assertEqual(props["owed_back"]["total"], "700.00")
        self.assertEqual(
            {b["name"]: b["total"] for b in props["owed_back"]["by"]},
            {"Made-up studio": "620.00", "Made-up insurer": "80.00"},
        )
        got = self.call(self.ana, "list_owed_to_me")
        self.assertEqual(got["total"], "700.00")
        self.assertEqual(self.spent(2026, 12), 0)

    def test_written_off_is_no_longer_owed_and_still_not_spending(self):
        loan = loans.save(self.ana, to="Kit", amount="100", day="2026-12-01")
        loans.write_off(self.ana, loan)
        self.assertEqual(loans.state(loan, self.cur).left, 0)
        self.assertEqual(self.spent(2026, 12), 0)
        loans.write_off(self.ana, loan, False)
        self.assertEqual(loans.state(loan, self.cur).left, D(100))

    def test_the_page(self):
        new = reverse("travel:loan_new")
        self.client.post(new, {"to": "Made-up stall", "amount": "1,500", "date": "2026-12-01"})
        loan = Loan.objects.get(owner=self.ana)
        self.assertEqual((loan.amount, loan.currency), (D(1500), self.cur))
        edit = reverse("travel:loan_edit", args=[loan.pk])
        self.client.post(edit, {"do": "repay", "amount": "500", "date": "2026-12-10"})
        props = pages.props(self.client, edit)
        self.assertEqual((props["left"], len(props["repayments"])), (f"1,000.00 {self.cur}", 1))
        self.client.post(edit, {"do": "undo", "repayment": props["repayments"][0]["id"]})
        self.assertEqual(loans.state(loan, self.cur).left, D(1500))
        said = self.client.post(edit, {"do": "repay", "amount": "9999"}, follow=True)
        self.assertContains(said, "still owed")
        self.client.post(edit, {"do": "remove"})
        self.assertFalse(Loan.objects.exists())

    def test_the_connector(self):
        dry = self.call(
            self.ana, "save_loan", lent_to="Made-up studio", amount=500, date="2026-12-03",
            dry_run=True,
        )  # fmt: skip
        self.assertTrue(dry["dry_run"])
        self.assertFalse(Loan.objects.exists())
        made = self.call(self.ana, "save_loan", lent_to="Made-up studio", amount=500)
        pk = made["loan"]["id"]
        back = self.call(self.ana, "record_loan_repayment", id=pk, amount=200, date="2026-12-20")
        self.assertEqual(
            (back["loan"]["paid_back_so_far"], back["loan"]["still_owed"]), ("200.00", "300.00")
        )
        listed = self.call(self.ana, "list_owed_to_me")
        self.assertEqual([x["still_owed"] for x in listed["money_lent"]], ["300.00"])
        changed = self.call(self.ana, "save_loan", id=pk, note="Made-up note", written_off=True)
        self.assertEqual(changed["before"]["still_owed"], "300.00")
        self.assertEqual(changed["loan"]["still_owed"], "0.00")
        self.assertEqual(self.call(self.ana, "list_owed_to_me")["money_lent"], [])
        gone = self.call(self.ana, "remove_loan", id=pk)
        self.assertEqual(gone["removed"]["lent_to"], "Made-up studio")
        self.assertFalse(Loan.objects.exists())

    def test_only_the_owner_and_in_the_export(self):
        loan = loans.save(self.ana, to="Made-up studio", amount="500")
        loans.repay(self.ana, loan, "100")
        data = account_data.export(self.ana)
        self.assertEqual(
            [(x["to"], len(x["repayments"])) for x in data["loans"]], [("Made-up studio", 1)]
        )
        follow(self.bo, self.ana, level="full")
        self.assertEqual(self.call(self.bo, "list_owed_to_me")["money_lent"], [])
        for tool, more in (
            ("record_loan_repayment", {"amount": 5}),
            ("save_loan", {"note": "Made-up"}),
            ("remove_loan", {}),
        ):
            with self.assertRaises(mcp.RpcError):
                self.call(self.bo, tool, id=loan.pk, **more)
        self.client.force_login(self.bo)
        edit = reverse("travel:loan_edit", args=[loan.pk])
        self.assertEqual(self.client.get(edit).status_code, 404)
        self.assertEqual(self.client.post(edit, {"do": "remove"}).status_code, 404)
        self.assertEqual(pages.props(self.client, reverse("travel:money"))["lent"]["open"], [])
        self.assertTrue(Loan.objects.filter(pk=loan.pk).exists())
        self.ana.delete()
        self.assertFalse(Loan.objects.exists())

    def test_standing_in_a_shared_pot_is_listed_and_not_netted(self):
        from travel import costs

        from .factories import make_group_trip

        pot = make_group_trip(self.ana, "Made-up pot", members=[self.bo])
        pot.pot = True
        pot.save()
        me = pot.members.get(user=self.ana)
        costs.save_cost(
            self.ana,
            pot,
            {
                "description": "Made-up dinner",
                "amount": "100",
                "currency": self.cur,
                "date": "2026-12-05",
                "paid_by": me.pk,
                "parts": {m.pk: None for m in pot.members.all()},
            },
        )
        mine = self.call(self.ana, "list_owed_to_me")["in_shared_pots"]
        self.assertEqual([p["amount"] for p in mine["owed_to_user"]], [f"50.00 {self.cur}"])
        theirs = self.call(self.bo, "list_owed_to_me")["in_shared_pots"]
        self.assertEqual([p["amount"] for p in theirs["user_owes"]], [f"50.00 {self.cur}"])

"""Costs split with friends, outside a shared pot. Everyone and every amount
here is made up. The clock stands at 25 December 2026."""

import datetime as dt
import json
from decimal import Decimal as D

from django.urls import reverse

from travel import budgets, mcp, money, work
from travel.models import Expense

from . import pages
from .factories import make_contact, make_group_trip
from .test_budgets import Base


class SplitTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.ana)
        self.kit = make_contact(self.ana, "Kit")
        self.sam = make_contact(self.ana, "Sam")
        self.fay = make_contact(self.ana, "Fay")

    def call(self, user, tool, **arguments):
        out = mcp._tools_call(
            user, {"read", "write", "budget"}, {"name": tool, "arguments": arguments}, "mcp"
        )
        return out, json.loads(out["content"][0]["text"])

    def add(self, **arguments):
        arguments = {"description": "Made-up dinner", "actual": 100, "date": "2026-12-05"} | (
            arguments
        )
        out, got = self.call(self.ana, "add_expense", **arguments)
        self.assertFalse(out.get("isError"), got)
        return Expense.objects.get(pk=got["id"])

    def change(self, e, **arguments):
        out, got = self.call(self.ana, "add_expense", id=e.pk, **arguments)
        self.assertFalse(out.get("isError"), got)
        return got

    def spent(self, year=2026, month=12):
        start = dt.date(year, month, 1)
        rows = money.rows_for(self.ana, start, budgets._month_end(start))
        return money.total(rows, self.cur).actual

    def owed(self):
        return sum(b.amount for b in money.balances(self.ana, self.cur)[0] if b.owes_you)

    def test_a_dinner_split_four_ways_without_names(self):
        e = self.add(split_between=4)
        self.assertEqual((self.spent(), self.owed()), (D(25), D(75)))
        self.change(e, unnamed_paid_back=1)
        self.assertEqual((self.spent(), self.owed()), (D(25), D(50)))
        # One of them won't pay: that part is own spending, in December.
        self.change(e, unnamed_not_paying_back=1)
        self.assertEqual((self.spent(), self.owed()), (D(50), D(25)))
        self.assertEqual(self.spent(2027, 1), 0)

    def test_the_same_with_names_and_settling_one(self):
        e = self.add(split_with_ids=[self.kit.pk, self.sam.pk, self.fay.pk])
        self.assertEqual((self.spent(), self.owed()), (D(25), D(75)))
        self.client.post(reverse("travel:settle", args=[self.kit.pk]))
        self.assertEqual((self.spent(), self.owed()), (D(25), D(50)))
        self.client.post(reverse("travel:settle", args=[self.sam.pk]), {"lost": 1})
        self.assertEqual(list(e.lost_with.all()), [self.sam])
        self.assertEqual((self.spent(), self.owed()), (D(50), D(25)))
        props = pages.props(self.client, reverse("travel:money"))
        self.assertEqual([(b["person"], b["size"]) for b in props["balances"]], [("Fay", "25.00")])
        self.assertEqual(props["split_owed"], "25.00")

    def test_names_and_people_not_named_together(self):
        self.add(split_with_ids=[self.kit.pk], split_between=4)
        got = {b.name: b.amount for b in money.balances(self.ana, self.cur)[0]}
        self.assertEqual(got, {"Kit": D(25), "People not named": D(50)})

    def test_uneven_in_the_ways_a_pot_has(self):
        both = [self.kit.pk, self.sam.pk]
        for mode, parts, mine, kit in (
            ("shares", {"me": 2, str(self.kit.pk): 1, str(self.sam.pk): 1}, 50, 25),
            ("percent", {"me": 10, str(self.kit.pk): 60, str(self.sam.pk): 30}, 10, 60),
            ("amount", {"me": 20, str(self.kit.pk): 70, str(self.sam.pk): 10}, 20, 70),
        ):
            e = self.add(split_with_ids=both, split_mode=mode, split_parts=parts)
            s = money.split_of(e)
            self.assertEqual((s.mine, s.each[self.kit.pk]), (D(mine), D(kit)), mode)
            self.assertEqual(self.spent(), D(mine), mode)
            self.assertEqual(self.owed(), D(100 - mine), mode)
            e.delete()

    def test_what_does_not_add_up_is_refused(self):
        both = [self.kit.pk, self.sam.pk]
        for arguments in (
            {"split_mode": "amount", "split_parts": {"me": 20, str(self.kit.pk): 70}},
            {"split_mode": "percent", "split_parts": {"me": 50, str(self.kit.pk): 60}},
            {"split_mode": "shares"},
            {"split_mode": "shares", "split_parts": {"me": 1, "999999": 1}},
        ):
            out, got = self.call(
                self.ana,
                "add_expense",
                description="Made-up dinner",
                actual=100,
                split_with_ids=both,
                **arguments,
            )
            self.assertTrue(out.get("isError"), got)
        # People not named take an equal part, and only when the user paid.
        for arguments in (
            {"split_between": 4, "split_mode": "shares", "split_parts": {"me": 2}},
            {"split_between": 4, "paid_by_id": self.kit.pk},
            {"split_between": 2, "split_with_ids": both},
        ):
            out, got = self.call(
                self.ana, "add_expense", description="Made-up dinner", actual=100, **arguments
            )
            self.assertTrue(out.get("isError"), got)
        self.assertFalse(Expense.objects.exists())

    def test_what_the_user_owes_is_kept_apart(self):
        self.add(split_with_ids=[self.kit.pk])
        self.add(description="Made-up taxi", actual=40, paid_by_id=self.kit.pk, split_with_ids=[
            self.kit.pk
        ])  # fmt: skip
        got = sorted((b.name, b.amount) for b in money.balances(self.ana, self.cur)[0])
        self.assertEqual(got, [("Kit", D(-20)), ("Kit", D(50))])
        self.assertEqual(self.spent(), D(70))
        _out, listed = self.call(self.ana, "list_owed_to_me")
        split = listed["from_split_expenses"]
        self.assertEqual(split["total_owed_to_user"], "50.00")
        self.assertEqual([x["amount"] for x in split["user_owes"]], ["20.00"])
        self.assertEqual(listed["total"], "50.00")
        props = pages.props(self.client, reverse("travel:money"))
        self.assertEqual((props["split_owed"], props["split_owing"]), ("50.00", "20.00"))

    def test_partly_for_work_and_split_still_adds_up(self):
        self.add(
            split_with_ids=[self.kit.pk],
            is_work=True,
            work_part=40,
            work_for="Made-up employer",
            claim="reimbursable",
        )
        start = dt.date(2026, 12, 1)
        totals = money.total(money.rows_for(self.ana, start, budgets._month_end(start)), self.cur)
        # Half is Kit's. Of the user's half, 20 comes back from work.
        self.assertEqual((totals.actual, totals.owed, self.owed()), (D(30), D(20), D(50)))
        self.assertEqual(totals.actual + totals.owed + self.owed(), D(100))

    def test_splits_made_before_keep_their_figures(self):
        e = self.spend(100, "2026-12-05", paid_by=self.ana.person)
        e.split_with.set([self.kit, self.sam])
        self.assertEqual((e.split_mode, e.split_parts, e.split_unnamed), ("equal", {}, 0))
        self.assertEqual(self.spent(), D("33.33"))
        got = {b.name: b.amount for b in money.balances(self.ana, self.cur)[0]}
        self.assertEqual(got, {"Kit": D("33.33"), "Sam": D("33.33")})

    def test_the_same_dinner_moved_into_a_pot_is_counted_once(self):
        e = self.add(split_between=2)
        self.assertEqual((self.spent(), self.owed()), (D(50), D(50)))
        pot = make_group_trip(self.ana, "Made-up pot", members=[self.bo])
        pot.pot = True
        pot.save()
        work.to_pot(self.ana, e, pot)
        self.assertFalse(Expense.objects.filter(pk=e.pk).exists())
        self.assertEqual((self.spent(), self.owed()), (D(50), 0))

    def test_the_website_form(self):
        new = reverse("travel:expense_create")
        fields = pages.props(self.client, new)["form"]["fields"]
        for name in ("split_ways", "split_mode", "split_parts", "lost_with"):
            self.assertIn(name, fields)
        data = {
            "description": "Made-up dinner",
            "category": "food",
            "date": "2026-12-05",
            "actual": "100",
            "currency": self.cur,
            "paid_by": self.ana.person.pk,
            "split_with": [self.kit.pk],
            "split_ways": "4",
        }
        self.client.post(new, data)
        e = Expense.objects.get()
        self.assertEqual((e.split_unnamed, self.spent(), self.owed()), (2, D(25), D(75)))
        edit = reverse("travel:expense_edit", args=[e.code])
        fields = pages.props(self.client, edit)["form"]["fields"]
        self.assertEqual(str(fields["split_ways"]["value"]), "4")
        # Uneven, typed with names.
        self.client.post(
            edit,
            data | {"split_ways": "", "split_mode": "shares", "split_parts": "me: 3, Kit: 1"},
        )
        e.refresh_from_db()
        self.assertEqual(e.split_parts, {"me": "3", str(self.kit.pk): "1"})
        self.assertEqual((e.split_unnamed, self.spent(), self.owed()), (0, D(75), D(25)))
        fields = pages.props(self.client, edit)["form"]["fields"]
        # By id: the form's own number boxes, one a person, send and read them so.
        self.assertEqual(fields["split_parts"]["value"], f"me: 3, {self.kit.pk}: 1")

    def test_the_connector_says_how_it_is_split(self):
        e = self.add(split_with_ids=[self.kit.pk], split_between=4)
        got = self.change(e, unnamed_paid_back=1, not_paying_back_ids=[self.kit.pk])
        split = got["item"]["split"]
        self.assertEqual((split["mode"], split["your_part"]), ("equal", "25.00"))
        self.assertEqual(split["others"][0]["state"], "not paying back")
        self.assertEqual(
            split["not_named"],
            {"people": 2, "part_each": "25.00", "paid_back": 1, "not_paying_back": 0},
        )
        self.assertEqual((self.spent(), self.owed()), (D(50), D(25)))
        # Another change leaves the split as it is.
        self.change(e, notes="Made-up note")
        e.refresh_from_db()
        self.assertEqual((e.split_unnamed, e.split_unnamed_back), (2, 1))

    def test_only_the_owner_sees_it(self):
        self.add(split_between=4)
        self.assertEqual(money.balances(self.bo, self.cur)[0], [])
        self.client.force_login(self.bo)
        self.assertEqual(pages.props(self.client, reverse("travel:money"))["balances"], [])
        said = self.client.post(reverse("travel:settle", args=[self.kit.pk]))
        self.assertEqual(said.status_code, 404)

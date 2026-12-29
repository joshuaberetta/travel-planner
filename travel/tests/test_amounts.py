"""One way to read an amount: the same written forms through everything that
takes one. All amounts are made up."""

import json
from decimal import Decimal as D

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import amounts, budgets, claims, costs, group, loans, lookalike, pots
from travel import board as boards
from travel.models_board import Party, Via

from . import pages
from .factories import follow, full_menu, invite_to, make_user

WRITTEN = {
    "1200": "1200",
    "1,200": "1200",
    "1.200": "1200",
    "1 200": "1200",
    "1200,00": "1200",
    "1.200,50": "1200.50",
    "12,50": "12.50",
    "12.50": "12.50",
    "١٢٠٠": "1200",
    "١٢٫٥٠": "12.50",
}


class AmountTests(TestCase):
    def setUp(self):
        self.alex, self.robin = make_user("alex"), make_user("robin")
        self.today = timezone.localdate()
        self.client.force_login(self.alex)

    def check(self, read):
        for text, want in WRITTEN.items():
            with self.subTest(text):
                self.assertEqual(D(str(read(text))), D(want))

    def pot(self):
        follow(self.alex, self.robin)
        pot = pots.create(self.alex, "Alex and Robin")
        group.accept(self.robin, group.invite_user(self.alex, pot, self.robin))
        return pot

    def test_the_reader_itself(self):
        self.check(amounts.read_amount)

    def test_the_page_reads_them_the_same(self):
        """One list for both: CostForm.test.ts reads it too."""
        shared = settings.BASE_DIR / "frontend/src/app/components/amounts.json"
        for text, want in json.loads(shared.read_text(encoding="utf-8")):
            with self.subTest(text):
                self.assertEqual(amounts.read_amount(text), None if want is None else D(want))

    def test_the_expense_form(self):
        full_menu(self.alex)

        def read(text):
            reply = self.client.post(
                reverse("travel:expense_create"),
                {
                    "description": "Lamp",
                    "category": "other",
                    "date": self.today.isoformat(),
                    "actual": text,
                    "currency": "EUR",
                    "confirm_duplicate": "1",
                },
            )
            self.assertEqual(reply.status_code, 302)
            return self.alex.expenses.latest("pk").actual

        self.check(read)

    def test_a_pot_cost(self):
        pot = self.pot()
        me = group.joined(pot).get(user=self.alex)

        def read(text):
            data = {"description": "Lamp", "amount": text, "currency": "EUR", "paid_by": me.pk}
            data["parts"] = {me.pk: ""}
            return costs.save_cost(self.alex, pot, {**data, "date": self.today}).amount

        self.check(read)

    def test_a_named_budget(self):
        bucket = budgets.save_bucket(self.alex, "Garden", amount="5", currency="EUR")
        self.check(lambda text: budgets.save_bucket(self.alex, bucket=bucket, amount=text).amount)

    def test_money_lent(self):
        self.check(lambda text: loans.save(self.alex, to="Kit", amount=text).amount)

    def test_a_claim_payment(self):
        invite_to(self.alex, "claims")
        claim = claims.save_claim(self.alex, {"title": "Ankle", "country": "PT"})
        day = self.today.isoformat()
        visit = claims.add_visit(
            self.alex, claim, {"kind": "clinic", "provider": "Clinic A", "date": day}
        )
        self.check(
            lambda text: (
                claims.add_payment(
                    self.alex, claim, {"visit": visit.pk, "amount": text, "currency": "EUR"}
                ).amount
            )
        )

    def test_a_board_offer(self):
        board, _token = boards.create(self.alex, "Car for the spring")
        by = (board, Party.ASSISTANT, Via.CONNECTOR)
        card = boards.add_card(*by, "A car", "Automatic.", Party.GUEST)

        first = boards.add_offer(board, card, Party.GUEST, Via.LINK, {"vendor": "Sol Cars"})

        def read(text):
            first.refresh_from_db()
            boards.update_offer(board, first, *by[1:], first.version, {"price": text})
            first.refresh_from_db()
            return first.price

        self.check(read)
        self.assertEqual(D(read("0")), D(0))
        self.assertEqual(D(read(150.5)), D("150.50"))
        self.assertIsNone(read(""))
        self.assertIsNone(read(None))
        for bad, says in (("-5", "zero or more"), ("-12,50", "zero or more"), ("soon", "a number")):
            with self.assertRaisesMessage(boards.ServiceError, says):
                read(bad)

    def test_the_duplicate_check(self):
        def read(text):
            """The one cost entered before that this text is taken for."""
            (line,) = lookalike.lines(self.alex, text, "EUR", self.today)
            return line.partition("”")[0].removeprefix("“")

        for amount in ("1200", "1200.50", "12.50"):
            self.alex.expenses.create(
                description=amount, date=self.today, actual=D(amount), currency="EUR"
            )
        self.check(read)
        for unclear in ("", None, "soon", "1,2,3"):
            self.assertEqual(lookalike.lines(self.alex, unclear, "EUR", self.today), [])

    def test_a_pot_asks_the_second_time_however_it_is_written(self):
        pot = self.pot()
        me = group.joined(pot).get(user=self.alex)
        url = reverse("travel:group_costs", args=[pot.code])
        data = {
            "do": "add",
            "description": "Sofa",
            "amount": "1,200",
            "currency": "EUR",
            "category": "other",
            "date": self.today.isoformat(),
            "paid_by": me.pk,
            "split": "equal",
            **{f"in_{m.pk}": "on" for m in group.joined(pot)},
        }
        self.client.post(url, data)
        self.assertEqual([c.amount for c in pot.costs.all()], [D(1200)])
        page = pages.post_page(self.client, url, data).json()
        self.assertIn("“Sofa”", pages.text(page))
        self.assertEqual(pot.costs.count(), 1)
        self.client.post(url, {**data, "confirm_duplicate": "1"})
        self.assertEqual(pot.costs.count(), 2)

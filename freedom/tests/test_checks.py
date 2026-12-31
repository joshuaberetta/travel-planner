import json
from datetime import date
from decimal import Decimal
from unittest import mock

from django.db import transaction

from freedom import checks, worth
from freedom.models import Check, CheckValue
from travel import loans, money
from travel.models import ExchangeRate
from travel.tests import pages

from .base import Base

G = checks.Given
NOV, DEC = date(2026, 11, 28), date(2026, 12, 20)


class Money(Base):
    """Per euro: 0.90 francs in November, 0.95 in December, and no other."""

    def setUp(self):
        super().setUp()
        for name in ("_fetch", "_fetch_second"):
            patch = mock.patch.object(money, name, return_value=None)
            patch.start()
            self.addCleanup(patch.stop)
        for day, rate in ((NOV, "0.90"), (DEC, "0.95")):
            ExchangeRate.objects.create(date=day, currency="CHF", per_euro=Decimal(rate))
        self.robin.profile.home_currency = "EUR"
        self.robin.profile.save()
        self.funds = worth.save(self.robin, name="Funds")
        self.pension = worth.save(self.robin, name="Pension", currency="CHF", kind="locked")
        self.savings = worth.save(self.robin, name="Savings", kind="cash")
        self.loan = worth.save(self.robin, name="Study loan", kind="debt")

    def given(self, funds, pension, savings, loan):
        return {
            self.funds.code: G(funds),
            self.pension.code: G(pension),
            self.savings.code: G(savings),
            self.loan.code: G(loan),
        }

    def two(self):
        checks.save(self.robin, NOV, self.given("10,000", "900", "2.000,50", "1500"))
        checks.save(self.robin, DEC, self.given("10800", "950", "2000.50", "1400"), "500")
        return checks.history(self.robin)


class SumTests(Money):
    def test_totals_change_and_what_was_put_in(self):
        november, december = self.two()
        self.assertEqual(november.total, Decimal("11500.50"))  # 10000 + 1000 + 2000.50 - 1500
        self.assertEqual((november.change, november.market), (None, None))
        self.assertEqual(december.total, Decimal("12400.50"))
        self.assertEqual((december.change, december.market), (Decimal("900.00"), Decimal("400.00")))
        self.assertEqual(december.free, Decimal("11400.50"))
        self.assertEqual(december.by_kind["locked"], Decimal("1000.00"))
        self.assertEqual(december.by_kind["debt"], Decimal("-1400.00"))
        self.assertEqual(sum(december.by_kind.values()), december.total)

    def test_an_account_left_out_of_the_newer_check_is_not_taken_for_the_market(self):
        checks.save(self.robin, NOV, self.given("10,000", "900", "2000", "1500"))
        lines = self.given("10300", None, "2000", "1500")
        lines[self.pension.code] = G(left_out=True)
        checks.save(self.robin, DEC, lines, "500")
        december = checks.history(self.robin)[-1]
        self.assertEqual(december.only_one, ["Pension"])
        self.assertEqual((december.change, december.market), (Decimal("-700.00"), None))
        shown = pages.props(self.client, "/worth/")["checks"][-1]
        self.assertEqual((shown["change"], shown["market"]), (-700.0, None))
        self.assertEqual((shown["new_money"], shown["only_one"]), (500.0, ["Pension"]))
        read = self.data(self.robin, "get_net_worth")
        self.assertIn('"change_not_put_in": null', json.dumps(read))
        self.assertIn("Pension", json.dumps(read))
        self.assertIn("change_not_put_in_reason", json.dumps(read))

    def test_an_account_first_added_later_is_not_taken_for_the_market(self):
        lines = self.given("10,000", None, "2000", "0")
        lines[self.pension.code] = G(left_out=True)
        checks.save(self.robin, NOV, lines)
        checks.save(self.robin, DEC, self.given("10300", "950", "2000", "0"), "500")
        december = checks.history(self.robin)[-1]
        # The loan holds nothing in either, so it is in neither.
        self.assertEqual(december.only_one, ["Pension"])
        self.assertEqual((december.change, december.market), (Decimal("1300.00"), None))

    def test_the_same_accounts_in_both_still_say_what_the_market_did(self):
        december = self.two()[-1]
        self.assertEqual((december.only_one, december.market), ([], Decimal("400.00")))

    def test_without_what_was_put_in_nothing_is_said_of_the_market(self):
        self.two()
        first, second = Check.objects.filter(owner=self.robin)
        checks.save(self.robin, DEC, {}, new_money="", code=second.code)
        self.assertIsNone(checks.history(self.robin)[-1].market)

    def test_a_saved_value_stays_when_rates_change(self):
        self.two()
        ExchangeRate.objects.update(per_euro=Decimal("2"))
        self.assertEqual(checks.history(self.robin)[0].total, Decimal("11500.50"))
        # Saved again with another amount changed: this one is still as it was.
        first = Check.objects.get(date=NOV)
        checks.save(self.robin, NOV, self.given("10000", "900", "3000", "1500"), code=first.code)
        self.assertEqual(checks.history(self.robin)[0].total, Decimal("12500.00"))
        row = CheckValue.objects.get(check_of=first, holding=self.pension)
        self.assertEqual((row.value, row.rate_source), (Decimal("1000.00"), "day"))

    def test_no_rate_asks_for_the_value_and_guesses_nothing(self):
        coin = worth.save(self.robin, name="Far coins", currency="KZT", kind="cash")
        lines = self.given("1", "1", "1", "1") | {coin.code: G("5000")}
        with self.assertRaises(checks.Problems) as caught:
            checks.save(self.robin, DEC, lines)
        self.assertEqual(set(caught.exception.by_line), {coin.code})
        self.assertIn("EUR", caught.exception.by_line[coin.code])
        self.assertEqual(Check.objects.count(), 0)
        lines[coin.code] = G("5000", "9.10")
        saved = checks.save(self.robin, DEC, lines)
        row = saved.values.get(holding=coin)
        self.assertEqual((row.value, row.rate, row.rate_source), (Decimal("9.10"), None, "typed"))
        # A change elsewhere leaves the typed value; emptying it asks again.
        checks.save(self.robin, DEC, {self.funds.code: G("2")}, code=saved.code)
        self.assertEqual(saved.values.get(holding=coin).value, Decimal("9.10"))
        with self.assertRaises(checks.Problems):
            checks.save(self.robin, DEC, {coin.code: G("5000", "")}, code=saved.code)

    def test_a_day_without_a_rate_of_its_own_uses_the_one_before_and_says_so(self):
        saved = checks.save(self.robin, date(2026, 12, 22), self.given("1", "950", "1", "1"))
        self.assertEqual(saved.values.get(holding=self.pension).rate_source, "near")

    def test_what_is_refused(self):
        good = self.given("1", "1", "1", "1")
        for day, lines, where in (
            (NOV, {k: v for k, v in good.items() if k != self.funds.code}, self.funds.code),
            (NOV, good | {self.funds.code: G("")}, self.funds.code),
            (NOV, good | {self.funds.code: G("lots")}, self.funds.code),
            (NOV, good | {self.loan.code: G("-5")}, self.loan.code),
            (NOV, good | {"nope12": G("5")}, "nope12"),
            (date(2027, 1, 5), good, ""),
            ("", good, ""),
        ):
            with self.subTest(day=day, where=where):
                with self.assertRaises(checks.Problems) as caught:
                    checks.save(self.robin, day, lines)
                self.assertIn(where, caught.exception.by_line)
        checks.save(self.robin, NOV, good)
        with self.assertRaises(checks.Problems):
            checks.save(self.robin, NOV, good)
        self.assertEqual(Check.objects.count(), 1)

    def test_an_account_in_the_red_and_one_left_out(self):
        lines = self.given("100", None, "-40", "0")
        lines[self.pension.code] = G(left_out=True)
        checks.save(self.robin, NOV, lines, "\u2212250")
        only = checks.history(self.robin)[0]
        self.assertEqual((only.total, only.new_money), (Decimal("60.00"), Decimal("-250.00")))
        self.assertEqual(len(only.rows), 3)

    def test_an_earlier_main_currency_is_changed_at_the_rate_of_its_day(self):
        self.robin.profile.home_currency = "CHF"
        self.robin.profile.save()
        checks.save(self.robin, NOV, self.given("0", "900", "0", "0"))
        self.robin.profile.home_currency = "EUR"
        self.robin.profile.save()
        checks.save(self.robin, DEC, self.given("0", "950", "0", "0"))
        first, second = checks.history(self.robin)
        self.assertEqual((first.currency, first.total), ("EUR", Decimal("1000.00")))
        self.assertEqual(second.change, Decimal("0.00"))

    def test_an_account_with_totals_keeps_its_currency_and_side(self):
        self.two()
        for change in ({"currency": "USD"}, {"kind": "debt"}):
            with self.assertRaises(worth.WorthError), transaction.atomic():
                worth.save(self.robin, code=self.funds.code, **change)
        with self.assertRaises(worth.WorthError):
            worth.remove(self.robin, self.funds.code)
        worth.save(self.robin, code=self.funds.code, closed=True)
        self.assertEqual(checks.history(self.robin)[0].total, Decimal("11500.50"))
        lines = self.given(None, "1", "1", "1")
        del lines[self.funds.code]
        checks.save(self.robin, date(2026, 12, 21), lines)  # a closed one isn't asked for

    def test_money_lent_is_offered(self):
        self.assertIsNone(checks.lent(self.robin, "EUR"))
        loan = loans.save(self.robin, to="Sam", amount="300", currency="EUR", day="2026-12-01")
        loans.repay(self.robin, loan, "120", "2026-12-10")
        loans.save(self.robin, to="Bo", amount="95", currency="CHF", day="2026-12-20")
        self.assertEqual(checks.lent(self.robin, "EUR"), Decimal("280.00"))


class PageTests(Money):
    def form(self, **lines):
        names = {h.code: h for h in worth.holdings(self.robin)}
        by_name = {h.name.split()[0].lower(): code for code, h in names.items()}
        return {f"amount-{by_name[k]}": v for k, v in lines.items()}

    def test_add_change_and_delete(self):
        first = pages.props(self.client, "/worth/check/")
        self.assertEqual([x["amount"] for x in first["lines"]], ["", "", "", ""])
        form = {
            "date": "2026-11-28",
            **self.form(funds="100", pension="90", savings="5", study="3"),
        }
        r = self.client.post("/worth/check/", form)
        self.assertRedirects(r, "/worth/", fetch_redirect_response=False)
        # Next month's form starts from it, and says so.
        line = pages.props(self.client, "/worth/check/")["lines"][0]
        self.assertEqual((line["amount"], line["since"]), ("100.00", "28 Nov 2026"))
        shown = pages.props(self.client, "/worth/")["checks"]
        self.assertEqual([c["total"] for c in shown], [202.0])
        url = shown[0]["url"]
        self.assertEqual(pages.props(self.client, url)["lines"][1]["amount"], "90.00")
        self.client.post(url, {**form, "note": "Bonus month"})
        self.assertEqual(pages.props(self.client, "/worth/")["checks"][0]["note"], "Bonus month")
        self.client.post(url, {"do": "remove"})
        self.assertEqual(Check.objects.count(), 0)

    def test_a_day_that_has_a_check_points_to_it(self):
        form = {
            "date": "2026-11-28",
            **self.form(funds="100", pension="90", savings="5", study="3"),
        }
        self.client.post("/worth/check/", form)
        there = pages.props(self.client, "/worth/")["checks"][0]["url"]
        again = pages.post_page(self.client, "/worth/check/", form)
        self.assertEqual(again.status_code, 422)
        self.assertEqual(again.json()["props"]["same_day_url"], there)
        self.assertEqual(pages.props(self.client, "/worth/check/")["same_day_url"], "")
        self.assertEqual(Check.objects.count(), 1)

    def test_a_mistake_keeps_what_was_typed_and_leaves_nothing_in_the_session(self):
        form = {
            "date": "2026-11-28",
            "note": "Quellmar",
            **self.form(funds="73519", pension="?", savings="5", study="3"),
        }
        r = self.client.post("/worth/check/", form, HTTP_X_PAGE="1")
        self.assertEqual(r.status_code, 422)
        props = r.json()["props"]
        self.assertEqual((props["lines"][0]["amount"], props["note"]), ("73519", "Quellmar"))
        self.assertTrue(props["lines"][1]["error"])
        self.assertNotIn("Funds", str(dict(self.client.session)))
        self.assertNotIn("73519", str(dict(self.client.session)))


class ToolTests(Money):
    def rows(self, *amounts):
        held = (self.funds, self.pension, self.savings, self.loan)
        return [
            {"account": h.code, "amount": a}
            for h, a in zip(held, amounts, strict=True)
            if a is not None
        ]

    def test_preview_save_change_read_and_delete(self):
        given = {"date": "2026-11-28", "values": self.rows(10000, "900", 2000.5, 1500)}
        dry = self.data(self.robin, "save_net_worth_check", **given, dry_run=True)
        self.assertEqual(dry["check"]["total"], "11500.50")
        self.assertEqual(Check.objects.count(), 0)
        kept = self.data(self.robin, "save_net_worth_check", **given)["check"]
        change = {"date": "2026-11-28", "values": [{"account": self.funds.code, "amount": 11000}]}
        changed = self.data(self.robin, "save_net_worth_check", **change, note="Checked")
        self.assertTrue(changed["changes_a_check_that_exists"])
        self.assertEqual(changed["check"]["total"], "12500.50")
        read = self.data(self.robin, "get_net_worth")
        self.assertEqual(read["newest_check"]["total"], "12500.50")
        self.assertEqual(read["days_since_newest"], 27)
        one = self.data(self.robin, "get_net_worth", check=kept["code"])["check"]
        self.assertEqual((one["note"], len(one["values"])), ("Checked", 4))
        dry = self.data(self.robin, "delete_net_worth_check", check=kept["code"], dry_run=True)
        self.assertEqual(dry["would_delete"]["date"], "2026-11-28")
        self.data(self.robin, "delete_net_worth_check", check=kept["code"])
        self.assertEqual(Check.objects.count(), 0)

    def test_a_missing_amount_is_asked_for_by_name(self):
        rows = self.rows("1", None, "1", "1")
        result = self.call(self.robin, "save_net_worth_check", date="2026-11-28", values=rows)
        self.assertTrue(result["isError"])
        self.assertIn("Pension", str(result))
        self.data(
            self.robin,
            "save_net_worth_check",
            date="2026-11-28",
            values=rows,
            leave_out=[self.pension.code],
        )

    def test_a_plain_number_has_no_thousands_sign(self):
        rows = self.rows(123.456, 0, 0, 0)
        saved = self.data(self.robin, "save_net_worth_check", date="2026-11-28", values=rows)
        self.assertEqual(saved["check"]["total"], "123.46")

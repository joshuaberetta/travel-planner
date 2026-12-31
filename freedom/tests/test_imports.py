from datetime import date
from decimal import Decimal

from freedom import checks, imports, worth
from freedom.models import Check, CheckValue, Holding, Import
from travel import account_data
from travel.tests import pages

from .test_checks import DEC, NOV, Money

WIDE = """Date\tFunds\tPension\tOld savings\tStudy loan\tPut in\tTotal
2026-11-28\t€ 10,000.00\t1,000\t2,000.50\t-1,500\t\t11,500.50
2026-12-20\t10800\t1,000.00\t-\t(1,400)\t500\t10,400
"""


class ReadTests(Money):
    def test_figures_as_spreadsheets_write_them(self):
        for written, meant in {
            "€ 1,234.50": "1234.50",
            "1.234,50 €": "1234.50",
            "CHF 1'234.50": "1234.50",
            "1234.50 CHF": "1234.50",
            "(1,500)": "-1500",
            "-$1,500": "-1500",
            "- 1500": "-1500",
            "\u22121500": "-1500",
            "10234.56789": "10234.57",
            "1,234.56789": "1234.57",
            "0.123": "0.12",
            "0": "0",
            "١٢٣٤": "1234",
            "US$ 12": "12",
        }.items():
            self.assertEqual(imports.number(written), Decimal(meant), written)
        for no in ("3%", "abc", "1.2.3", "", "=A1", "12-14"):
            self.assertIsNone(imports.number(no), no)

    def test_days_are_never_guessed(self):
        read = lambda *days: list(imports._days(list(days)).values())  # noqa: E731
        self.assertEqual(read("2026-03-04", "4.3.2026"), [date(2026, 3, 4)] * 2)
        self.assertEqual(read("03/04/2026"), [None])
        self.assertEqual(read("03/04/2026", "31/05/2026")[0], date(2026, 4, 3))
        self.assertEqual(read("03/04/2026", "05/31/2026")[0], date(2026, 3, 4))
        self.assertEqual(read("31/12/2025", "12/31/2025"), [None, None])
        self.assertEqual(read("2026-02-30", "soon", "1/2/26"), [None] * 3)

    def test_a_row_for_each_account_is_read_too(self):
        sheet = imports.parse(
            'date,account,value\n2026-11-28,Funds,"1,000"\n2026-11-28,Total,1000\n'
        )
        self.assertEqual([(r.account, r.value) for r in sheet.rows], [("Funds", "1,000")])
        self.assertEqual(sheet.days[NOV]["total"], "1000")
        for bad in ("", "date,Funds", "Funds,Cash\n1,2", "date,Total,Total\n2026-11-28,1,1"):
            with self.assertRaises(worth.WorthError):
                imports.parse(bad)


class LookTests(Money):
    def look(self, pasted=WIDE, own=False, **said):
        said = said or {"Old savings": {"kind": "cash", "currency": "EUR"}}
        self.sheet, self.said = imports.parse(pasted, own), said
        return imports.look(self.robin, self.sheet, said)

    def save(self, found, accept=False):
        return imports.save(self.robin, self.sheet, self.said, found.token, accept)

    def test_sums_stand_next_to_the_users_own_totals(self):
        found = self.look()
        self.assertEqual((found.problems, found.unknown), ([], []))
        self.assertEqual([d.sum for d in found.days], [Decimal("11500.50"), Decimal("10400.00")])
        self.assertEqual([d.difference for d in found.days], [Decimal(0), Decimal(0)])
        self.assertEqual([h.name for h in found.new], ["Old savings"])
        self.assertEqual((Check.objects.count(), Holding.objects.count()), (0, 4))
        self.save(found)
        november, december = checks.history(self.robin)
        self.assertEqual((november.total, december.total), (Decimal("11500.50"), Decimal("10400")))
        # Old savings is in November alone, so the market isn't told apart from it.
        self.assertEqual((december.new_money, december.market), (Decimal(500), None))
        self.assertEqual(december.only_one, ["Old savings"])
        self.assertEqual(november.check.given_total, Decimal("11500.50"))
        # The pension was given in the main currency: what it is in francs is worked out.
        row = CheckValue.objects.get(check_of__date=NOV, holding=self.pension)
        self.assertEqual((row.value, row.amount), (Decimal(1000), Decimal(900)))
        self.assertEqual(row.rate_source, "imported")

    def test_an_early_month_without_an_account_says_nothing_of_the_market(self):
        gap = (
            "Date\tFunds\tPension\tPut in\n2026-11-28\t10,000\t\t\n2026-12-20\t10300\t1,000\t500\n"
        )
        self.save(self.look(gap))
        december = checks.history(self.robin)[-1]
        self.assertEqual(december.only_one, ["Pension"])
        self.assertEqual((december.new_money, december.market), (Decimal("500.00"), None))

    def test_a_difference_over_one_stops_until_it_is_accepted(self):
        found = self.look(WIDE.replace("11,500.50", "11,501.50"))
        self.assertEqual(found.off, [])  # one is rounding
        found = self.look(WIDE.replace("11,500.50", "11,501.51"))
        self.assertEqual([d.date for d in found.off], [NOV])
        with self.assertRaises(imports.NotAsSeen):
            self.save(found)
        self.assertEqual((Check.objects.count(), Import.objects.count()), (0, 0))
        self.save(found, accept=True)
        state = checks.history(self.robin)[0]
        self.assertEqual(state.total, Decimal("11500.50"))
        self.assertEqual(checks.as_data(state)["own_total_given"], "11501.51")

    def test_only_what_was_looked_at_is_saved(self):
        found = self.look()
        for sheet, said in (
            (imports.parse(WIDE.replace("10800", "10800.01")), self.said),
            (self.sheet, {"Old savings": {"kind": "locked", "currency": "EUR"}}),
        ):
            with self.assertRaises(imports.NotAsSeen):
                imports.save(self.robin, sheet, said, found.token, True)
        with self.assertRaises(imports.NotAsSeen):
            self.save(imports.Preview("EUR", [], [], [], ""))
        self.assertEqual(Check.objects.count(), 0)

    def test_what_is_wrong_is_said_and_nothing_is_saved(self):
        checks.save(self.robin, NOV, self.given("1", "1", "1", "1"))
        wide = WIDE.replace("10800", "lots") + "2027-01-05\t1\t1\t1\t1\t\t1\n"
        found = self.look(wide)
        said = " ".join(found.problems)
        for part in ("Write an amount", "hasn't come", "a check for that day already"):
            self.assertIn(part, said)
        self.assertEqual(found.token, "")
        with self.assertRaises(worth.WorthError):
            self.save(found)
        twice = self.look("date,account,value\n2026-12-20,Funds,1\n2026-12-20,funds,2\n", x={})
        self.assertIn("twice", twice.problems[0])

    def test_nobody_guesses_what_a_new_account_is_and_a_column_can_be_left_out(self):
        self.assertEqual(self.look(x={}).unknown, ["Old savings"])
        found = self.look(**{"old savings": {"skip": True}})
        self.assertEqual((found.new, [d.date for d in found.off]), ([], [NOV]))

    def test_figures_in_each_accounts_own_currency(self):
        found = self.look("Date;Funds;Pension;Total\n2026-11-28;100;900;1100\n", own=True, x={})
        self.assertEqual((found.days[0].sum, found.off), (Decimal(1100), []))
        self.assertEqual(found.days[0].lines[1].source, "day")
        # From before there is any rate, both have to be given.
        found = self.look("date,account,value\n2020-01-31,Pension,900\n", x={})
        self.assertIn("no rate", found.problems[0])
        found = self.look("date,account,value,amount\n2020-01-31,Pension,900,980\n", x={})
        self.assertEqual((found.problems, found.days[0].sum), ([], Decimal(900)))

    def test_undo_takes_out_all_of_it_and_nothing_else(self):
        kept = checks.save(self.robin, date(2026, 12, 1), self.given("1", "1", "1", "1"))
        batch = self.save(self.look())
        self.assertEqual(imports.held(self.robin)[0]["checks"], 2)
        with self.assertRaises(worth.WorthError):
            imports.undo(self.kit, batch.code)
        self.assertEqual(imports.undo(self.robin, batch.code), {"checks": 2, "accounts": 1})
        self.assertEqual(list(Check.objects.all()), [kept])
        self.assertEqual((Holding.objects.count(), Import.objects.count()), (4, 0))

    def test_an_account_from_an_import_stays_when_a_later_check_has_it(self):
        batch = self.save(self.look())
        new = next(h for h in worth.holdings(self.robin) if h.name == "Old savings")
        given = {new.code: checks.Given("5")} | {
            h.code: checks.Given(left_out=True) for h in worth.holdings(self.robin) if h != new
        }
        checks.save(self.robin, date(2026, 12, 24), given)
        self.assertEqual(imports.undo(self.robin, batch.code)["accounts"], 0)
        self.assertEqual(checks.history(self.robin)[0].total, Decimal(5))

    def test_changing_an_imported_check_keeps_the_other_values(self):
        self.save(self.look())
        check = Check.objects.get(date=NOV)
        given = {self.funds.code: checks.Given("9000", ""), self.pension.code: checks.Given("900")}
        checks.save(self.robin, NOV, given, code=check.code)
        self.assertEqual(checks.history(self.robin)[0].total, Decimal("10500.50"))
        self.assertEqual(
            pages.props(self.client, f"/worth/check/{check.code}/")["given_total"], "11,500.50"
        )

    def test_deleting_the_account_removes_imports(self):
        self.save(self.look())
        account_data.delete_account(self.robin)
        self.assertEqual((Import.objects.count(), Check.objects.count()), (0, 0))


class PageTests(Money):
    def post(self, **data):
        r = self.client.post("/worth/import/", {"text": WIDE, **data}, HTTP_X_PAGE="1")
        return r, r.json().get("props") if "json" in r.get("Content-Type", "") else None

    def test_paste_look_and_save(self):
        self.assertEqual(self.client.get("/worth/import/").status_code, 200)
        r, seen = self.post()
        self.assertEqual(r["Cache-Control"], "private, no-store")
        self.assertEqual(seen["accounts"][0]["name"], "Old savings")
        self.assertEqual(seen["accounts"][0]["kind"], "invested")  # asked about on the page
        self.assertTrue(seen["preview"]["token"])
        form = {"name-0": "Old savings", "kind-0": "cash", "currency-0": "EUR"}
        # Changed since the preview: shown again, not saved.
        r, again = self.post(do="save", token=seen["preview"]["token"], **form)
        self.assertEqual((r.status_code, Check.objects.count()), (422, 0))
        self.assertIn("preview", again["error"])
        self.post(do="save", token=again["preview"]["token"], **form)
        self.assertEqual(Check.objects.count(), 2)
        (batch,) = pages.props(self.client, "/worth/")["imports"]
        self.assertEqual(batch["checks"], 2)
        self.client.post("/worth/import/", {"do": "undo", "code": batch["code"]})
        self.assertEqual(Check.objects.count(), 0)

    def test_nothing_of_it_waits_in_the_session_and_others_find_no_page(self):
        r, _seen = self.post(text="nonsense Zumbrax")
        self.assertEqual(r.status_code, 422)
        self.assertNotIn("Zumbrax", str(dict(self.client.session)))
        self.client.force_login(self.kit)
        self.assertEqual(self.client.get("/worth/import/").status_code, 404)
        self.assertEqual(self.client.post("/worth/import/", {"text": WIDE}).status_code, 404)


class ToolTests(Money):
    ROWS = [
        {"date": "2026-11-28", "account": "Funds", "value": 10000},
        {"date": "2026-11-28", "account": "Pillar", "value": 1000, "amount": "900"},
        {"date": "2026-12-20", "account": "Funds", "value": "10800.00"},
    ]
    DAYS = [{"date": "2026-11-28", "total": 11000}, {"date": "2026-12-20", "total": 10900}]
    ACCOUNTS = [{"name": "Pillar", "kind": "locked", "currency": "CHF"}]

    def test_a_preview_first_then_a_yes_then_undo(self):
        args = {"rows": self.ROWS, "days": self.DAYS}
        self.assertIn("dry_run first", str(self.call(self.robin, "import_net_worth", **args)))
        seen = self.data(self.robin, "import_net_worth", **args, dry_run=True)
        self.assertEqual((seen["accounts_nobody_described"], seen["preview"]), (["Pillar"], None))
        args["accounts"] = self.ACCOUNTS
        seen = self.data(self.robin, "import_net_worth", **args, dry_run=True)
        self.assertEqual(seen["days_that_differ"], [DEC.isoformat()])
        self.assertEqual(
            (seen["days"][0]["own_total"], seen["days"][0]["vagemo_total"]),
            ("11000.00", "11000.00"),
        )
        self.assertEqual((Check.objects.count(), Holding.objects.count()), (0, 4))
        args["preview"] = seen["preview"]
        self.assertTrue(self.call(self.robin, "import_net_worth", **args)["isError"])
        saved = self.data(self.robin, "import_net_worth", **args, accept_differences=True)
        self.assertEqual(saved["checks"], 2)
        (listed,) = self.data(self.robin, "get_net_worth")["imports"]
        self.assertEqual((listed["code"], listed["first"]), (saved["import"], "2026-11-28"))
        undo = {"import": saved["import"]}
        self.data(self.robin, "undo_net_worth_import", **undo, dry_run=True)
        self.assertEqual(Check.objects.count(), 2)
        done = self.data(self.robin, "undo_net_worth_import", **undo)
        self.assertEqual(done["deleted"], {"checks": 2, "accounts": 1})

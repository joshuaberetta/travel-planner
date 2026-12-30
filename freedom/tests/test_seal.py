"""Nothing readable is stored, and a key that doesn't fit changes nothing."""

import io
import logging
from unittest import mock

from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.test import override_settings

from freedom import checks, goal, imports, seal, worth
from freedom.models import Check, Goal, GoalTarget, Holding, KeyMark
from travel import account_data
from travel.tests import pages
from travel.tests.factories import invite_to, make_user

from .base import OTHER_KEY, Base


def stored() -> str:
    """Every row of every table, as the database holds it."""
    out = []
    with connection.cursor() as cursor:
        for table in connection.introspection.table_names():
            cursor.execute(f'SELECT * FROM "{table}"')
            out += [repr(row) for row in cursor.fetchall()]
    return "\n".join(out)


class SealTests(Base):
    NAME = "Zumbrax Broker"

    def test_the_database_and_the_logs_hold_no_name(self):
        said = io.StringIO()
        handler = logging.StreamHandler(said)
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)
        self.client.post("/worth/account/", {"name": self.NAME, "currency": "CHF"})
        self.client.post("/worth/account/", {"name": self.NAME, "currency": "CHF"})  # refused
        self.data(self.robin, "save_net_worth_account", name="Quellmar Pension", kind="locked")
        self.call(self.robin, "save_net_worth_account", name="Quellmar Pension")  # refused
        first, second = worth.holdings(self.robin)
        self.assertEqual((first.currency, second.name), ("CHF", "Quellmar Pension"))
        form = {
            "date": "2026-12-01",
            f"amount-{first.code}": "73519.84",
            f"value-{first.code}": "80462.17",
            f"amount-{second.code}": "",
            "new_money": "6248.39",
            "note": "Brimwick",
        }
        self.assertEqual(self.client.post("/worth/check/", form).status_code, 422)
        self.client.post("/worth/check/", {**form, f"out-{second.code}": "on"})
        rows = [{"account": second.code, "amount": 51937.26}]
        self.data(
            self.robin,
            "save_net_worth_check",
            date="2026-12-02",
            values=rows,
            leave_out=[first.code],
        )
        self.assertEqual(Check.objects.count(), 2)
        paste = {"text": "Date\tVorlund Fund\tTotal\n2026-11-01\t41837.55\t41937.66\n"}
        seen = self.client.post("/worth/import/", paste, HTTP_X_PAGE="1").json()["props"]
        paste |= {"name-0": "Vorlund Fund", "kind-0": "cash", "currency-0": "EUR"}
        for accept in ({}, {"accept": "on"}):  # refused, then saved
            token = {"token": seen["preview"]["token"], "do": "save"}
            r = self.client.post("/worth/import/", paste | token | accept, HTTP_X_PAGE="1")
            seen = r.json()["props"] if r.status_code == 422 else seen
        self.assertEqual(Check.objects.count(), 3)
        plan = {"amount": "918273.64", "monthly": "1357.91", "low": "0", "high": "4"}
        self.client.post("/worth/goal/", plan | {"living": "2468.13", "income": "x"})  # refused
        self.client.post("/worth/goal/", plan | {"living": "2468.13", "income": "4826.17"})
        self.data(self.robin, "save_freedom_goal", amount=827364.55)
        self.assertEqual(GoalTarget.objects.count(), 1)
        self.client.get("/worth/")
        self.client.get("/search/?q=Zumbrax")
        dump = io.StringIO()
        call_command("dumpdata", "freedom", stdout=dump)
        for text in (stored(), said.getvalue(), dump.getvalue()):
            for private in (
                "Zumbrax",
                "Quellmar",
                *("Brimwick", "Vorlund", "41837", "41937"),
                *("918273", "1357.91", "2468.13", "4826.17", "827364"),
                *("73519", "80462", "6248.39", "51937"),
            ):
                self.assertNotIn(private, text)
        self.assertIn("gAAAA", dump.getvalue())

    @override_settings(ADMINS=[("Admin", "admin@example.org")], DEBUG=False)
    def test_an_error_report_holds_nothing_that_was_typed(self):
        self.client.raise_request_exception = False
        with mock.patch("freedom.checks.save", side_effect=RuntimeError("boom")):
            r = self.client.post("/worth/check/", {"date": "2026-12-01", "note": "Brimwick"})
        self.assertEqual(r.status_code, 500)
        self.assertIn("boom", mail.outbox[0].body)
        self.assertNotIn("Brimwick", mail.outbox[0].body)

    def test_a_dump_can_be_loaded_again(self):
        worth.save(self.robin, name=self.NAME)
        with io.StringIO() as dump:
            call_command("dumpdata", "freedom", stdout=dump)
            text = dump.getvalue()
        Holding.objects.all().delete()
        from django.core import serializers

        for row in serializers.deserialize("json", text):
            row.save()
        self.assertEqual(worth.holdings(self.robin)[0].name, self.NAME)

    def test_with_another_key_nothing_is_shown_and_nothing_saved(self):
        worth.save(self.robin, name=self.NAME)
        with override_settings(PRIVATE_MONEY_KEY=OTHER_KEY):
            page = self.client.get("/worth/", HTTP_X_PAGE="1")
            self.assertEqual((page.status_code, page.json()["component"]), (503, "Locked"))
            self.client.post("/worth/account/", {"name": "Second"})
            for tool in ("get_net_worth", "save_net_worth_account"):
                self.assertIn("right key", str(self.call(self.robin, tool)))
            with self.assertRaises(seal.CannotOpen):
                worth.save(self.robin, name="Second")
            self.assertIn("unreadable", account_data.export(self.robin)["freedom"])
        self.assertEqual((Holding.objects.count(), KeyMark.objects.count()), (1, 1))
        self.assertEqual(pages.props(self.client, "/worth/")["holdings"][0]["name"], self.NAME)

    def test_the_download_holds_it_and_deleting_the_account_removes_it(self):
        worth.save(self.robin, name=self.NAME, kind="locked", locked_until="2040-01-01")
        self.robin.profile.invited = []
        self.robin.profile.save()
        found = account_data.export(self.robin)["freedom"]["accounts"]
        self.assertEqual((found[0]["name"], found[0]["locked_until"]), (self.NAME, "2040-01-01"))
        self.assertEqual(account_data.export(self.robin)["freedom"]["checks"], [])
        goal.save(self.robin, amount="9", monthly="1", low="0", high="1", income="3")
        goals = account_data.export(self.robin)["freedom"]["goals"]
        self.assertEqual((goals[0]["amount"], goals[0]["monthly_income"]), ("9.00", "3.00"))
        self.assertNotIn("freedom", account_data.export(self.kit))
        account_data.delete_account(self.robin)
        self.assertEqual(Holding.objects.count() + Goal.objects.count(), 0)

    def test_an_account_can_be_deleted_whatever_the_key(self):
        for key in (OTHER_KEY, ""):
            with self.subTest(key=key):
                user = make_user(f"bo{len(key)}")
                invite_to(user, "freedom")
                h = worth.save(user, name=self.NAME)
                checks.save(user, "2026-12-01", {h.code: checks.Given("5")})
                sheet = imports.parse("Date,Old one,Total\n2026-11-01,5,5\n")
                said = {"Old one": {"kind": "cash"}}
                goal.save(user, amount="9", monthly="1", low="0", high="1")
                imports.save(user, sheet, said, imports.look(user, sheet, said).token)
                with override_settings(PRIVATE_MONEY_KEY=key):
                    account_data.delete_account(user)
                left = [m.objects.count() for m in (Holding, Check, Goal, GoalTarget)]
                self.assertEqual(sum(left), 0)

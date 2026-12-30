"""Nothing readable is stored, and a key that doesn't fit changes nothing."""

import io
import logging

from django.core.management import call_command
from django.db import connection
from django.test import override_settings

from freedom import seal, worth
from freedom.models import Holding, KeyMark
from travel import account_data
from travel.tests import pages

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
        self.assertEqual(len(worth.holdings(self.robin)), 2)
        dump = io.StringIO()
        call_command("dumpdata", "freedom", stdout=dump)
        for text in (stored(), said.getvalue(), dump.getvalue()):
            self.assertNotIn("Zumbrax", text)
            self.assertNotIn("Quellmar", text)
        self.assertIn("gAAAA", dump.getvalue())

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
        self.assertNotIn("freedom", account_data.export(self.kit))
        account_data.delete_account(self.robin)
        self.assertEqual(Holding.objects.count(), 0)

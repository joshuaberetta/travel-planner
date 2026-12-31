"""The traveller's vaccinations: sealed, theirs alone, and off until switched on."""

import json
from datetime import date, timedelta

from cryptography.fernet import Fernet
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from travel import account_data, assistant, mcp, plug, vaccines
from travel.models_vaccines import VaccineDose

from . import pages
from .factories import make_user

KEY = Fernet.generate_key().decode()
SCOPES = {"read", "write", "budget", "vaccinations"}
TODAY = date(2026, 12, 25)
ON = {"VACCINATIONS_ENABLED": True, "PRIVATE_MONEY_KEY": KEY}


@override_settings(**ON)
class Base(TestCase):
    def setUp(self):
        self.robin, self.kit = make_user("robin"), make_user("kit")
        self.client.force_login(self.robin)

    def dose(self, vaccine="typhoid", on="2026-01-10", user=None, **more):
        return vaccines.save(user or self.robin, {"vaccine": vaccine, "date": on, **more})

    def rpc(self, user, method, scopes=SCOPES, **params):
        """As views_mcp.endpoint does: a permission that isn't theirs is dropped."""
        scopes = set(scopes) - (set(plug.all_scopes()) - set(plug.scopes(user)))
        return mcp.handle(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, user, scopes, "mcp:X"
        )

    def call(self, tool, /, user=None, scopes=SCOPES, **arguments):
        reply = self.rpc(user or self.robin, "tools/call", scopes, name=tool, arguments=arguments)
        return reply["result"] if "result" in reply else reply["error"]

    def tools(self, scopes=SCOPES):
        return {t["name"] for t in self.rpc(self.robin, "tools/list", scopes)["result"]["tools"]}


class RecordTests(Base):
    def test_a_vaccine_stands_once_with_its_newest_dose(self):
        self.dose("rabies", "2026-11-01", dose=1, of=3, until="2026-11-08")
        self.dose("rabies", "2026-11-08", dose=2, of=3, until="2026-11-22")
        self.dose("typhoid", "2024-02-01", until="2027-02-01")
        self.dose("yellow_fever", "2020-02-01", certificate=True)
        self.dose("hepatitis_a", "2026-10-01", until="2027-10-01")
        self.dose("other", "2026-10-01", name="Made-up fever", dose=1, of=2)
        rows = vaccines.record(self.robin, TODAY)
        self.assertEqual(
            [(v.label, v.state, len(v.doses)) for v in rows],
            [
                ("Rabies", "due", 2),
                ("Typhoid", "soon", 1),
                ("Made-up fever", "unfinished", 1),
                ("Hepatitis A", "ok", 1),
                ("Yellow fever", "no_end", 1),
            ],
        )
        says = [v.says.replace("\xa0", " ") for v in rows]
        self.assertEqual(says[0], "Next dose was due on 22 Nov 2026")
        self.assertEqual(says[2], "Dose 1 of 2, no date for the next one")

    def test_nothing_is_filled_in_for_them(self):
        d = self.dose("yellow_fever")
        self.assertIsNone(d.until)
        self.assertEqual(vaccines.record(self.robin, TODAY)[0].says, "No end date")

    def test_what_makes_no_sense_is_refused_by_field(self):
        good = {"vaccine": "typhoid", "date": "2026-01-10"}
        for wrong, field in (
            ({"vaccine": "potion"}, "vaccine"),
            ({"vaccine": "other"}, "name"),
            ({"date": ""}, "date"),
            ({"date": "last May"}, "date"),
            ({"date": (TODAY + timedelta(400)).isoformat()}, "date"),
            ({"of": 3}, "dose"),
            ({"dose": 4, "of": 3}, "of"),
            ({"dose": 0}, "dose"),
            ({"until": "2026-01-10"}, "until"),
            ({"note": "Certificate XK-1234567"}, "note"),
        ):
            with self.subTest(wrong), self.assertRaises(vaccines.VaccineError) as caught:
                vaccines.save(self.robin, {**good, **wrong})
            self.assertIn(field, caught.exception.errors)
        self.assertEqual(VaccineDose.objects.count(), 0)
        self.dose(note="Clinic by the station, asked on 2026-01-09")  # a date is no number

    def test_nothing_readable_is_in_the_database(self):
        self.dose("other", name="Made-up fever", note="By the station", until="2031-05-06")
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM travel_vaccinedose")
            stored = repr(cursor.fetchall())
        for word in ("fever", "station", "2031", "2026-01-10", "vaccine"):
            self.assertNotIn(word, stored)
        self.assertNotIn("fever", str(VaccineDose.objects.get()))

    def test_it_is_in_their_download_and_goes_with_the_account(self):
        self.dose(note="Left arm")
        self.dose("rabies", user=self.kit)
        rows = account_data.export(self.robin)["vaccinations"]
        self.assertEqual([(r["name"], r["note"]) for r in rows], [("Typhoid", "Left arm")])
        with override_settings(VACCINATIONS_ENABLED=False):
            self.assertEqual(len(account_data.export(self.robin)["vaccinations"]), 1)
        self.robin.delete()
        self.assertEqual([d.label for d in vaccines.doses(self.kit)], ["Rabies"])


class PageTests(Base):
    def post(self, name, data, *args, client=None):
        return pages.post_page(client or self.client, reverse(f"travel:{name}", args=args), data)

    def test_adding_changing_and_deleting(self):
        given = {"vaccine": "rabies", "date": "2026-11-01", "dose": "1", "of": "3"}
        self.assertEqual(self.post("vaccine_new", {**given, "certificate": "on"}).status_code, 302)
        saved = vaccines.doses(self.robin)[0]
        self.assertTrue(saved.certificate)
        page = pages.page(self.client, reverse("travel:vaccines"))
        self.assertEqual(page["props"]["vaccines"][0]["name"], "Rabies")
        self.assertNotIn("Rabies", json.dumps(page["shared"]))  # what it says after saving
        after = pages.props(self.client, reverse("travel:vaccine_new") + f"?after={saved.code}")
        fields = after["form"]["fields"]
        self.assertEqual(
            [fields[k]["value"] for k in ("vaccine", "dose", "of")], ["rabies", "2", "3"]
        )
        self.post("vaccine_edit", {**given, "until": "2026-11-08"}, saved.code)
        changed = vaccines.doses(self.robin)[0]
        self.assertEqual((changed.until, changed.certificate), (date(2026, 11, 8), False))
        self.post("vaccine_edit", given, saved.code)
        self.assertIsNone(vaccines.doses(self.robin)[0].until)  # emptied
        self.post("vaccine_delete", {}, saved.code)
        self.assertEqual(vaccines.doses(self.robin), [])

    def test_a_mistake_is_said_at_its_field(self):
        response = self.post("vaccine_new", {"vaccine": "other", "date": "2026-11-01"})
        self.assertEqual(response.status_code, 422)
        self.assertTrue(response.json()["props"]["form"]["fields"]["name"]["errors"])

    def test_nobody_else_gets_to_a_dose(self):
        code = self.dose().code
        self.client.force_login(self.kit)
        given = {"vaccine": "rabies", "date": "2026-11-01"}
        self.assertEqual(self.post("vaccine_edit", given, code).status_code, 404)
        self.assertEqual(self.post("vaccine_delete", {}, code).status_code, 404)
        asked = self.client.get(reverse("travel:vaccine_new") + f"?after={code}")
        self.assertEqual(asked.status_code, 404)
        self.assertNotIn("Typhoid", pages.text(pages.page(self.client, reverse("travel:vaccines"))))
        self.assertEqual(vaccines.get(self.robin, code).vaccine, "typhoid")

    def test_no_browser_or_proxy_keeps_it(self):
        response = self.client.get(reverse("travel:vaccines"))
        self.assertEqual(response["Cache-Control"], "private, no-store")

    def test_signed_out(self):
        self.client.logout()
        response = self.client.get(reverse("travel:vaccines"))
        self.assertIn("/accounts/login/", response["Location"])

    def test_it_is_a_tab_of_to_do(self):
        tabs = pages.page(self.client, reverse("travel:todo"))["shared"]
        self.assertIn(reverse("travel:vaccines"), json.dumps(tabs))


class OffTests(Base):
    def test_off_or_without_a_key_it_does_not_exist(self):
        self.dose()
        for how in ({"VACCINATIONS_ENABLED": False}, {"PRIVATE_MONEY_KEY": ""}):
            with self.subTest(how), override_settings(**how):
                for name in ("vaccines", "vaccine_new"):
                    self.assertEqual(self.client.get(reverse(f"travel:{name}")).status_code, 404)
                todo = self.client.get(reverse("travel:todo"))
                self.assertNotContains(todo, "/vaccinations/")
                self.assertFalse({t for t in self.tools() if "vaccination" in t})
                self.assertNotIn("vaccinations", plug.scopes(self.robin))
                self.assertNotIn("accinations", plug.for_vee(self.robin))

    def test_with_another_key_nothing_is_shown_or_saved(self):
        self.dose()
        with override_settings(PRIVATE_MONEY_KEY=Fernet.generate_key().decode()):
            response = self.client.get(reverse("travel:vaccines"))
            self.assertEqual(response.status_code, 503)
            self.assertTrue(self.call("list_vaccinations")["isError"])
            with self.assertRaises(vaccines.sealing.CannotOpen):
                self.dose()
            self.assertIn("unreadable", account_data.export(self.robin)["vaccinations"])
        self.assertEqual(len(vaccines.doses(self.robin)), 1)

    def test_it_is_not_by_invitation(self):
        from travel import switches

        self.assertNotIn("vaccinations", switches.invitable())
        self.assertEqual(switches.invited(self.robin), set())


class ConnectorTests(Base):
    def test_only_with_its_own_permission(self):
        self.dose()
        names = {"list_vaccinations", "save_vaccination", "remove_vaccination"}
        self.assertEqual(names - self.tools(), set())
        self.assertEqual(names & self.tools({"read", "write", "budget"}), set())
        refused = self.call("list_vaccinations", scopes={"read", "write", "budget"})
        self.assertIn("Unknown tool", refused["message"])

    def test_no_app_reads_of_it_before_it_asks(self):
        from travel.scopes import Scopes

        self.assertNotIn("vaccinations", Scopes().get_available_scopes())
        self.assertNotIn("vaccinations", Scopes().get_default_scopes())

    def test_add_preview_change_and_remove(self):
        given = {
            "vaccine": "typhoid",
            "date": "2026-01-10",
            "valid_until_or_next_due": "2029-01-10",
        }
        self.assertTrue(
            self.call("save_vaccination", **given, dry_run=True)["structuredContent"]["dry_run"]
        )
        self.assertEqual(vaccines.doses(self.robin), [])
        dose = self.call("save_vaccination", **given)["structuredContent"]["dose"]
        self.call("save_vaccination", code=dose["code"], has_certificate=True)
        held = vaccines.get(self.robin, dose["code"])
        self.assertEqual((held.until, held.certificate), (date(2029, 1, 10), True))
        self.call("save_vaccination", code=dose["code"], valid_until_or_next_due=None)
        self.assertIsNone(vaccines.get(self.robin, dose["code"]).until)
        listed = self.call("list_vaccinations")["structuredContent"]["vaccinations"]
        self.assertEqual([(v["name"], v["state"]) for v in listed], [("Typhoid", "no_end")])
        self.assertTrue(
            self.call("remove_vaccination", user=self.kit, code=dose["code"])["isError"]
        )
        self.call("remove_vaccination", code=dose["code"], dry_run=True)
        self.assertEqual(len(vaccines.doses(self.robin)), 1)
        self.call("remove_vaccination", code=dose["code"])
        self.assertEqual(vaccines.doses(self.robin), [])

    def test_vee_has_no_tool_for_it(self):
        self.dose()
        with override_settings(AGENT_ENABLED=True):
            self.assertIn("You can't see it", plug.for_vee(self.robin))
            self.assertNotIn("Typhoid", plug.for_vee(self.robin))
        source = open(assistant.__file__, encoding="utf-8").read()
        self.assertNotIn("vaccin", source)


class SealTests(Base):
    def test_a_dump_is_sealed_too(self):
        import io

        self.dose("other", name="Made-up fever")
        out = io.StringIO()
        call_command("dumpdata", "travel.vaccinedose", stdout=out)
        self.assertNotIn("Made-up", out.getvalue())
        self.assertIn("gAAAA", out.getvalue())

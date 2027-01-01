"""The visas a traveller holds and the days left: sealed, theirs alone, and off
until switched on. The test clock is 25 Dec 2026. Every name, place and visa
here is made up."""

import json
from datetime import date, timedelta

from cryptography.fernet import Fernet
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from travel import account_data, held_visas, mcp, nav, plug, visa, visa_rules
from travel.models import Person
from travel.models_visas import HeldVisa

from . import pages
from .factories import make_place, make_stay, make_user, share

KEY = Fernet.generate_key().decode()
SCOPES = {"read", "write", "budget", "visas"}
WHO = [{"title": "Made-up ministry", "url": "https://visas.example.org/rules"}]
ON = {"VISAS_ENABLED": True, "PRIVATE_MONEY_KEY": KEY}


def d(text):
    return date.fromisoformat(text)


@override_settings(**ON)
class Base(TestCase):
    def setUp(self):
        self.robin, self.kit = make_user("robin"), make_user("kit")
        self.ana = Person.objects.create(owner=self.robin, name="Ana")
        self.client.force_login(self.robin)

    def passports(self, codes, person=None):
        whose = person or self.robin.profile
        whose.nationalities = codes
        whose.save()

    def visa(self, area="TH", start="2027-01-01", end="2027-06-30", user=None, code="", **more):
        given = {"area": area, "start": start, "end": end, **more}
        return held_visas.save(user or self.robin, given, code)

    def stay(self, country, start, end, person=None, **more):
        spots = {"TH": (18.8, 98.9), "FR": (45.7, 4.8), "ES": (41.6, -0.9), "JP": (35.0, 135.7)}
        spots |= {"GH": (5.6, -0.2), "NR": (-0.5, 166.9)}
        place = make_place(f"Town {country}", *spots[country], country)
        return make_stay(person or self.robin.person, place, d(start), d(end), **more)

    def free(self, passport="AU", to="schengen"):
        """Somebody looked it up: this passport goes there without a visa."""
        item = {"destination": to, "passport": passport, "kind": "free", "days": 90}
        return visa_rules.save(item | {"sources": WHO})

    def days(self, user=None):
        user = user or self.robin
        rows = held_visas.days_left(user, d("2026-12-25"))
        return {row.person.name: row for row in rows}

    def mine(self):
        return self.days()[self.robin.person.name]

    def call(self, tool, /, user=None, scopes=SCOPES, **arguments):
        user = user or self.robin
        scopes = set(scopes) - (set(plug.all_scopes()) - set(plug.scopes(user)))
        params = {"name": tool, "arguments": arguments}
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
        reply = mcp.handle(message, user, scopes, "mcp:X")
        return reply["result"] if "result" in reply else reply["error"]


class RecordTests(Base):
    def test_the_valid_ones_first_then_coming_then_expired(self):
        self.visa("JP", "2025-01-01", "2025-12-31")
        self.visa("JP", "2026-01-01", "2026-11-30")
        self.visa("TH", "2027-02-01", "2027-06-30")
        self.visa("schengen", "2026-01-01", "2028-01-01")
        self.visa("IN", "2026-01-01", "2027-01-15")
        rows = held_visas.record(self.robin, d("2026-12-25"))
        self.assertEqual(
            [(v.area, v.state(d("2026-12-25"))) for v in rows],
            [
                ("IN", "ending"),
                ("schengen", "valid"),
                ("TH", "coming"),
                ("JP", "expired"),
                ("JP", "expired"),
            ],
        )
        self.assertEqual(rows[3].end, d("2026-11-30"))

    def test_what_makes_no_sense_is_refused_by_field(self):
        for wrong, field in (
            ({"area": "Atlantis"}, "area"),
            ({"area": ""}, "area"),
            ({"type": "secret"}, "type"),
            ({"entries": "lots"}, "entries"),
            ({"passport": "ZZ"}, "passport"),
            ({"start": ""}, "start"),
            ({"end": "in June"}, "end"),
            ({"end": "2026-06-01"}, "end"),
            ({"days": 0}, "days"),
            ({"note": "Visa XK1234567"}, "note"),
            ({"note": "x" * 121}, "note"),
            ({"person": self.kit.person.pk}, "person"),
        ):
            with self.subTest(wrong), self.assertRaises(held_visas.HeldVisaError) as caught:
                self.visa(**wrong)
            self.assertIn(field, caught.exception.errors)
        self.assertEqual(HeldVisa.objects.count(), 0)

    def test_nothing_readable_is_in_the_database(self):
        self.visa(note="From the embassy", person=self.ana.pk)
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM travel_heldvisa")
            stored = repr(cursor.fetchall())
        for word in ("embassy", "2027-", "tourist", "area"):
            self.assertNotIn(word, stored)
        self.assertEqual(str(HeldVisa.objects.get()), HeldVisa.objects.get().code)

    def test_it_is_in_their_download_and_goes_with_the_account_and_the_contact(self):
        self.visa()
        self.visa(person=self.ana.pk)
        self.visa(user=self.kit)
        self.assertEqual(
            {r["name"] for r in account_data.export(self.robin)["visas"]},
            {self.robin.person.name, "Ana"},
        )
        with override_settings(VISAS_ENABLED=False):
            self.assertEqual(len(account_data.export(self.robin)["visas"]), 2)
        self.ana.delete()
        self.assertEqual(len(held_visas.record(self.robin)), 1)
        self.robin.delete()
        self.assertEqual(HeldVisa.objects.count(), 1)


class DaysLeftTests(Base):
    def test_schengen_is_counted_for_a_visitor(self):
        self.passports("AU")
        self.free()
        self.stay("FR", "2026-11-01", "2026-11-30")  # 30 days
        self.stay("ES", "2027-01-10", "2027-02-18")  # 40 more
        limit = self.mine().limits[0]
        self.assertEqual((limit.basis, limit.used, limit.allowed), ("rule", 70, 90))
        # 60 days are left when it begins: the 60th is 10 March.
        self.assertEqual(limit.last, d("2027-03-10"))
        self.assertEqual((limit.spare, limit.over), (20, False))

    def test_the_last_day_by_the_rule_is_the_last_one_within_it(self):
        self.passports("AU")
        self.free()
        self.stay("FR", "2027-01-01", "2027-04-30")
        limit = self.mine().limits[0]
        self.assertEqual(limit.last, d("2027-03-31"))  # the 90th day
        self.assertTrue(limit.over)

    def test_free_movement_shows_that_it_does_not_apply_and_no_count(self):
        self.passports("AU IE")
        self.stay("FR", "2027-01-10", "2027-06-18")
        row = self.mine()
        self.assertEqual((row.limits, row.free, row.unchecked), ([], True, []))

    def test_a_day_typed_by_hand_beats_everything(self):
        self.passports("AU")
        stay = self.stay("FR", "2027-01-10", "2027-02-18")
        self.visa("schengen", "2027-01-01", "2027-01-31")
        visa.save_permit(self.robin, stay, self.robin.person, d("2027-02-20"))
        limit = self.mine().limits[0]
        self.assertEqual((limit.basis, limit.last, limit.over), ("entered", d("2027-02-20"), False))

    def test_a_visa_sets_the_day_and_can_end_mid_visit(self):
        self.passports("AU")
        self.stay("TH", "2027-01-10", "2027-03-20")
        self.assertEqual([v.country for v in self.mine().unchecked], ["TH"])
        held = self.visa(days=60)
        limit = self.mine().limits[0]
        self.assertEqual((limit.basis, limit.last, limit.used), ("visa", d("2027-03-10"), 70))
        self.assertTrue(limit.over)
        self.visa(code=held.code, days=None, end="2027-02-28")
        self.assertEqual(self.mine().limits[0].last, d("2027-02-28"))
        # One that begins after the visit does isn't for it.
        self.visa(code=held.code, start="2027-01-11")
        self.assertEqual(self.mine().limits, [])

    def test_a_short_visa_for_schengen_and_the_rule_both_hold(self):
        self.passports("AU")
        self.free()
        self.stay("FR", "2027-01-10", "2027-01-20")
        held = self.visa("schengen", "2027-01-01", "2027-12-31", days=30)
        self.assertEqual(self.mine().limits[0].last, d("2027-02-08"))
        self.visa(code=held.code, days=None)
        self.assertEqual(self.mine().limits[0].basis, "rule")

    def test_living_there_is_not_a_visitors_time(self):
        self.passports("AU")
        self.stay("FR", "2027-01-10", "2027-08-20")
        self.visa("FR", "2027-01-01", "2027-12-31", type="residence")
        limit = self.mine().limits[0]
        self.assertEqual((limit.basis, limit.last), ("visa", d("2027-12-31")))

    def test_a_contact_has_their_own_and_with_no_nationality_nothing_is_said(self):
        self.stay("FR", "2027-01-10", "2027-01-20", self.ana)
        self.assertTrue(self.days()["Ana"].no_passport)
        self.passports("AU", self.ana)
        self.assertFalse(self.days()["Ana"].limits[0].known)  # nobody looked it up
        self.free()
        self.assertEqual(self.days()["Ana"].limits[0].used, 11)
        self.assertNotIn(self.robin.person.name, self.days())

    def test_what_the_stay_page_says_has_not_changed(self):
        self.passports("AU")
        stay = self.stay("TH", "2027-01-10", "2027-03-20")
        self.visa(days=60)
        self.assertEqual(visa.for_stay(self.robin, stay)[0]["status"], "not_checked")
        props = pages.props(self.client, reverse("travel:stay_detail", args=[stay.code]))
        self.assertEqual(props["limits"]["visas"], "/visas/")


class PageTests(Base):
    def post(self, name, data, *args):
        return pages.post_page(self.client, reverse(f"travel:{name}", args=args), data)

    def test_adding_changing_and_deleting(self):
        given = {
            "person": str(self.ana.pk),
            "area": "schengen",
            "type": "tourist",
            "start": "2027-01-01",
            "end": "2027-03-31",
            "entries": "single",
            "days": "30",
        }
        self.assertEqual(self.post("visa_new", given).status_code, 302)
        held = held_visas.record(self.robin)[0]
        self.assertEqual((held.person, held.days), (self.ana, 30))
        page = pages.page(self.client, reverse("travel:visas"))
        self.assertEqual(page["props"]["visas"][0]["who"], "Ana")
        self.assertNotIn("Schengen", json.dumps(page["shared"]["messages"]))
        self.post("visa_edit", {**given, "days": "", "type": "business"}, held.code)
        held = held_visas.get(self.robin, held.code)
        self.assertEqual((held.days, held.type), (None, "business"))
        wrong = self.post("visa_edit", {**given, "end": "2026-01-01"}, held.code)
        self.assertEqual(wrong.status_code, 422)
        self.post("visa_delete", {}, held.code)
        self.assertEqual(held_visas.record(self.robin), [])

    def test_nobody_else_gets_to_it(self):
        self.passports("AU")
        stay = self.stay("TH", "2027-01-10", "2027-03-20")
        held = self.visa(note="From the embassy")
        share(self.robin, self.kit, "full")
        # The kept record of someone with an account is not theirs to see.
        self.ana.linked_user = self.kit
        self.ana.save()
        self.visa("JP", person=self.ana.pk)
        self.client.force_login(self.kit)
        self.assertEqual(pages.props(self.client, reverse("travel:visas"))["visas"], [])
        for name in ("visa_edit", "visa_delete"):
            url = reverse(f"travel:{name}", args=[held.code])
            answer = self.client.post(url) if "delete" in name else self.client.get(url)
            self.assertEqual(answer.status_code, 404)
        seen = self.client.get(reverse("travel:stay_detail", args=[stay.code])).content.decode()
        self.assertNotIn("embassy", seen)
        self.assertEqual(self.call("list_visas", user=self.kit)["structuredContent"]["visas"], [])
        self.assertTrue(self.call("remove_visa", user=self.kit, code=held.code)["isError"])
        self.client.logout()
        self.assertEqual(self.client.get(reverse("travel:visas")).status_code, 302)

    def test_off_there_is_nothing_of_it(self):
        self.visa()
        for off in ({"VISAS_ENABLED": False}, {"PRIVATE_MONEY_KEY": ""}):
            with self.subTest(off), override_settings(**off):
                self.assertEqual(self.client.get(reverse("travel:visas")).status_code, 404)
                self.assertNotIn(
                    "/visas/", [tab["url"] for tab in nav.build("todo", True, {})["tabs"]]
                )
                self.assertNotIn("visas", plug.scopes(self.robin))
                self.assertIn("Unknown tool", self.call("list_visas")["message"])
        self.assertIn("/visas/", [tab["url"] for tab in nav.build("todo", True, {})["tabs"]])

    def test_with_another_key_nothing_is_shown_or_saved(self):
        self.visa()
        with override_settings(PRIVATE_MONEY_KEY=Fernet.generate_key().decode()):
            self.assertEqual(self.client.get(reverse("travel:visas")).status_code, 503)
            self.assertTrue(self.call("list_visas")["isError"])
            with self.assertRaises(held_visas.sealing.CannotOpen):
                self.visa()
            self.assertIn("unreadable", account_data.export(self.robin)["visas"])


class ConnectorTests(Base):
    def test_add_preview_change_and_remove(self):
        given = {"area": "TH", "valid_from": "2027-01-01", "valid_until": "2027-06-30"}
        shown = self.call("save_visa", **given, dry_run=True)["structuredContent"]
        self.assertTrue(shown["dry_run"])
        self.assertEqual(held_visas.record(self.robin), [])
        code = self.call("save_visa", **given, days_per_visit=60)["structuredContent"]["visa"][
            "code"
        ]
        self.call("save_visa", code=code, days_per_visit=None, entries="single")
        held = held_visas.get(self.robin, code)
        self.assertEqual((held.days, held.entries, held.end), (None, "single", d("2027-06-30")))
        self.assertTrue(self.call("save_visa", area="TH")["isError"])
        self.call("remove_visa", code=code, dry_run=True)
        self.assertEqual(len(held_visas.record(self.robin)), 1)
        self.call("remove_visa", code=code)
        self.assertEqual(held_visas.record(self.robin), [])

    def test_only_with_its_own_permission(self):
        from travel.scopes import Scopes

        refused = self.call("list_visas", scopes={"read", "write", "budget"})
        self.assertIn("Unknown tool", refused["message"])
        self.assertNotIn("visas", Scopes().get_available_scopes())

    def test_days_left_say_what_is_not_checked(self):
        self.passports("AU")
        start = d("2026-12-25") + timedelta(20)
        self.stay("TH", str(start), str(start + timedelta(9)))
        row = self.call("list_visas")["structuredContent"]["days_left"][0]
        self.assertTrue(row["you"])
        self.assertEqual((row["limits"], len(row["not_checked"])), ([], 1))


class UnderWayTests(Base):
    """A trip that has begun, 20 to 30 Dec: the visitor's count is only theirs
    where the passport is known to go without a visa."""

    def setUp(self):
        super().setUp()
        self.passports("BR")
        self.here = self.stay("JP", "2026-12-20", "2026-12-30", visibility="friends")
        self.stay("FR", "2026-12-20", "2026-12-30", self.ana)
        self.passports("BR", self.ana)

    def rule(self, to, kind, **more):
        item = {"destination": to, "passport": "BR", "kind": kind, "sources": WHO}
        return visa_rules.save(item | more)

    def test_a_passport_not_looked_up_has_no_day_and_none_to_spare(self):
        limit = self.days()["Ana"].limits[0]
        self.assertEqual((limit.basis, limit.known, limit.over), ("not_looked_up", False, False))
        self.assertIsNone(limit.spare)
        self.assertEqual(
            str(limit.says),
            "Only if they may enter without a visa. Not checked for their passport.",
        )
        row = held_visas.days_data(self.robin, self.days()["Ana"])["limits"][0]
        self.assertEqual((row["limit_known"], row["days_to_spare"]), (False, None))
        rows = pages.props(self.client, reverse("travel:visas"))["days"]
        page = next(r for r in rows if r["name"] == "Ana")["limits"][0]
        self.assertEqual((page["known"], page["left"], page["over"]), (False, None, False))

    def test_one_that_needs_a_visa_and_has_none(self):
        self.rule("schengen", "embassy")
        limit = self.days()["Ana"].limits[0]
        self.assertEqual((limit.basis, limit.known, limit.spare), ("no_visa", False, None))
        self.assertIn("needs a visa", str(limit.says))
        # With the visa on the list it is the visa's day.
        self.visa("schengen", "2026-12-01", "2027-01-10", person=str(self.ana.pk))
        limit = self.days()["Ana"].limits[0]
        self.assertEqual((limit.basis, limit.last, limit.spare), ("visa", d("2027-01-10"), 11))

    def test_one_that_is_visa_free_is_counted(self):
        self.rule("schengen", "free", days=90)
        limit = self.days()["Ana"].limits[0]
        self.assertEqual((limit.basis, limit.known, limit.used), ("rule", True, 11))
        self.assertEqual(limit.last, d("2027-03-19"))
        self.assertEqual(limit.spare, 79)

    def test_it_is_listed_with_the_coming_ones(self):
        from travel import visa_checks

        self.stay("TH", "2027-02-01", "2027-02-10")
        self.rule("JP", "embassy")
        rows = [visa_checks.row(self.robin, t, d("2026-12-25")) for t in self.trips()]
        mine = [r for r in rows if not r["who"]]
        self.assertEqual([(r["where"], r["under_way"]) for r in mine][0][1], True)
        self.assertEqual(len(mine), 2)
        now = mine[0]
        self.assertEqual((now["status"], now["by"], now["no_date"]), ("needed", "", False))
        # Nothing to apply for before going any more.
        found, _known = visa_checks.todos(self.robin, d("2026-12-25"))
        self.assertEqual(found, [])

    def trips(self):
        from travel import visa_checks

        return visa_checks.trips(self.robin, d("2026-12-25"))

    def test_the_stay_page_has_the_visas_day_for_the_owner_only(self):
        self.visa("JP", "2026-12-01", "2027-01-10")
        url = reverse("travel:stay_detail", args=[self.here.code])
        row = pages.props(self.client, url)["limits"]["rows"][0]
        self.assertEqual(row["by_visa"]["last"], "10 Jan 2027")
        self.assertEqual((row["by_visa"]["known"], row["by_visa"]["left"]), (True, 11))
        share(self.robin, self.kit, "full")
        self.client.force_login(self.kit)
        self.assertNotIn("limits", pages.props(self.client, url))

    def test_a_new_visa_knows_whose_passport_is_whose(self):
        self.passports("BR")
        self.passports("AU", self.ana)
        bo = Person.objects.create(owner=self.robin, name="Bo")  # nationality not given
        props = pages.props(self.client, reverse("travel:visa_new"))
        mine = str(self.robin.person.pk)
        self.assertEqual(props["passports"], {mine: "BR", str(self.ana.pk): "AU", str(bo.pk): ""})
        self.assertEqual(props["form"]["fields"]["passport"]["value"], "BR")
        # One that is being changed keeps what it says.
        held = self.visa(person=str(self.ana.pk), passport="AU")
        url = reverse("travel:visa_edit", args=[held.code])
        self.assertEqual(pages.props(self.client, url)["passports"], {})

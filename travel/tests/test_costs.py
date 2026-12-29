"""Shared costs on a group trip: splits that add up, who may do what,
balances and settling, receipts, exports and the connector."""

import io
from datetime import date
from decimal import Decimal as D

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from travel import account_data, costs, group, mcp
from travel.models_costs import TripCost, TripReceipt

from .factories import make_group_trip, make_user


def picture(fmt="PNG", size=(3000, 1200)) -> SimpleUploadedFile:
    out = io.BytesIO()
    Image.new("RGB", size, "#ccddee").save(out, fmt)
    return SimpleUploadedFile(f"r.{fmt.lower()}", out.getvalue(), content_type="image/png")


class Base(TestCase):
    def setUp(self):
        self.maya, self.ines, self.tomas = make_user("maya"), make_user("ines"), make_user("tomas")
        self.vera, self.sam = make_user("vera"), make_user("sam")
        self.trip = make_group_trip(self.maya, members=[self.ines, self.tomas], viewers=[self.vera])
        self.m = {m.user.username: m for m in group.joined(self.trip)}

    def add(self, user=None, amount="90.00", mode="equal", parts=None, payer="maya", **kw):
        parts = parts if parts is not None else {"maya": None, "ines": None, "tomas": None}
        data = {
            "description": "Dinner",
            "amount": amount,
            "currency": "EUR",
            "date": date(2027, 3, 7),
            "paid_by": self.m[payer].pk,
            "split": mode,
            "parts": {self.m[k].pk: v for k, v in parts.items()},
            **kw,
        }
        return costs.save_cost(user or self.maya, self.trip, data)

    def owed(self, cost) -> dict:
        names = {m.pk: name for name, m in self.m.items()}
        return {names[s.member_id]: s.amount for s in cost.shares.all()}

    def net(self, currency="EUR") -> dict:
        names = {m.pk: name for name, m in self.m.items()}
        return {names[k]: v for k, v in costs.balances(self.trip).get(currency, {}).items()}


class SplitTests(Base):
    def test_equal_split_adds_up_to_the_cent(self):
        cost = self.add(amount="100.00")
        self.assertEqual(sorted(self.owed(cost).values()), [D("33.33"), D("33.33"), D("33.34")])
        self.assertEqual(sum(self.owed(cost).values()), D("100.00"))

    def test_shares_percent_and_amount(self):
        shares = self.add(amount="90", mode="shares", parts={"maya": "2", "ines": "1"})
        self.assertEqual(self.owed(shares), {"maya": D("60.00"), "ines": D("30.00")})
        percent = self.add(
            amount="210", mode="percent", parts={"maya": "40", "ines": "40", "tomas": "20"}
        )
        self.assertEqual(
            self.owed(percent), {"maya": D("84.00"), "ines": D("84.00"), "tomas": D("42.00")}
        )
        amount = self.add(amount="150", mode="amount", parts={"maya": "50", "ines": "100"})
        self.assertEqual(self.owed(amount), {"maya": D("50.00"), "ines": D("100.00")})

    def test_awkward_percentages_still_add_up(self):
        cost = self.add(
            amount="0.05",
            mode="percent",
            parts={"maya": "33.33", "ines": "33.33", "tomas": "33.34"},
        )
        self.assertEqual(sum(self.owed(cost).values()), D("0.05"))

    def test_what_does_not_add_up_is_refused(self):
        bad = [
            dict(mode="percent", parts={"maya": "50", "ines": "40"}),
            dict(mode="amount", parts={"maya": "50", "ines": "30"}),
            dict(mode="shares", parts={"maya": "0", "ines": "0"}),
            dict(mode="amount", parts={"maya": "-10", "ines": "100"}),
            dict(parts={}),
            dict(amount="0"),
            dict(amount="12.3456"),  # "12.345" reads as twelve thousand, as on the expense form
            dict(amount="lots"),
            dict(currency="EURO"),
            dict(description="  "),
            dict(mode="thirds"),
        ]
        for case in bad:
            with self.subTest(case=case), self.assertRaises(costs.CostError):
                self.add(**case)
        self.assertEqual(TripCost.objects.count(), 0)

    def test_only_travellers_of_this_trip_take_part(self):
        other = make_group_trip(self.sam, title="Elsewhere")
        stranger = group.joined(other).get()
        for parts, payer in [({stranger.pk: None}, self.m["maya"].pk), (None, stranger.pk)]:
            data = {
                "description": "x",
                "amount": "10",
                "currency": "EUR",
                "paid_by": payer,
                "split": "equal",
                "parts": parts or {self.m["maya"].pk: None},
            }
            with self.assertRaises(costs.CostError):
                costs.save_cost(self.maya, self.trip, data)
        with self.assertRaises(costs.CostError):  # a view-only member doesn't travel
            self.add(parts={"vera": None})


class BalanceTests(Base):
    def test_balances_and_settling(self):
        self.add(amount="90")  # Maya paid, 30 each
        self.add(amount="60", payer="ines", parts={"ines": None, "tomas": None})
        net = self.net()
        self.assertEqual(net["maya"], D("60.00"))
        self.assertEqual(net["tomas"], D("-60.00"))
        self.assertNotIn("ines", net)  # square: paid 60, owes 30 + 30
        pay = costs.settle(costs.balances(self.trip)["EUR"])
        self.assertEqual(pay, [(self.m["tomas"].pk, self.m["maya"].pk, D("60.00"))])

    def test_currencies_are_kept_apart(self):
        self.add(amount="90")
        self.add(amount="300", currency="MAD", payer="tomas")
        self.assertEqual(set(costs.balances(self.trip)), {"EUR", "MAD"})
        self.assertEqual(costs.totals(self.trip), {"EUR": D("90.00"), "MAD": D("300.00")})

    def test_a_payment_squares_it(self):
        self.add(amount="90")
        costs.record_payment(
            self.ines, self.trip, self.m["ines"].pk, self.m["maya"].pk, "30", "EUR"
        )
        self.assertEqual(self.net(), {"maya": D("30.00"), "tomas": D("-30.00")})
        self.assertEqual(costs.totals(self.trip), {"EUR": D("90.00")})  # a payment isn't spending
        costs.record_payment(
            self.maya, self.trip, self.m["tomas"].pk, self.m["maya"].pk, "30", "EUR"
        )
        self.assertEqual(costs.balances(self.trip), {})

    def test_settling_uses_few_payments(self):
        net = {1: D("-50"), 2: D("-30"), 3: D("80")}
        self.assertEqual(costs.settle(net), [(1, 3, D("50")), (2, 3, D("30"))])
        net = {1: D("-10"), 2: D("40"), 3: D("-30"), 4: D("0")}
        paid = costs.settle(net)
        self.assertEqual(sum(v for _, _, v in paid), D("40"))
        self.assertLessEqual(len(paid), 2)


class AccessTests(Base):
    def test_who_may_add_change_and_delete(self):
        cost = self.add(user=self.ines)
        with self.assertRaises(group.Denied):
            self.add(user=self.vera)  # view only
        with self.assertRaises(group.Denied):
            self.add(user=self.sam)  # not on the trip
        data = {
            "description": "Lunch",
            "amount": "30",
            "currency": "EUR",
            "paid_by": self.m["ines"].pk,
            "split": "equal",
            "parts": {self.m["ines"].pk: None},
        }
        with self.assertRaises(group.Denied):
            costs.save_cost(self.tomas, self.trip, data, cost)  # someone else's
        costs.save_cost(self.maya, self.trip, data, cost)  # the organiser may
        cost.refresh_from_db()
        self.assertEqual((cost.description, cost.amount), ("Lunch", D("30.00")))
        with self.assertRaises(group.Denied):
            costs.delete_cost(self.tomas, cost)
        costs.delete_cost(self.ines, cost)
        self.assertEqual(TripCost.objects.count(), 0)

    def test_payments_are_recorded_by_those_involved(self):
        self.add()
        with self.assertRaises(group.Denied):
            costs.record_payment(
                self.tomas, self.trip, self.m["ines"].pk, self.m["maya"].pk, "30", "EUR"
            )
        with self.assertRaises(costs.CostError):
            costs.record_payment(
                self.ines, self.trip, self.m["ines"].pk, self.m["ines"].pk, "30", "EUR"
            )

    @override_settings(BILLING_ENABLED=True)
    def test_needs_the_organisers_plan(self):
        self.assertFalse(costs.enabled(self.trip))
        with self.assertRaises(group.Denied):
            self.add()
        self.client.force_login(self.maya)
        page = self.client.get(
            reverse("travel:group_costs", args=[self.trip.code]), HTTP_X_PAGE="1"
        )
        self.assertTrue(page.json()["props"]["locked"])
        self.assertIsNone(page.json()["props"]["form"])

    def test_changes_are_noted_in_the_feed(self):
        self.add()
        top, _ = group.feed(self.ines, self.trip)
        self.assertIn("added a cost: Dinner, 90.00 EUR", [m.body for m in top])


class PageTests(Base):
    def url(self, name="group_costs", *more):
        return reverse(f"travel:{name}", args=[self.trip.code, *more])

    def post(self, user, **data):
        self.client.force_login(user)
        return self.client.post(self.url(), data, HTTP_X_PAGE="1")

    def form(self, **more):
        m = self.m
        return {
            "do": "add",
            "description": "Taxi",
            "amount": "40",
            "currency": "eur",
            "date": "2027-03-08",
            "category": "transport",
            "paid_by": m["ines"].pk,
            "split": "percent",
            f"in_{m['ines'].pk}": "on",
            f"part_{m['ines'].pk}": "25",
            f"in_{m['tomas'].pk}": "on",
            f"part_{m['tomas'].pk}": "75",
            f"part_{m['maya'].pk}": "50",  # not ticked: ignored
            **more,
        }

    def test_add_from_the_page(self):
        self.assertEqual(self.post(self.ines, **self.form()).status_code, 302)
        cost = TripCost.objects.get()
        self.assertEqual(
            (cost.currency, cost.split, cost.created_by), ("EUR", "percent", self.ines)
        )
        self.assertEqual(self.owed(cost), {"ines": D("10.00"), "tomas": D("30.00")})

    def test_a_form_that_does_not_add_up_comes_back(self):
        reply = self.post(self.ines, **self.form(**{f"part_{self.m['tomas'].pk}": "50"}))
        self.assertEqual(reply.status_code, 422)
        props = reply.json()["props"]
        self.assertIn("75", props["errors"][0])
        self.assertEqual(props["form"]["values"]["description"], "Taxi")
        self.assertFalse(TripCost.objects.exists())

    def test_everyone_on_the_trip_reads_and_nobody_else(self):
        self.add()
        for user, status in [(self.vera, 200), (self.tomas, 200), (self.sam, 404)]:
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url()).status_code, status, user)
            self.assertEqual(
                self.client.get(self.url("group_costs_export", "csv")).status_code, status
            )
        self.client.force_login(self.vera)
        props = self.client.get(self.url(), HTTP_X_PAGE="1").json()["props"]
        self.assertIsNone(props["form"])
        self.assertFalse(props["costs"][0]["can_change"])
        self.assertEqual(self.post(self.vera, **self.form()).status_code, 403)

    def test_edit_page(self):
        cost = self.add(user=self.ines)
        self.client.force_login(self.tomas)
        # Sent to the cost itself, which says who can change it.
        got = self.client.get(self.url("group_cost_edit", cost.pk))
        self.assertRedirects(got, self.url("group_cost", cost.pk))
        self.client.force_login(self.ines)
        form = self.form()
        form.pop("do")
        self.assertEqual(
            self.client.post(self.url("group_cost_edit", cost.pk), form).status_code, 302
        )
        cost.refresh_from_db()
        self.assertEqual(cost.description, "Taxi")

    def test_exports(self):
        self.add(description="=HYPERLINK(1)", notes="-2+3")
        self.add(amount="300", currency="MAD", payer="tomas")
        self.client.force_login(self.maya)
        text = self.client.get(self.url("group_costs_export", "csv")).content.decode("utf-8-sig")
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith("Date,Description,Type,Category,Amount,Currency"))
        self.assertIn("'=HYPERLINK(1)", text)  # never a formula
        self.assertIn("'-2+3", text)
        self.assertEqual(len(lines), 3)
        from openpyxl import load_workbook

        reply = self.client.get(self.url("group_costs_export", "xlsx"))
        book = load_workbook(io.BytesIO(reply.content))
        self.assertEqual(book.sheetnames, ["Costs", "Balances"])
        rows = list(book["Costs"].values)
        self.assertEqual(rows[1][4:6], (90, "EUR"))
        self.assertEqual(self.client.get(self.url("group_costs_export", "pdf")).status_code, 404)


class ReceiptTests(Base):
    def test_receipts_are_reencoded_and_limited(self):
        cost = self.add()
        receipt = costs.add_receipt(self.maya, cost, picture())
        self.assertTrue(receipt.image.name.endswith(".jpg"))
        self.assertEqual(max(receipt.width, receipt.height), 2000)
        with receipt.image.open("rb") as stored:
            self.assertEqual(Image.open(stored).format, "JPEG")
        costs.add_receipt(self.maya, cost, picture("JPEG"))
        costs.add_receipt(self.maya, cost, picture("WEBP"))
        with self.assertRaises(costs.CostError):
            costs.add_receipt(self.maya, cost, picture())  # a fourth

    def test_what_is_not_a_picture_is_refused(self):
        cost = self.add()
        for upload in [
            SimpleUploadedFile("r.png", b"<svg onload=alert(1)>", content_type="image/png"),
            SimpleUploadedFile("r.jpg", b"%PDF-1.4 not a picture", content_type="image/jpeg"),
            picture("GIF"),
        ]:
            with self.assertRaises(costs.CostError):
                costs.add_receipt(self.maya, cost, upload)
        with self.assertRaises(group.Denied):
            costs.add_receipt(self.tomas, cost, picture())  # not theirs
        self.assertFalse(TripReceipt.objects.exists())

    def test_only_members_can_open_a_receipt_and_files_go_with_the_cost(self):
        cost = self.add()
        self.client.force_login(self.maya)
        m = self.m
        reply = self.client.post(
            reverse("travel:group_cost_edit", args=[self.trip.code, cost.pk]),
            {
                "description": "Dinner",
                "amount": "90",
                "currency": "EUR",
                "date": "2027-03-07",
                "category": "food",
                "paid_by": m["maya"].pk,
                "split": "equal",
                f"in_{m['maya'].pk}": "on",
                "receipts": [picture(), picture("JPEG")],
            },
        )
        self.assertEqual(reply.status_code, 302)
        receipt = TripReceipt.objects.filter(cost=cost).first()
        self.assertEqual(TripReceipt.objects.count(), 2)
        link = reverse("travel:group_receipt", args=[self.trip.code, receipt.pk])
        for user, status in [(self.vera, 200), (self.sam, 404)]:
            self.client.force_login(user)
            reply = self.client.get(link)
            self.assertEqual(reply.status_code, status)
        self.client.logout()
        self.assertEqual(self.client.get(link).status_code, 302)  # to sign in
        other = make_group_trip(self.sam, title="Elsewhere")
        self.client.force_login(self.sam)  # another trip's address doesn't reach it
        wrong = reverse("travel:group_receipt", args=[other.code, receipt.pk])
        self.assertEqual(self.client.get(wrong).status_code, 404)
        storage, name = receipt.image.storage, receipt.image.name
        self.assertTrue(storage.exists(name))
        costs.delete_cost(self.maya, cost)
        self.assertFalse(storage.exists(name))

    def test_files_go_when_the_trip_goes(self):
        receipt = costs.add_receipt(self.maya, self.add(), picture())
        storage, name = receipt.image.storage, receipt.image.name
        self.trip.delete()
        self.assertFalse(storage.exists(name))


class ConnectorTests(Base):
    def call(self, user, name, scopes=("read", "write", "budget"), **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            user,
            set(scopes),
        )
        if "error" in reply:
            return reply["error"]
        result = reply["result"]
        return {"error": result} if result.get("isError") else result["structuredContent"]

    def failed(self, reply) -> bool:
        return bool(reply.get("code") or reply.get("error"))

    def test_add_read_settle_and_delete(self):
        code = self.trip.code
        dry = self.call(
            self.maya,
            "save_group_cost",
            code=code,
            description="Riad",
            amount=300,
            currency="EUR",
            split="shares",
            parts=[{"who": "maya", "value": 2}, {"who": "ines", "value": 1}],
            dry_run=True,
        )
        self.assertEqual([p["amount"] for p in dry["parts"]], ["200.00", "100.00"])
        self.assertFalse(TripCost.objects.exists())
        saved = self.call(
            self.maya, "save_group_cost", code=code, description="Riad", amount=300, currency="EUR"
        )["saved"]
        self.assertEqual(
            (saved["paid_by"], saved["split"], len(saved["parts"])), ("maya", "equal", 3)
        )
        changed = self.call(
            self.maya, "save_group_cost", code=code, cost_id=saved["id"], amount=330
        )
        self.assertEqual([p["amount"] for p in changed["saved"]["parts"]], ["110.00"] * 3)
        got = self.call(self.ines, "get_group_costs", code=code)
        self.assertEqual(got["spent"], {"EUR": "330.00"})
        self.assertEqual(len(got["to_settle"]), 2)
        paid = self.call(
            self.ines,
            "record_group_payment",
            code=code,
            to="maya",
            amount=110,
            currency="EUR",
            **{"from": "ines"},
        )
        self.assertEqual(len(paid["to_settle"]), 1)
        self.assertTrue(
            self.failed(self.call(self.tomas, "delete_group_cost", code=code, cost_id=saved["id"]))
        )
        self.assertIn(
            "deleted", self.call(self.maya, "delete_group_cost", code=code, cost_id=saved["id"])
        )

    def test_rules_hold_through_the_connector(self):
        code = self.trip.code
        new = dict(code=code, description="Riad", amount=300, currency="EUR")
        self.assertTrue(self.failed(self.call(self.vera, "save_group_cost", **new)))
        self.assertTrue(self.failed(self.call(self.sam, "get_group_costs", code=code)))
        self.assertTrue(
            self.failed(
                self.call(self.maya, "get_group_costs", scopes=("read", "write"), code=code)
            )
        )
        self.assertTrue(
            self.failed(
                self.call(
                    self.maya,
                    "save_group_cost",
                    split="percent",
                    parts=[{"who": "maya", "value": 50}, {"who": "sam", "value": 50}],
                    **new,
                )
            )
        )
        self.assertFalse(TripCost.objects.exists())


class AccountDataTests(Base):
    def test_costs_are_in_the_export(self):
        self.add()
        self.add(payer="ines", parts={"ines": None, "tomas": None}, user=self.ines)
        mine = account_data.export(self.maya)["group_costs"]
        self.assertEqual(len(mine), 1)  # not the one Maya has no part in
        self.assertEqual(mine[0]["description"], "Dinner")


class TypedPartsTests(Base):
    def test_an_amount_per_person_is_read_as_amounts_are_typed(self):
        cost = self.add(
            amount="1,500", mode="amount", parts={"maya": "1,000", "ines": "250", "tomas": "250,00"}
        )
        self.assertEqual(cost.amount, D(1500))
        shares = {s.member_id: s.amount for s in cost.shares.all()}
        self.assertEqual(shares[self.m["maya"].pk], D(1000))
        # Shares stay plain numbers: 1.5 is one and a half.
        cost = self.add(amount="90", mode="shares", parts={"maya": "1,5", "ines": "1.5"})
        self.assertEqual({s.amount for s in cost.shares.all()}, {D(45)})

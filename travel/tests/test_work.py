"""Work expenses: the three kinds told apart, money that comes back kept out
of spending, receipts on your own expenses, what a claim asks for, and
marking several at once. Every name, place and amount here is made up."""

import base64
import io
import shutil
import tempfile
from datetime import UTC, date, datetime
from decimal import Decimal as D
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from travel import costs, group, money, pots, views_costs
from travel.models import Change, Expense, ExpenseReceipt, Follow, Person
from travel.models_costs import TripCost

from . import pages
from .factories import make_booking, make_place, make_stay
from .test_pots import Base

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def picture() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(out, "PNG")
    return out.getvalue()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class WorkBase(Base):
    @classmethod
    def setUpClass(cls):
        # One folder a class: test classes run side by side, and each clears its own.
        media = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, media, ignore_errors=True)
        cls.enterClassContext(override_settings(MEDIA_ROOT=media))
        super().setUpClass()

    def setUp(self):
        super().setUp()
        rates = patch.object(money, "_fetch", return_value={"USD": D("1.10"), "GEL": D("3.00")})
        rates.start()
        self.addCleanup(rates.stop)

    def expense(self, user, **arguments):
        arguments.setdefault("currency", "EUR")
        arguments.setdefault("date", "2026-03-07")
        reply = self.call(user, "add_expense", **arguments)
        self.assertFalse(self.failed(reply), reply)
        return reply["item"]

    def budget(self, user, **arguments):
        return self.call(user, "get_budget", year=2026, **arguments)

    def pot_state(self, user):
        seen = self.call(user, "get_pot", code=self.pot.code)
        return seen["spent"], seen["balances"], [c["description"] for c in seen["costs"]]


class TheCheckFromTheRequest(WorkBase):
    def test_a_work_dinner_beside_a_shared_pot(self):
        self.cost(self.robin, description="Groceries", amount=60, date="2026-03-06")
        pot_before = self.pot_state(self.robin)
        spent_before = self.budget(self.alex)["totals"]["spent"]
        self.assertEqual(spent_before, "30.00")  # Alex's half of the groceries

        dinner = self.expense(
            self.alex, description="Team dinner", actual=40, expense_kind="work", category="food"
        )
        self.assertEqual((dinner["expense_kind"], dinner["claim"]), ("work", "reimbursable"))
        self.assertEqual(dinner["receipt"], "none attached")
        attached = self.call(
            self.alex,
            "add_expense_receipt",
            expense_id=dinner["id"],
            filename="dinner.pdf",
            content_base64=b64(PDF),
        )
        self.assertFalse(self.failed(attached), attached)

        # Robin can't see it, and the pot's list, total and balance haven't moved.
        self.assertEqual(self.pot_state(self.robin), pot_before)
        self.assertEqual(self.budget(self.robin)["totals"]["owed_back"], "0.00")
        self.assertNotIn("Team dinner", str(self.budget(self.robin)))
        self.assertEqual(self.call(self.robin, "list_work_expenses")["count"], 0)
        for other in (self.robin, self.sam):
            self.assertTrue(
                self.failed(
                    self.call(other, "get_expense_receipt", receipt_id=attached["attached"]["id"])
                )
            )
            self.client.force_login(other)
            link = reverse("travel:expense_receipt", args=[attached["attached"]["id"]])
            self.assertEqual(self.client.get(link).status_code, 404)

        # Alex's normal spending doesn't rise: it is 40.00 EUR owed back.
        totals = self.budget(self.alex)["totals"]
        self.assertEqual((totals["spent"], totals["owed_back"]), (spent_before, "40.00"))
        self.assertEqual(
            (totals["shared"], totals["personal"], totals["work"]), ("30.00",) + ("0.00",) * 2
        )
        self.assertNotIn("food", totals["by_category"])
        unclaimed = self.call(self.alex, "list_work_expenses")
        self.assertEqual((unclaimed["count"], unclaimed["owed_back"]), (1, "40.00"))
        self.assertEqual(unclaimed["without_receipt"], [])
        self.assertEqual(unclaimed["expenses"][0]["receipts"][0]["name"], "dinner.pdf")

        # Claimed: out of the unclaimed list, still owed back.
        marked = self.call(
            self.alex, "mark_work_expenses", expense_ids=[dinner["id"]], status="claimed"
        )
        self.assertEqual(marked["changed"], [dinner["id"]])
        self.assertEqual(self.call(self.alex, "list_work_expenses")["count"], 0)
        self.assertEqual(self.call(self.alex, "list_work_expenses", status="owed")["count"], 1)
        self.assertEqual(self.budget(self.alex)["totals"]["owed_back"], "40.00")

        # Reimbursed: no longer owed, and still not spending.
        self.call(self.alex, "mark_work_expenses", expense_ids=[dinner["id"]], status="reimbursed")
        totals = self.budget(self.alex)["totals"]
        self.assertEqual(
            (totals["spent"], totals["owed_back"], totals["paid_back"]),
            (spent_before, "0.00", "40.00"),
        )
        self.assertEqual(self.call(self.alex, "list_work_expenses", status="owed")["count"], 0)
        self.assertEqual(self.pot_state(self.robin), pot_before)


class KindTests(WorkBase):
    def test_a_filter_and_a_total_for_each_kind(self):
        self.cost(self.alex, description="Groceries", amount=60, date="2026-03-06")
        self.expense(self.alex, description="Haircut", actual=25)
        self.expense(self.alex, description="Taxi", actual=18, expense_kind="work")
        # Work that isn't paid back is the user's own spending, under work.
        self.expense(self.alex, description="Notebook", actual=7, expense_kind="work", claim="")
        totals = self.budget(self.alex)["totals"]
        self.assertEqual(
            [totals[k] for k in ("personal", "shared", "work", "spent", "owed_back")],
            ["25.00", "30.00", "7.00", "62.00", "18.00"],
        )
        for kind, names in (
            ("personal", ["Haircut"]),
            ("shared", ["Groceries"]),
            ("work", ["Notebook", "Taxi"]),
        ):
            out = self.budget(self.alex, kind=kind)
            self.assertEqual(sorted(i["description"] for i in out["items"]), names)
            self.assertEqual({i["expense_kind"] for i in out["items"]}, {kind})
        self.assertTrue(self.failed(self.budget(self.alex, kind="other")))

    def test_changing_kind_is_one_step_each_way(self):
        taxi = self.expense(self.alex, description="Taxi", actual=18)
        self.assertEqual(self.budget(self.alex)["totals"]["spent"], "18.00")
        # Personal to work: owed back, out of spending.
        preview = self.call(
            self.alex, "set_expense_kind", expense_id=taxi["id"], kind="work", dry_run=True
        )
        self.assertTrue(preview["dry_run"])
        self.assertFalse(Expense.objects.get(pk=taxi["id"]).is_work)
        out = self.call(self.alex, "set_expense_kind", expense_id=taxi["id"], kind="work")
        self.assertEqual(out["expense"]["claim"], "reimbursable")
        totals = self.budget(self.alex)["totals"]
        self.assertEqual((totals["spent"], totals["owed_back"]), ("0.00", "18.00"))
        # Work to personal: the claim goes with it.
        out = self.call(self.alex, "set_expense_kind", expense_id=taxi["id"], kind="personal")
        self.assertEqual((out["expense"]["is_work"], out["expense"]["claim"]), (False, ""))
        # Personal to shared: a pot cost, split equally, and no longer a private expense.
        out = self.call(
            self.alex, "set_expense_kind", expense_id=taxi["id"], kind="shared", code=self.pot.code
        )
        self.assertFalse(self.failed(out), out)
        self.assertFalse(Expense.objects.filter(pk=taxi["id"]).exists())
        self.assertEqual(self.pot_state(self.robin)[2], ["Taxi"])
        self.assertEqual(self.net(), {"alex": D("9.00"), "robin": D("-9.00")})
        # Shared to work: only whoever paid, and then the pot forgets it.
        cost_id = out["cost"]["id"]
        refused = self.call(
            self.robin, "set_expense_kind", code=self.pot.code, cost_id=cost_id, kind="work"
        )
        self.assertTrue(self.failed(refused))
        dry = self.call(
            self.robin,
            "set_expense_kind",
            code=self.pot.code,
            cost_id=cost_id,
            kind="work",
            dry_run=True,
        )
        self.assertTrue(self.failed(dry))  # the same checks as the real call
        out = self.call(
            self.alex, "set_expense_kind", code=self.pot.code, cost_id=cost_id, kind="work"
        )
        self.assertEqual(
            (out["expense"]["expense_kind"], out["expense"]["claim"]), ("work", "reimbursable")
        )
        self.assertEqual(self.pot_state(self.robin), ("0.00", [], []))
        self.assertEqual(self.net(), {})
        totals = self.budget(self.alex)["totals"]
        self.assertEqual((totals["spent"], totals["owed_back"]), ("0.00", "18.00"))

    def test_a_stranger_cannot_change_or_share_someone_elses(self):
        taxi = self.expense(self.alex, description="Taxi", actual=18)
        for kind, extra in (("work", {}), ("shared", {"code": self.pot.code})):
            out = self.call(
                self.robin, "set_expense_kind", expense_id=taxi["id"], kind=kind, **extra
            )
            self.assertTrue(self.failed(out))
        self.assertTrue(
            self.failed(
                self.call(
                    self.robin, "mark_work_expenses", expense_ids=[taxi["id"]], status="claimed"
                )
            )
        )
        self.assertEqual(Expense.objects.get(pk=taxi["id"]).claim, "")


class ReceiptTests(WorkBase):
    def test_a_photo_and_a_pdf_go_on_and_come_back(self):
        lunch = self.expense(self.alex, description="Lunch", actual=12)  # not a work one
        self.assertNotIn("receipt", lunch)
        pdf = self.call(
            self.alex,
            "add_expense_receipt",
            expense_id=lunch["id"],
            filename="lunch",
            content_base64=b64(PDF),
        )
        photo = self.call(
            self.alex,
            "add_expense_receipt",
            expense_id=lunch["id"],
            filename="till.png",
            content_base64=b64(picture()),
        )
        self.assertEqual(
            (pdf["attached"]["name"], photo["attached"]["name"]), ("lunch.pdf", "till.jpg")
        )
        back = self.call(self.alex, "get_expense_receipt", receipt_id=pdf["attached"]["id"])
        self.assertEqual(base64.b64decode(back["content_base64"]), PDF)
        self.assertEqual(back["media_type"], "application/pdf")
        back = self.call(self.alex, "get_expense_receipt", receipt_id=photo["attached"]["id"])
        self.assertEqual(back["media_type"], "image/jpeg")
        self.assertEqual(base64.b64decode(back["content_base64"])[:3], b"\xff\xd8\xff")
        item = self.call(self.alex, "get_item", kind="expense", id=lunch["id"])
        self.assertEqual(len(item.get("receipts", item.get("item", {}).get("receipts", []))), 2)
        # The website hands a PDF over as a download, never shows it in the page.
        self.client.force_login(self.alex)
        got = self.client.get(reverse("travel:expense_receipt", args=[pdf["attached"]["id"]]))
        self.assertEqual(got.status_code, 200)
        self.assertIn("attachment", got["Content-Disposition"])
        self.assertEqual(got["X-Content-Type-Options"], "nosniff")
        # Removing one deletes its file.
        name = ExpenseReceipt.objects.get(pk=pdf["attached"]["id"]).file.name
        out = self.call(self.alex, "remove_expense_receipt", receipt_id=pdf["attached"]["id"])
        self.assertEqual(out["removed"], "lunch.pdf")
        from django.core.files.storage import default_storage

        self.assertFalse(default_storage.exists(name))

    def test_what_is_refused_and_that_a_dry_run_checks_the_same(self):
        lunch = self.expense(self.alex, description="Lunch", actual=12)
        for dry in (False, True):
            for content in (b64(b"MZ not a receipt"), "not base64!", b64(b"")):
                out = self.call(
                    self.alex,
                    "add_expense_receipt",
                    expense_id=lunch["id"],
                    content_base64=content,
                    dry_run=dry,
                )
                self.assertTrue(self.failed(out), (dry, content))
        ok = self.call(
            self.alex,
            "add_expense_receipt",
            expense_id=lunch["id"],
            content_base64=b64(PDF),
            dry_run=True,
        )
        self.assertTrue(ok["dry_run"])
        self.assertEqual(ExpenseReceipt.objects.count(), 0)
        # Not on someone else's expense.
        out = self.call(
            self.robin, "add_expense_receipt", expense_id=lunch["id"], content_base64=b64(PDF)
        )
        self.assertTrue(self.failed(out))
        # No more than six.
        for _ in range(6):
            self.call(
                self.alex, "add_expense_receipt", expense_id=lunch["id"], content_base64=b64(PDF)
            )
        out = self.call(
            self.alex, "add_expense_receipt", expense_id=lunch["id"], content_base64=b64(PDF)
        )
        self.assertTrue(self.failed(out))
        self.assertEqual(ExpenseReceipt.objects.count(), 6)

    def test_on_the_website(self):
        lunch = Expense.objects.get(
            pk=self.expense(self.alex, description="Lunch", actual=12, expense_kind="work")["id"]
        )
        self.client.force_login(self.alex)
        edit = reverse("travel:expense_edit", args=[lunch.code])
        props = pages.props(self.client, edit)
        self.assertEqual((props["receipts"]["list"], props["receipts"]["is_work"]), ([], True))
        upload = reverse("travel:expense_receipts", args=[lunch.code])
        self.client.post(
            upload,
            {
                "receipts": [
                    SimpleUploadedFile("a.pdf", PDF),
                    SimpleUploadedFile("b.png", picture()),
                ]
            },
        )
        listed = pages.props(self.client, edit)["receipts"]["list"]
        self.assertEqual([r["name"] for r in listed], ["a.pdf", "b.jpg"])
        # The picture's size keeps its room; a PDF is only a file to download.
        self.assertEqual([r["pdf"] for r in listed], [True, False])
        self.assertEqual((listed[1]["width"], listed[1]["height"]), (40, 30))
        read = pages.props(self.client, reverse("travel:expense_detail", args=[lunch.code]))
        [shown] = [f["value"] for f in read["facts"] if f["kind"] == "receipts"]
        self.assertEqual([r["url"] for r in shown], [r["url"] for r in listed])
        # A file that is gone doesn't break the page.
        gone = lunch.receipts.last()
        gone.file.storage.delete(gone.file.name)
        listed = pages.props(self.client, edit)["receipts"]["list"]
        self.assertEqual((listed[1]["width"], listed[1]["height"]), (0, 0))
        self.client.post(upload, {"remove": listed[0]["id"]})
        self.assertEqual(lunch.receipts.count(), 1)
        # Someone else can neither attach nor remove.
        self.client.force_login(self.robin)
        self.assertEqual(self.client.post(upload, {"remove": listed[1]["id"]}).status_code, 404)
        self.assertEqual(lunch.receipts.count(), 1)

    def test_an_expense_with_receipts_is_not_moved_into_a_pot(self):
        lunch = self.expense(self.alex, description="Lunch", actual=12)
        self.call(self.alex, "add_expense_receipt", expense_id=lunch["id"], content_base64=b64(PDF))
        out = self.call(
            self.alex, "set_expense_kind", expense_id=lunch["id"], kind="shared", code=self.pot.code
        )
        self.assertTrue(self.failed(out))
        self.assertTrue(Expense.objects.filter(pk=lunch["id"]).exists())
        self.assertEqual(self.pot_state(self.robin)[2], [])


class ClaimDetailTests(WorkBase):
    def test_details_are_optional_kept_and_listed(self):
        bare = self.expense(self.alex, description="Tram", actual=3, expense_kind="work")
        self.assertNotIn("purpose", bare)
        full = self.expense(
            self.alex,
            description="Client dinner",
            actual=120,
            currency="GEL",
            expense_kind="work",
            purpose="Planning the spring workshop",
            work_event="Spring workshop",
            attendees="Alex, Robin, Sam",
            charged_amount=44.1,
            charged_currency="usd",
            rate="0.3675",
            date="2026-03-09",
        )
        self.assertEqual(
            [full[k] for k in ("purpose", "work_event", "attendees", "charged", "rate")],
            [
                "Planning the spring workshop",
                "Spring workshop",
                "Alex, Robin, Sam",
                "44.10 USD",
                "0.3675",
            ],
        )
        listed = self.call(self.alex, "list_work_expenses", work_event="spring workshop")
        self.assertEqual([e["description"] for e in listed["expenses"]], ["Client dinner"])
        # What the card was charged is what counts: 44.10 USD at 1.10, not 120 GEL at 3.00.
        self.assertEqual(listed["owed_back"], "40.09")
        both = self.call(self.alex, "list_work_expenses", start="2026-03-01", end="2026-03-08")
        self.assertEqual([e["description"] for e in both["expenses"]], ["Tram"])
        self.assertEqual(
            self.call(self.alex, "list_work_expenses")["without_receipt"], [bare["id"], full["id"]]
        )
        # A charged amount with no currency is in the home currency.
        home = self.expense(
            self.alex, description="Coffee", actual=9, currency="GEL", charged_amount=3
        )
        self.assertEqual(home["charged"], "3.00 EUR")
        bad = self.call(
            self.alex,
            "add_expense",
            description="x",
            actual=1,
            charged_amount=1,
            charged_currency="EURO",
        )
        self.assertTrue(self.failed(bad))

    def test_a_charged_currency_without_its_amount_is_asked_about(self):
        self.client.force_login(self.alex)
        new = reverse("travel:expense_create")
        sent = {
            "description": "Client dinner",
            "actual": "120",
            "currency": "GEL",
            "date": "2026-03-09",
            "category": "food",
            "is_work": "on",
            "claim": "reimbursable",
            "charged_currency": "USD",
        }
        form = pages.post_page(self.client, new, sent).json()["props"]["form"]
        self.assertFalse(Expense.objects.filter(description="Client dinner").exists())
        self.assertEqual(
            form["fields"]["charged"]["errors"],
            ["Say how much the card was charged, or take the currency off."],
        )
        self.assertEqual(form["fields"]["charged_currency"]["value"], "USD")
        self.assertEqual(form["fields"]["description"]["value"], "Client dinner")
        # An amount that can't be read has its own message, and only that.
        odd = pages.post_page(self.client, new, {**sent, "charged": "plenty"})
        errors = odd.json()["props"]["form"]["fields"]["charged"]["errors"]
        self.assertEqual(len(errors), 1)
        self.assertNotIn("Say how much", errors[0])
        # With its amount it saves; taking that amount off takes the currency too.
        self.client.post(new, {**sent, "charged": "44.10"})
        e = Expense.objects.get(description="Client dinner")
        self.assertEqual((e.charged, e.charged_currency), (D("44.10"), "USD"))
        self.client.post(reverse("travel:expense_edit", args=[e.code]), {**sent, "charged": ""})
        e.refresh_from_db()
        self.assertEqual((e.charged, e.charged_currency), (None, ""))
        # Through the connector it is said too, not dropped.
        reply = self.call(
            self.alex, "add_expense", description="x", actual=1, charged_currency="USD"
        )
        self.assertTrue(self.failed(reply))

    def test_marking_several_at_once_is_logged_and_checked(self):
        ids = [
            self.expense(
                self.alex,
                description=name,
                actual=10,
                expense_kind="work",
                confirm_duplicate=True,  # three of the same amount on one day, and meant
            )["id"]
            for name in ("Train", "Hotel", "Taxi")
        ]
        own = self.expense(self.alex, description="Haircut", actual=25)["id"]
        mixed = self.call(
            self.alex, "mark_work_expenses", expense_ids=[*ids, own], status="claimed"
        )
        self.assertTrue(self.failed(mixed))
        self.assertEqual(set(Expense.objects.values_list("claim", flat=True)), {"reimbursable", ""})
        dry = self.call(
            self.alex, "mark_work_expenses", expense_ids=ids, status="claimed", dry_run=True
        )
        self.assertEqual(dry["would"], "mark 3 of 3 as claimed")
        self.assertEqual(Expense.objects.filter(claim="claimed").count(), 0)
        before = Change.objects.count()
        out = self.call(self.alex, "mark_work_expenses", expense_ids=ids[:2], status="claimed")
        self.assertEqual(out["changed"], ids[:2])
        self.assertEqual(Change.objects.count(), before + 2)
        out = self.call(self.alex, "mark_work_expenses", expense_ids=ids, status="reimbursed")
        self.assertEqual(out["changed"], ids)
        again = self.call(self.alex, "mark_work_expenses", expense_ids=ids, status="reimbursed")
        self.assertEqual((again["changed"], again["already"]), ([], ids))


class PageTests(WorkBase):
    def test_the_money_page_tells_the_three_kinds_apart(self):
        self.cost(self.alex, description="Groceries", amount=60, date="2026-03-06")
        self.expense(self.alex, description="Haircut", actual=25)
        taxi = self.expense(self.alex, description="Taxi", actual=18, expense_kind="work")
        hotel = self.expense(self.alex, description="Hotel", actual=80, expense_kind="work")
        self.client.force_login(self.alex)
        page = reverse("travel:money") + "?year=2026"
        props = pages.props(self.client, page)
        self.assertEqual(
            [(k["key"], k["spent"]) for k in props["kinds"]],
            [("", "55.00"), ("personal", "25.00"), ("shared", "30.00"), ("work", "0.00")],
        )
        self.assertEqual(props["totals"]["actual"], "55.00")
        self.assertEqual(props["owed_back"]["total"], "98.00")
        self.assertEqual(
            [(o["description"], o["receipts"]) for o in props["owed_back"]["items"]],
            [("Hotel", 0), ("Taxi", 0)],
        )
        only = pages.props(self.client, page + "&kind=shared")
        self.assertEqual([r["description"] for r in only["rows"]], ["Groceries"])
        self.assertEqual(only["totals"]["actual"], "30.00")
        # Tick two and mark them: one step.
        self.client.post(
            reverse("travel:work_mark"),
            {"ids": [taxi["id"], hotel["id"]], "status": "claimed", "next": page},
        )
        self.assertEqual(Expense.objects.filter(claim="claimed").count(), 2)
        self.client.post(reverse("travel:work_mark"), {"ids": [taxi["id"]], "status": "reimbursed"})
        props = pages.props(self.client, page)
        self.assertEqual(
            (props["owed_back"]["total"], props["owed_back"]["paid_back"]), ("80.00", "18.00")
        )
        # Someone else's ids do nothing.
        self.client.force_login(self.robin)
        self.client.post(
            reverse("travel:work_mark"), {"ids": [hotel["id"]], "status": "reimbursed"}
        )
        self.assertEqual(Expense.objects.get(pk=hotel["id"]).claim, "claimed")
        # And the pot page shows no trace of the work expenses.
        self.assertNotIn(
            "Taxi",
            str(pages.props(self.client, reverse("travel:group_costs", args=[self.pot.code]))),
        )

    def test_kind_buttons_on_the_website(self):
        taxi = Expense.objects.get(pk=self.expense(self.alex, description="Taxi", actual=18)["id"])
        self.client.force_login(self.alex)
        kind = reverse("travel:expense_kind", args=[taxi.code])
        self.client.post(kind, {"kind": "work"})
        taxi.refresh_from_db()
        self.assertEqual((taxi.is_work, taxi.claim), (True, "reimbursable"))
        self.client.force_login(self.robin)
        self.assertEqual(self.client.post(kind, {"kind": "personal"}).status_code, 404)
        self.client.force_login(self.alex)
        self.client.post(kind, {"kind": "shared", "pot": self.pot.code})
        self.assertFalse(Expense.objects.filter(pk=taxi.pk).exists())
        cost = self.pot.costs.get()
        self.assertEqual(self.net(), {"alex": D("9.00"), "robin": D("-9.00")})
        # Robin didn't pay it, so can't take it; Alex can, as a work expense.
        costs_page = reverse("travel:group_costs", args=[self.pot.code])
        self.client.force_login(self.robin)
        self.client.post(costs_page, {"do": "mine", "id": cost.pk, "kind": "work"})
        self.assertEqual(Expense.objects.count(), 0)
        self.client.force_login(self.alex)
        self.client.post(costs_page, {"do": "mine", "id": cost.pk, "kind": "work"})
        mine = Expense.objects.get()
        self.assertEqual((mine.owner, mine.is_work, mine.claim), (self.alex, True, "reimbursable"))
        self.assertEqual(self.net(), {})


class WorkForTests(WorkBase):
    """Work can be more than one thing: an employer, a client, a business."""

    def test_a_name_per_expense_reused_as_first_written(self):
        first = self.expense(self.alex, description="Train", actual=30, work_for="Northwind Ltd")
        # Saying who it is for says it is work; the name is kept as first written.
        self.assertEqual(
            (first["is_work"], first["claim"], first["work_for"]),
            (True, "reimbursable", "Northwind Ltd"),
        )
        again = self.expense(self.alex, description="Taxi", actual=12, work_for="  northwind ltd ")
        self.assertEqual(again["work_for"], "Northwind Ltd")
        self.expense(self.alex, description="Paper", actual=8, work_for="Studio Lark")
        self.expense(self.alex, description="Tram", actual=3, expense_kind="work")
        listed = self.call(self.alex, "list_work_expenses")
        self.assertEqual(listed["work_for_names"], ["Northwind Ltd", "Studio Lark"])
        self.assertEqual(
            listed["by_work_for"],
            {
                "Northwind Ltd": {"count": 2, "in_home_currency": "42.00"},
                "Studio Lark": {"count": 1, "in_home_currency": "8.00"},
                "(not said)": {"count": 1, "in_home_currency": "3.00"},
            },
        )
        only = self.call(self.alex, "list_work_expenses", work_for="studio lark")
        self.assertEqual([e["description"] for e in only["expenses"]], ["Paper"])
        # Nobody else learns the names.
        self.assertEqual(self.call(self.robin, "list_work_expenses")["work_for_names"], [])
        self.assertNotIn("Northwind", str(self.call(self.robin, "get_pot", code=self.pot.code)))

    def test_older_work_expenses_keep_working_and_personal_ones_hold_no_name(self):
        old = self.expense(self.alex, description="Tram", actual=3, expense_kind="work")
        self.assertNotIn("work_for", old)
        self.assertEqual(self.budget(self.alex)["totals"]["owed_back"], "3.00")
        named = self.call(
            self.alex, "set_expense_kind", expense_id=old["id"], kind="work", work_for="Studio Lark"
        )
        self.assertEqual(named["expense"]["work_for"], "Studio Lark")
        back = self.call(self.alex, "set_expense_kind", expense_id=old["id"], kind="personal")
        self.assertNotIn("work_for", back["expense"])
        self.assertEqual(Expense.objects.get(pk=old["id"]).work_for, "")

    def test_the_page_offers_the_names_and_sums_what_each_owes(self):
        self.expense(self.alex, description="Train", actual=30, work_for="Northwind Ltd")
        hotel = self.expense(self.alex, description="Hotel", actual=80, work_for="Studio Lark")
        self.client.force_login(self.alex)
        props = pages.props(self.client, reverse("travel:money") + "?year=2026")
        self.assertEqual(
            props["owed_back"]["by"],
            [
                {"name": "Studio Lark", "total": "80.00"},
                {"name": "Northwind Ltd", "total": "30.00"},
            ],
        )
        code = Expense.objects.get(pk=hotel["id"]).code
        edit = pages.props(self.client, reverse("travel:expense_edit", args=[code]))
        self.assertEqual(edit["work_for_names"], ["Northwind Ltd", "Studio Lark"])
        self.assertEqual(edit["form"]["fields"]["work_for"]["value"], "Studio Lark")
        self.client.force_login(self.robin)
        new = pages.props(self.client, reverse("travel:expense_create"))
        self.assertEqual(new["work_for_names"], [])


class ChartTests(WorkBase):
    def test_spending_by_month_and_category_leaves_out_what_comes_back(self):
        self.cost(
            self.alex, description="Groceries", amount=60, date="2026-03-06", category="groceries"
        )
        self.expense(self.alex, description="Haircut", actual=25, category="health")
        self.expense(
            self.alex,
            description="Notebook",
            actual=7,
            expense_kind="work",
            claim="",
            category="shopping",
            date="2026-05-02",
        )
        self.expense(
            self.alex, description="Taxi", actual=18, expense_kind="work", category="transport"
        )
        self.client.force_login(self.alex)
        charts = pages.props(self.client, reverse("travel:money") + "?year=2026")["charts"]
        self.assertEqual(len(charts["months"]), 12)
        by = {m["name"]: m for m in charts["months"]}
        march, may = by["March 2026"], by["May 2026"]
        self.assertEqual((march["personal"], march["shared"], march["work"]), (25.0, 30.0, 0.0))
        self.assertEqual((may["personal"], may["shared"], may["work"]), (0.0, 0.0, 7.0))
        self.assertEqual(
            charts["categories"],
            [
                {"label": "Groceries", "value": 30.0},
                {"label": "Health", "value": 25.0},
                {"label": "Shopping", "value": 7.0},
            ],
        )
        only = pages.props(self.client, reverse("travel:money") + "?year=2026&kind=work")["charts"]
        self.assertEqual(only["categories"], [{"label": "Shopping", "value": 7.0}])


class QuickEntryTests(WorkBase):
    """add_expense takes a few words, like the pot's quick entry."""

    def test_what_is_not_said_is_filled_in_and_listed(self):
        make_stay(
            self.alex.person,
            make_place(name="Bangkok", country="TH"),
            date(2026, 3, 1),
            date(2026, 3, 20),
        )
        reply = self.call(
            self.alex, "add_expense", description="dinner", actual=600, date="2026-03-07"
        )
        item = reply["item"]
        self.assertEqual((item["currency"], item["category"]), ("THB", "food"))
        self.assertEqual(
            reply["filled_in"],
            [
                "THB, the currency where you are staying (TH)",
                "the category eating out, from the words",
            ],
        )
        # With no stay that day, the home currency; said things are left alone.
        away = self.call(self.alex, "add_expense", description="thing", actual=5, date="2026-06-01")
        self.assertEqual((away["item"]["currency"], away["item"]["category"]), ("EUR", "other"))
        said = self.call(
            self.alex,
            "add_expense",
            description="dinner",
            actual=7,
            currency="USD",
            category="groceries",
            date="2026-03-08",
        )
        self.assertNotIn("filled_in", said)

    def test_the_same_expense_twice_is_asked_about(self):
        first = self.expense(self.alex, description="Work meal", actual=75, expense_kind="work")
        again = self.call(
            self.alex,
            "add_expense",
            description="Meal",
            actual=75,
            currency="EUR",
            date="2026-03-08",
            expense_kind="work",
        )
        self.assertFalse(again["saved"])
        self.assertEqual(again["possible_duplicate"][0]["expense_id"], first["id"])
        self.assertEqual(Expense.objects.filter(owner=self.alex).count(), 1)
        sure = self.call(
            self.alex,
            "add_expense",
            description="Meal",
            actual=75,
            currency="EUR",
            date="2026-03-08",
            confirm_duplicate=True,
        )
        self.assertEqual(sure["action"], "create")
        # Three days on it is another expense, and changing one never asks.
        self.expense(self.alex, description="Meal", actual=75, date="2026-03-12")
        self.expense(self.alex, id=first["id"], description="Work lunch")
        # Someone else's same amount is nobody's duplicate.
        self.expense(self.robin, description="Meal", actual=75, date="2026-03-08")

    def test_a_booking_typed_into_the_pot_is_asked_about(self):
        booking = make_booking(
            self.alex,
            title="Harbour hotel",
            kind="lodging",
            cost=200,
            currency="EUR",
            starts_at=datetime(2026, 3, 6, 15, 0, tzinfo=UTC),
        )
        typed = self.call(
            self.alex,
            "save_group_cost",
            code=self.pot.code,
            description="Hotel",
            amount=200,
            currency="EUR",
            date="2026-03-06",
        )
        self.assertFalse(typed["saved"])
        self.assertEqual(typed["possible_duplicate"][0]["booking_id"], booking.pk)
        self.assertIn("booking_id", typed["note"])
        self.assertEqual(self.pot.costs.count(), 0)
        linked = self.call(self.alex, "save_group_cost", code=self.pot.code, booking_id=booking.pk)
        self.assertFalse(self.failed(linked), linked)
        self.assertEqual(self.pot.costs.count(), 1)
        # And the other way round: a pot cost, then typed as an own expense.
        own = self.call(
            self.alex,
            "add_expense",
            description="Hotel",
            actual=200,
            currency="EUR",
            date="2026-03-06",
        )
        self.assertFalse(own["saved"])
        self.assertIn("pot", own["possible_duplicate"][0]["where"])


class OutOfThePotTests(WorkBase):
    def test_a_cost_taken_out_cannot_be_put_back_a_second_time(self):
        cost = self.cost(self.alex, description="Printer ink", amount=40, date="2026-03-06")
        self.call(
            self.alex,
            "set_expense_kind",
            code=self.pot.code,
            cost_id=cost["id"],
            kind="work",
        )
        self.assertEqual(
            Expense.objects.filter(owner=self.alex, description="Printer ink").count(), 1
        )
        self.assertEqual(TripCost.objects.filter(trip=self.pot).count(), 0)
        self.assertEqual(list(costs.removed(self.pot)), [])
        with self.assertRaises(costs.CostError):
            costs.restore_cost(self.alex, self.pot, cost["id"])
        # A cost someone simply removes can still be put back.
        other = self.cost(self.alex, description="Bread", amount=4, date="2026-03-06")
        costs.delete_cost(self.alex, TripCost.objects.get(pk=other["id"]))
        self.assertEqual(len(costs.removed(self.pot)), 1)

    def test_the_work_tab_says_what_is_owed_back(self):
        self.expense(self.alex, description="Train", actual=30, expense_kind="work")
        self.client.force_login(self.alex)
        kinds = pages.props(self.client, reverse("travel:money") + "?year=2026")["kinds"]
        work_tab = next(k for k in kinds if k["key"] == "work")
        self.assertEqual((work_tab["spent"], work_tab["owed"]), ("0.00", "30.00"))
        self.assertEqual(next(k for k in kinds if k["key"] == "personal")["owed"], "")


class SecondRoundTests(WorkBase):
    """Findings from testing the work name, the pot's end and the tools' words."""

    def post(self, **changes):
        page = reverse("travel:expense_create")
        fields = pages.props(self.client, page)["form"]["fields"]
        data = {k: f["value"] for k, f in fields.items() if f["value"] not in (None, False, [])}
        data |= {"description": "Cable", "actual": "33", "date": "2026-03-07", **changes}
        self.client.post(page, data)
        return Expense.objects.filter(owner=self.alex).order_by("-pk").first()

    def test_a_name_without_the_tick_is_a_work_expense_and_keeps_the_name(self):
        self.client.force_login(self.alex)
        saved = self.post(work_for="Northwind Ltd")
        self.assertEqual(
            (saved.is_work, saved.work_for, saved.claim), (True, "Northwind Ltd", "reimbursable")
        )
        # Ticked, and said not to be paid back: left as said.
        own = self.post(is_work="on", claim="", description="Pens", actual="4")
        self.assertEqual((own.is_work, own.claim), (True, ""))

    def test_ending_a_pot_goes_to_money_and_says_so(self):
        self.client.force_login(self.alex)
        reply = self.client.post(
            reverse("travel:group_trip", args=[self.pot.code]), {"do": "stop_sharing"}
        )
        self.assertRedirects(reply, reverse("travel:money"), fetch_redirect_response=False)
        page = pages.page(self.client, reverse("travel:money"))
        self.assertIn("has ended", str(page["shared"]["messages"]))

    def test_the_pot_invitation_speaks_of_costs(self):
        self.client.force_login(self.alex)
        people = pages.props(self.client, reverse("travel:group_people", args=[self.pot.code]))
        labels = str(people["form"]["fields"]["role"]["choices"])
        self.assertIn("costs", labels)
        self.assertNotIn("route", labels)

    def test_the_tools_say_what_they_did(self):
        made = self.call(
            self.alex,
            "add_expense",
            description="Train",
            actual=30,
            currency="EUR",
            date="2026-03-07",
            expense_kind="work",
        )
        self.assertTrue(any(line.startswith("reimbursable") for line in made["filled_in"]))
        attached = self.call(
            self.alex,
            "add_expense_receipt",
            expense_id=made["id"],
            filename="ticket.pdf",
            content_base64=base64.b64encode(PDF).decode(),
        )
        self.assertEqual(attached["receipts"], 1)


class ThirdRoundTests(WorkBase):
    """Findings from testing with the made-up test accounts."""

    def cost(self, user, amount, currency):
        members = {m.user_id: m for m in costs.people(self.pot)}
        return costs.save_cost(
            user,
            self.pot,
            {
                "description": "Dinner",
                "amount": amount,
                "currency": currency,
                "date": date(2026, 3, 7),
                "category": "food",
                "paid_by": members[user.pk].pk,
                "split": costs.Split.EQUAL,
                "parts": {m.pk: None for m in members.values()},
            },
        )

    def test_an_expense_split_with_someone_counts_as_shared(self):
        friend = Person.objects.create(owner=self.alex, name="Sam")
        one = Expense.objects.create(
            owner=self.alex,
            description="Taxi",
            actual=D("40"),
            currency="EUR",
            date=date(2026, 3, 7),
        )
        one.split_with.add(friend)
        (row,) = money.expense_rows(Expense.objects.filter(pk=one.pk))
        self.assertEqual((row.kind, row.share), (money.SHARED, D("0.5")))
        self.assertIn("Only you see", str(Expense._meta.get_field("split_with").help_text))

    def test_a_pot_s_new_cost_starts_in_your_own_last_currency_there_else_the_pot_s(self):
        self.cost(self.robin, "30", "USD")
        self.client.force_login(self.alex)
        here = reverse("travel:group_costs", args=[self.pot.code])
        self.assertEqual(
            pages.props(self.client, here)["form"]["values"]["currency"], pots.currency(self.pot)
        )
        self.cost(self.alex, "9", "GEL")
        self.assertEqual(pages.props(self.client, here)["form"]["values"]["currency"], "GEL")

    def test_an_ended_pot_leaves_no_dead_link_and_names_what_is_owed_first(self):
        self.cost(self.alex, "40", "EUR")
        self.client.force_login(self.alex)
        people = pages.props(self.client, reverse("travel:group_people", args=[self.pot.code]))
        (debt,) = people["trip"]["debts"]
        self.assertIn("20.00", debt)
        self.assertIn("owes", debt)
        group.stop_sharing(self.alex, self.pot)
        self.client.force_login(self.robin)
        rows = pages.props(self.client, reverse("travel:money") + "?year=2026")["rows"]
        (mine,) = [r for r in rows if r["pot"]]
        self.assertEqual(mine["pot"]["url"], "")  # still counted, no link to a page that is gone

    def test_a_new_expense_starts_on_today_and_a_new_booking_in_your_currency(self):
        self.client.force_login(self.alex)
        form = pages.props(self.client, reverse("travel:expense_create"))["form"]
        self.assertEqual(form["fields"]["date"]["value"], timezone.localdate().isoformat())
        booking = pages.props(self.client, reverse("travel:booking_create"))["form"]
        self.assertEqual(booking["fields"]["currency"]["value"], self.alex.profile.home_currency)

    def test_a_pot_invitation_shows_on_money(self):
        sam = get_user_model().objects.create_user("kit", "kit@example.com", "pw-for-tests-1")
        Follow.objects.create(follower=sam, followed=self.alex, status=Follow.Status.APPROVED)
        group.invite_user(self.alex, self.pot, sam)
        self.client.force_login(sam)
        (invitation,) = pages.props(self.client, reverse("travel:money"))["pots"]["invitations"]
        self.assertEqual(invitation["trip"], self.pot.title)
        self.assertTrue(invitation["pot"])

    def test_part_of_what_is_owed_can_be_recorded_as_paid(self):
        self.cost(self.alex, "40", "EUR")
        members = {m.user_id: m for m in costs.people(self.pot)}
        self.client.force_login(self.robin)
        self.client.post(
            reverse("travel:group_costs", args=[self.pot.code]),
            {
                "do": "payment",
                "from": members[self.robin.pk].pk,
                "to": members[self.alex.pk].pk,
                "amount": "5.00",
                "currency": "EUR",
            },
        )
        (debt,) = views_costs.open_debts(self.pot)
        self.assertIn("15.00", debt)


class HugePictureTests(WorkBase):
    def test_a_picture_that_would_unpack_to_gigabytes_is_refused_unread(self):
        from travel import receipts

        out = io.BytesIO()
        Image.new("1", (9000, 9000)).save(out, "PNG")  # a few kilobytes on disk
        self.assertLess(len(out.getvalue()), 200_000)
        one = Expense.objects.create(
            owner=self.alex,
            description="Taxi",
            actual=D("4"),
            currency="EUR",
            date=date(2026, 3, 7),
        )
        with self.assertRaises(receipts.ReceiptError):
            receipts.add(self.alex, one, "big.png", out.getvalue())
        self.assertFalse(ExpenseReceipt.objects.exists())

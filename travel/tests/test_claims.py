"""Insurance claims. Everyone, every clinic and every amount here is made up:
Ana has a "Sample Travel Cover" policy that renews every 28 days, and on
3 March 2027 she sees Clinic A and buys from Pharmacy B and Pharmacy C."""

import datetime as dt
import io
import zipfile

from django.test import TestCase, override_settings
from django.urls import reverse

from travel import account_data, calendar, claims, mcp, services, vault
from travel.models import Change
from travel.models_claims import Claim, ClaimFile

from . import pages
from .factories import follow, make_user

PDF = b"%PDF-1.4\n% a made-up report\n%%EOF\n"
JPEG = b"\xff\xd8\xff\xe0" + b"made-up photo of a slip " * 4
HEIC = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 24
REPORT_OK = {
    key: "yes"
    for key in (
        "letterhead",
        "patient",
        "date",
        "doctor",
        "signed",
        "reason",
        "onset",
        "final",
        "treatment",
    )
}


class Base(TestCase):
    def setUp(self):
        self.ana = make_user("ana")
        self.bo = make_user("bo")
        follow(self.bo, self.ana, level="full")
        claims.save_policy(
            self.ana,
            {
                "template": "safetywing-essential",
                "insurer": "Sample Travel Cover",
                "number": "STC-000",
                "renews_days": "28",
            },
        )
        # 28-day periods from 3 Feb 2027: 3 Feb–2 Mar, 3 Mar–30 Mar, 31 Mar–27 Apr.
        claims.add_period(self.ana, "2027-02-03", count=3)
        self.claim = claims.save_claim(self.ana, {"title": "Ankle, Porto", "country": "PT"})
        self.clinic = claims.add_visit(
            self.ana,
            self.claim,
            {"kind": "clinic", "provider": "Clinic A", "date": "2027-03-03", "tests": "on"},
        )
        self.b = claims.add_visit(
            self.ana,
            self.claim,
            {"kind": "pharmacy", "provider": "Pharmacy B", "date": "2027-03-03"},
        )
        self.c = claims.add_visit(
            self.ana,
            self.claim,
            {"kind": "pharmacy", "provider": "Pharmacy C", "date": "2027-03-04"},
        )
        self.paid_a = claims.add_payment(
            self.ana, self.claim, {"visit": self.clinic.pk, "amount": "80", "currency": "eur"}
        )
        self.paid_b = claims.add_payment(
            self.ana, self.claim, {"visit": self.b.pk, "amount": "12.50", "currency": "EUR"}
        )
        self.paid_c = claims.add_payment(
            self.ana, self.claim, {"visit": self.c.pk, "amount": "7,40", "currency": "EUR"}
        )

    def item(self, kind, visit=None, payment=None):
        return self.claim.items.get(
            kind=kind,
            visit=visit,
            payment=payment,
        )

    def row(self, item):
        sheet = claims.checklist(self.claim)
        rows = list(sheet["whole"])
        for visit in sheet["visits"]:
            rows += visit["items"]
            for payment in visit["payments"]:
                rows += payment["items"]
        return next(r for r in rows if r["id"] == item.pk)


class ChecklistTests(Base):
    def test_each_visit_and_payment_gets_its_own_documents(self):
        kinds = sorted(self.claim.items.values_list("kind", flat=True))
        # A report and results for the clinic, a prescription per pharmacy, and
        # an invoice and a proof for each of the three payments.
        self.assertEqual(
            kinds,
            ["invoice"] * 3 + ["prescription"] * 2 + ["proof"] * 3 + ["report", "results"],
        )
        sheet = claims.checklist(self.claim)
        self.assertEqual(sheet["claimed"], [{"currency": "EUR", "amount": "99.90"}])

    def test_a_suspected_diagnosis_is_incomplete_and_says_why(self):
        report = self.item("report", self.clinic)
        self.assertEqual(self.row(report)["state"], "missing")
        claims.add_file(self.ana, report, "report.pdf", PDF)
        claims.answer_item(self.ana, self.claim, report.pk, {**REPORT_OK, "final": "no"})
        row = self.row(report)
        self.assertEqual(row["state"], "incomplete")
        self.assertEqual(row["problems"], ["The report doesn't state a final diagnosis."])
        claims.answer_item(self.ana, self.claim, report.pk, REPORT_OK)
        self.assertEqual(self.row(report)["state"], "complete")
        # Only yes and no were kept: nothing of what the report says.
        self.assertEqual(set(report.__class__.objects.get(pk=report.pk).answers.values()), {True})

    def test_a_bank_screenshot_is_not_an_invoice_and_the_clinics_does_not_cover_it(self):
        claims.add_file(self.ana, self.item("proof", self.b, self.paid_b), "bank.jpg", JPEG)
        clinic_invoice = self.item("invoice", self.clinic, self.paid_a)
        claims.add_file(self.ana, clinic_invoice, "invoice.pdf", PDF)
        claims.answer_item(
            self.ana, self.claim, clinic_invoice.pk, {"items": "yes", "total": "yes"}
        )
        self.assertEqual(self.row(clinic_invoice)["state"], "complete")
        self.assertEqual(self.row(self.item("invoice", self.b, self.paid_b))["state"], "missing")
        self.assertIn("Pharmacy B: Itemised invoice missing.", claims.missing(self.claim))
        self.assertNotIn("Clinic A: Itemised invoice missing.", claims.missing(self.claim))

    def test_a_report_dated_before_the_results_asks_for_an_updated_one(self):
        report, results = self.item("report", self.clinic), self.item("results", self.clinic)
        claims.answer_item(self.ana, self.claim, report.pk, {"document_date": "2027-03-03"})
        self.assertEqual(self.row(report)["prompts"], [])
        claims.answer_item(self.ana, self.claim, results.pk, {"document_date": "2027-03-05"})
        self.assertIn("updated report", self.row(report)["prompts"][0])

    def test_skipping_adding_and_what_changes_with_the_claim(self):
        own = claims.add_item(self.ana, self.claim, "Referral letter")
        self.assertEqual(self.row(own)["state"], "missing")
        results = self.item("results", self.clinic)
        claims.skip_item(self.ana, self.claim, results.pk)
        self.assertEqual(self.row(results)["state"], "skipped")
        self.assertFalse(self.claim.items.filter(kind="police").exists())
        claims.save_claim(self.ana, {"title": "Ankle, Porto", "accident": "on"}, self.claim)
        self.assertTrue(self.claim.items.filter(kind="police").exists())


class DeadlineTests(Base):
    def test_the_last_day_is_sixty_days_after_the_period_the_visit_fell_in(self):
        # 3 March is the first day of the second period, which ends 30 March.
        self.assertEqual(claims.claim_by(self.claim), dt.date(2027, 5, 29))
        sheet = claims.checklist(self.claim)
        self.assertEqual(sheet["warnings"], [])
        self.assertIn("Earliest possible deadline", sheet["deadlines"][0]["note"])

    def test_a_visit_the_day_after_a_period_ends_is_in_the_next_one_or_none(self):
        other = claims.save_claim(self.ana, {"title": "Later"})
        claims.add_visit(self.ana, other, {"provider": "Clinic D", "date": "2027-04-28"})
        sheet = claims.checklist(other)
        self.assertIn("falls outside every period", sheet["warnings"][0])
        self.assertTrue(sheet["visits"][0]["outside"])
        self.assertIsNone(claims.claim_by(other))

    def test_across_a_leap_year(self):
        claims.add_period(self.ana, "2028-02-01", "2028-02-29")
        other = claims.save_claim(self.ana, {"title": "Leap"})
        claims.add_visit(self.ana, other, {"provider": "Clinic E", "date": "2028-02-29"})
        self.assertEqual(claims.claim_by(other), dt.date(2028, 4, 29))

    def test_reply_and_appeal_dates(self):
        claims.set_status(self.ana, self.claim, {"status": "more_info", "reply_by": "2027-05-05"})
        self.assertEqual(claims.checklist(self.claim)["deadlines"][1]["iso"], "2027-05-05")
        claims.set_status(self.ana, self.claim, {"status": "refused", "refused_on": "2027-05-10"})
        dates = {d["what"]: d for d in claims.checklist(self.claim)["deadlines"]}
        self.assertEqual(dates["Appeal by"]["iso"], "2027-11-06")
        self.assertEqual(dates["Appeal by"]["note"], "Appeals left: 2.")
        self.assertNotIn("Reply to the insurer by", dates)

    def test_overlapping_periods_are_refused(self):
        with self.assertRaises(claims.ClaimError):
            claims.add_period(self.ana, "2027-03-01", "2027-03-05")


class FileTests(Base):
    def test_an_original_comes_back_unchanged_and_is_unreadable_where_it_is_kept(self):
        stored = claims.add_file(self.ana, self.item("report", self.clinic), "scan.jpg", JPEG)
        self.assertEqual(claims.read_file(stored), JPEG)
        with stored.blob.open("rb") as f:
            kept = f.read()
        self.assertNotIn(b"made-up photo", kept)
        self.assertNotIn("scan", stored.blob.name)
        self.assertTrue(stored.blob.name.endswith(".bin"))
        self.client.force_login(self.ana)
        response = self.client.get(reverse("travel:claim_file", args=[stored.code]))
        self.assertEqual(response.content, JPEG)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertNotIn("scan", reverse("travel:claim_file", args=[stored.code]))

    def test_the_type_is_read_from_the_file_and_heic_is_kept(self):
        item = self.item("report", self.clinic)
        self.assertEqual(
            claims.add_file(self.ana, item, "IMG_1.HEIC", HEIC).media_type, "image/heic"
        )
        with self.assertRaises(claims.ClaimError):
            claims.add_file(self.ana, item, "report.pdf", b"<html>not a pdf</html>")
        with self.assertRaises(claims.ClaimError):
            claims.add_file(self.ana, item, "big.pdf", b"%PDF-" + b"0" * claims.MAX_FILE)

    def test_another_key_cannot_read_it(self):
        stored = claims.add_file(self.ana, self.item("report", self.clinic), "r.pdf", PDF)
        from cryptography.fernet import Fernet

        with override_settings(CLAIMS_FILE_KEY=Fernet.generate_key().decode()):
            with self.assertRaises(vault.Unreadable):
                claims.read_file(stored)

    def test_upload_through_the_page(self):
        self.client.force_login(self.ana)
        item = self.item("invoice", self.b, self.paid_b)
        upload = io.BytesIO(PDF)
        upload.name = "invoice.pdf"
        response = self.client.post(
            reverse("travel:claim_upload", args=[self.claim.code]), {"id": item.pk, "files": upload}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(item.files.get().sha256, ClaimFile.objects.get().sha256)
        props = pages.props(self.client, reverse("travel:claim_detail", args=[self.claim.code]))
        self.assertEqual(props["counts"]["incomplete"], 1)

    def test_deleting_removes_the_stored_copy_at_once_and_old_links_fail(self):
        stored = claims.add_file(self.ana, self.item("report", self.clinic), "r.pdf", PDF)
        storage, name = stored.blob.storage, stored.blob.name
        link = reverse("travel:claim_file", args=[stored.code])
        self.client.force_login(self.ana)
        self.assertEqual(self.client.get(link).status_code, 200)
        changes = Change.objects.filter(user=self.ana).count()
        page = reverse("travel:claim_detail", args=[self.claim.code])
        self.client.post(page, {"do": "file_remove", "code": stored.code})
        self.assertFalse(storage.exists(name))
        self.assertEqual(self.client.get(link).status_code, 404)
        # Nothing was written to the change history, so there is nothing to undo.
        self.assertEqual(Change.objects.filter(user=self.ana).count(), changes)

    def test_deleting_the_claim_or_the_account_takes_every_file(self):
        one = claims.add_file(self.ana, self.item("report", self.clinic), "r.pdf", PDF)
        two = claims.add_file(self.ana, self.item("proof", self.b, self.paid_b), "p.jpg", JPEG)
        storage, names = one.blob.storage, [one.blob.name, two.blob.name]
        self.client.force_login(self.ana)
        self.client.post(reverse("travel:claim_delete", args=[self.claim.code]))
        self.assertFalse(Claim.objects.filter(pk=self.claim.pk).exists())
        self.assertFalse(any(storage.exists(n) for n in names))
        again = claims.save_claim(self.ana, {"title": "Second"})
        visit = claims.add_visit(self.ana, again, {"provider": "Clinic F", "date": "2027-03-10"})
        kept = claims.add_file(self.ana, again.items.get(kind="report", visit=visit), "r.pdf", PDF)
        claims.set_wording(self.ana, "wording.pdf", PDF)
        self.assertEqual(ClaimFile.objects.count(), 2)
        account_data.delete_account(self.ana)
        self.assertFalse(storage.exists(kept.blob.name))
        self.assertEqual(ClaimFile.objects.count(), 0)

    def test_a_closed_claim_asks_and_never_deletes_by_itself(self):
        stored = claims.add_file(self.ana, self.item("report", self.clinic), "r.pdf", PDF)
        claims.set_status(self.ana, self.claim, {"status": "closed"})
        self.client.force_login(self.ana)
        page = reverse("travel:claim_detail", args=[self.claim.code])
        self.assertTrue(pages.props(self.client, page)["ask_files"])
        self.assertTrue(ClaimFile.objects.filter(pk=stored.pk).exists())
        self.client.post(page, {"do": "delete_files"})
        self.assertFalse(ClaimFile.objects.filter(pk=stored.pk).exists())
        self.assertFalse(pages.props(self.client, page)["ask_files"])

    def test_export_holds_the_claim_its_log_and_the_originals(self):
        claims.add_file(self.ana, self.item("report", self.clinic), "r.pdf", PDF)
        claims.add_log(self.ana, self.claim, {"kind": "asked", "date": "2027-05-03", "text": "x"})
        self.client.force_login(self.ana)
        response = self.client.get(reverse("travel:claim_export", args=[self.claim.code]))
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            names = archive.namelist()
            self.assertEqual(archive.read("files/01 r.pdf"), PDF)
            self.assertIn('"asked"', archive.read("claim.json").decode())
        self.assertEqual(names, ["claim.json", "files/01 r.pdf"])
        self.assertNotIn("Ankle", response["Content-Disposition"])
        self.assertEqual(
            account_data.export(self.ana)["insurance_claims"][0]["title"], "Ankle, Porto"
        )


class OnlyTheOwnerTests(Base):
    """Bo follows Ana with full access, and finds nothing."""

    def setUp(self):
        super().setUp()
        self.stored = claims.add_file(self.ana, self.item("report", self.clinic), "r.pdf", PDF)
        self.client.force_login(self.bo)

    def test_no_page_or_address_opens_for_anyone_else(self):
        code = self.claim.code
        for name, args in (
            ("claim_detail", [code]),
            ("claim_clinic", [code]),
            ("claim_export", [code]),
            ("claim_file", [self.stored.code]),
        ):
            self.assertEqual(self.client.get(reverse(f"travel:{name}", args=args)).status_code, 404)
        for name in ("claim_delete", "claim_upload", "claim_detail"):
            response = self.client.post(reverse(f"travel:{name}", args=[code]), {"do": "status"})
            self.assertEqual(response.status_code, 404)
        self.assertTrue(Claim.objects.filter(pk=self.claim.pk).exists())
        mine = pages.props(self.client, reverse("travel:claims"))
        self.assertEqual((mine["policy"], mine["claims"]), (None, []))
        self.assertEqual(account_data.export(self.bo)["insurance_claims"], [])

    def test_signed_out_gets_the_sign_in_page(self):
        self.client.logout()
        response = self.client.get(reverse("travel:claim_file", args=[self.stored.code]))
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response["Location"])

    def test_nothing_of_it_is_in_search_the_feed_the_admin_or_the_connector(self):
        for query in ("Ankle", "Clinic A", "Sample Travel Cover", "Pharmacy"):
            self.assertEqual(services.search(self.bo, query), [])
            self.assertEqual(services.search(self.ana, query), [])
        seen = "".join(
            self.client.get(reverse(f"travel:{name}")).content.decode()
            for name in ("dashboard", "people", "timeline", "money")
        )
        profile = self.ana.profile
        profile.calendar_key = calendar.new_key()
        profile.save()
        got = self.client.get(reverse("travel:calendar_feed", args=[calendar.token_for(profile)]))
        self.assertEqual(got.status_code, 200)
        feed = got.content.decode()
        for word in ("Ankle", "Clinic A", "Sample Travel Cover"):
            self.assertNotIn(word, seen)
            self.assertNotIn(word, feed)
        from django.contrib import admin

        registered = {model.__name__ for model in admin.site._registry}
        self.assertFalse({n for n in registered if "Claim" in n or "Polic" in n})
        self.assertFalse([n for n in mcp.TOOLS if "claim" in n or "polic" in n])

    def test_a_linked_expense_says_nothing_of_the_claim(self):
        from travel.models import Expense

        # The expense has no way back to the claim, and only one's own can be linked.
        self.assertFalse(
            [f.name for f in Expense._meta.get_fields() if "claimpayment" in f.name.lower()]
        )
        theirs = Expense.objects.create(
            owner=self.bo,
            description="Bo's own",
            date=dt.date(2027, 3, 3),
            actual=5,
            currency="EUR",
        )
        paid = claims.add_payment(
            self.ana,
            self.claim,
            {"visit": self.clinic.pk, "amount": "5", "currency": "EUR", "expense": theirs.code},
        )
        self.assertIsNone(paid.expense)

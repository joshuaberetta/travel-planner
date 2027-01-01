"""Insurance claims. Everyone, every clinic and every amount here is made up:
Ana has a "Sample Travel Cover" policy that renews every 28 days, and on
3 March 2027 she sees Clinic A and buys from Pharmacy B and Pharmacy C."""

import datetime as dt
import io
import zipfile
from decimal import Decimal as D

from django.test import TestCase, override_settings
from django.urls import reverse

from travel import account_data, calendar, claims, health_consent, mcp, mcp_claims, services, vault
from travel.models import Change
from travel.models_claims import Claim, ClaimFile, InsurancePolicy

from . import pages
from .factories import follow, invite_to, make_user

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
        invite_to(self.ana, "claims")
        invite_to(self.bo, "claims")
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

    def test_a_report_dated_before_the_results_stays_to_sort_out(self):
        report = self.item("report", self.clinic)
        results = self.item("results", self.clinic)
        claims.add_file(self.ana, report, "report.pdf", PDF)
        claims.add_file(self.ana, results, "results.pdf", PDF)
        rows = claims.checklist(self.claim)["visits"][0]["items"]
        self.assertEqual(rows[0]["id"], report.pk)  # the report always leads the visit
        yes = {q["key"]: "yes" for q in rows[0]["questions"]}
        claims.answer_item(self.ana, self.claim, report.pk, {**yes, "document_date": "2026-03-03"})
        claims.answer_item(self.ana, self.claim, results.pk, {"document_date": "2026-03-05"})

        def row():
            sheet = claims.checklist(self.claim)
            found = next(r for r in sheet["visits"][0]["items"] if r["id"] == report.pk)
            return found, [line for line in sheet["missing"] if "dated before" in line]

        found, lines = row()
        self.assertEqual((found["state"], found["outdated"]), ("incomplete", True))
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("Clinic A: "))
        self.assertEqual(claims.missing(self.claim), claims.checklist(self.claim)["missing"])
        # She says this one will do: it is complete, until its date changes.
        self.client.force_login(self.ana)
        self.client.post(
            reverse("travel:claim_detail", args=[self.claim.code]),
            {"do": "current", "id": report.pk},
        )
        found, lines = row()
        self.assertEqual((found["state"], found["outdated"], lines), ("complete", False, []))
        claims.answer_item(self.ana, self.claim, report.pk, {**yes, "document_date": "2026-03-04"})
        self.assertEqual(row()[0]["state"], "incomplete")
        # An updated report, dated after the results, settles it; so does "not needed".
        claims.answer_item(self.ana, self.claim, report.pk, {**yes, "document_date": "2026-03-06"})
        self.assertEqual(row()[0]["state"], "complete")
        claims.answer_item(self.ana, self.claim, report.pk, {**yes, "document_date": "2026-03-03"})
        claims.skip_item(self.ana, self.claim, report.pk, True)
        self.assertEqual(row()[1], [])

    def test_an_unchecked_document_is_named_in_what_is_left(self):
        claims.add_file(self.ana, self.item("invoice", self.b, self.paid_b), "b.pdf", PDF)
        lines = claims.checklist(self.claim)["missing"]
        self.assertIn("Pharmacy B: Itemised invoice: not checked yet.", lines)
        self.assertFalse([line for line in lines if line.endswith("tick what it says.")])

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
        # The connector has claim tools, but none for someone who hasn't let them in.
        for user in (self.ana, self.bo):
            listed = {
                t["name"] for t in mcp._tools_list(user, {"read", "budget"}, {}, "mcp")["tools"]
            }
            self.assertFalse(listed & mcp_claims.NAMES)
            with self.assertRaises(mcp.RpcError):
                mcp._tools_call(user, {"read", "budget"}, {"name": "list_claims"}, "mcp")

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


class ReminderTests(Base):
    """The last day to claim is 29 May 2027 (see DeadlineTests)."""

    def setUp(self):
        super().setUp()
        self.ana.email = "ana@example.com"
        self.ana.save()

    def send(self, month, day):
        from travel import claim_reminders

        return claim_reminders.send(dt.date(2027, month, day))

    def test_fourteen_seven_two_days_before_and_on_the_day_once_each(self):
        from django.core import mail

        self.assertEqual(self.send(5, 14), 0)  # fifteen days before
        for month, day in ((5, 15), (5, 22), (5, 27), (5, 29)):
            self.assertEqual(self.send(month, day), 1, (month, day))
            self.assertEqual(self.send(month, day), 0)  # run again: nothing twice
        self.assertEqual(self.send(5, 28), 0)
        self.assertEqual(len(mail.outbox), 4)
        self.assertEqual({m.to[0] for m in mail.outbox}, {"ana@example.com"})

    def test_a_reminder_carries_none_of_the_claims_details(self):
        from django.core import mail

        claims.add_file(self.ana, self.item("report", self.clinic), "scan-of-report.pdf", PDF)
        self.send(5, 15)
        message = mail.outbox[0]
        self.assertIn("An insurance claim needs a document by 29 May", message.subject)
        whole = message.subject + message.body + str(message.alternatives)
        for word in (
            "Ankle",
            "Porto",
            "Clinic",
            "Pharmacy",
            "Sample",
            "STC",
            "12.50",
            "99.90",
            "scan",
        ):
            self.assertNotIn(word, whole)
        self.assertNotIn(self.claim.code, whole)
        self.assertEqual(message.attachments, [])
        self.assertIn("/claims/", message.body)

    def test_off_per_claim_and_only_for_the_date_that_applies(self):
        from django.core import mail

        claims.save_claim(self.ana, {"title": "Ankle, Porto", "reminders_shown": "1"}, self.claim)
        self.assertEqual(self.send(5, 15), 0)
        claims.save_claim(
            self.ana,
            {"title": "Ankle, Porto", "reminders_shown": "1", "reminders": "on"},
            self.claim,
        )
        # Once sent, the last day to claim no longer matters; the reply date does.
        claims.set_status(self.ana, self.claim, {"status": "more_info", "reply_by": "2027-05-17"})
        self.assertEqual(self.send(5, 15), 1)
        self.assertIn("needs an answer by 17 May", mail.outbox[0].subject)
        claims.set_status(self.ana, self.claim, {"status": "closed"})
        self.assertEqual(self.send(5, 17), 0)


class PacketTests(Base):
    def setUp(self):
        super().setUp()
        from PIL import Image

        picture = io.BytesIO()
        Image.new("RGB", (40, 60), "white").save(picture, "JPEG")
        self.jpeg = picture.getvalue()
        sheet = io.BytesIO()
        Image.new("RGB", (30, 30), "white").save(sheet, "PDF")
        self.pdf = sheet.getvalue()
        self.first = claims.add_file(
            self.ana, self.item("report", self.clinic), "report.pdf", self.pdf
        )
        self.second = claims.add_file(
            self.ana, self.item("proof", self.b, self.paid_b), "bank.jpg", self.jpeg
        )
        self.third = claims.add_file(
            self.ana, self.item("invoice", self.c, self.paid_c), "invoice.pdf", self.pdf
        )

    def read(self, data):
        from pypdf import PdfReader

        return PdfReader(io.BytesIO(data))

    def test_a_cover_then_every_original_in_order_with_the_totals(self):
        from travel import claim_packet

        (packet,) = claim_packet.build(self.ana, self.claim)
        reader = self.read(packet)
        cover = reader.pages[0].extract_text()
        self.assertIn("not an invoice", cover)
        self.assertIn("99.90 EUR", cover)
        self.assertIn("STC-000", cover)
        order = [cover.index(name) for name in ("report.pdf", "bank.jpg", "invoice.pdf")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(len(reader.pages), 4)  # the cover and one page per original
        # The photo is in the packet as the very bytes that were uploaded.
        images = [image.data for page in reader.pages for image in page.images]
        self.assertIn(self.jpeg, images)
        with zipfile.ZipFile(io.BytesIO(claim_packet.originals(self.ana, self.claim))) as z:
            self.assertEqual(z.namelist(), ["01 report.pdf", "02 bank.jpg", "03 invoice.pdf"])
            self.assertEqual(z.read("02 bank.jpg"), self.jpeg)
            self.assertEqual(z.read("01 report.pdf"), self.pdf)

    def test_the_downloads_hold_every_page_of_every_original_untouched(self):
        from reportlab.pdfgen import canvas

        def pages_of(words):
            out = io.BytesIO()
            sheet = canvas.Canvas(out, pagesize=(300, 500))
            for word in words:
                sheet.drawString(40, 400, word)
                sheet.showPage()
            sheet.save()
            return out.getvalue()

        long = pages_of(["Results one", "Results two", "Results three"])
        claims.add_file(self.ana, self.item("results", self.clinic), "results.pdf", long)
        self.client.force_login(self.ana)
        built = pages.props(
            self.client, reverse("travel:claim_packet", args=[self.claim.code]) + "?build=1"
        )["built"]
        packet = self.read(self.client.get(built["parts"][0]["url"]).content)
        # Cover, then report, results (three pages), the photo, the invoice.
        self.assertEqual(len(packet.pages), 7)
        text = [page.extract_text().strip() for page in packet.pages]
        self.assertEqual(text[2:5], ["Results one", "Results two", "Results three"])
        original = self.read(long)
        for copied, source in zip(packet.pages[2:5], original.pages, strict=True):
            self.assertEqual(copied.get_contents().get_data(), source.get_contents().get_data())
            self.assertEqual(copied.mediabox, source.mediabox)
        self.assertEqual([i.data for i in packet.pages[5].images], [self.jpeg])
        cover = text[0]
        self.assertIn("80.00 EUR", cover)
        self.assertIn("99.90 EUR", cover)
        names = ["report.pdf", "results.pdf", "bank.jpg", "invoice.pdf"]
        self.assertEqual(sorted(names, key=cover.index), names)
        got = self.client.get(built["zip"])
        with zipfile.ZipFile(io.BytesIO(got.content)) as z:
            self.assertEqual(
                z.namelist(), ["01 report.pdf", "02 results.pdf", "03 bank.jpg", "04 invoice.pdf"]
            )
            self.assertEqual(z.read("02 results.pdf"), long)
            self.assertEqual(z.read("03 bank.jpg"), self.jpeg)
            self.assertEqual(z.read("04 invoice.pdf"), self.pdf)

    def test_only_what_was_asked_for_and_split_for_email(self):
        from unittest import mock

        from travel import claim_packet

        only = [self.item("proof", self.b, self.paid_b).pk]
        (packet,) = claim_packet.build(self.ana, self.claim, only)
        cover = self.read(packet).pages[0].extract_text()
        self.assertIn("bank.jpg", cover)
        self.assertNotIn("report.pdf", cover)
        with mock.patch.object(claim_packet, "MB", 300):  # so small files need splitting
            parts = claim_packet.build(self.ana, self.claim, None, 10)
        self.assertEqual(len(parts), 3)
        self.assertIn("2 of 3", self.read(parts[1]).pages[0].extract_text())

    def test_a_file_that_cannot_go_in_is_listed_and_the_page_says_what_is_missing(self):
        claims.add_file(self.ana, self.item("results", self.clinic), "IMG.HEIC", HEIC)
        self.client.force_login(self.ana)
        page = reverse("travel:claim_packet", args=[self.claim.code])
        props = pages.props(self.client, page)
        self.assertIsNone(props["built"])
        self.assertIn("Pharmacy B: Itemised invoice missing.", props["missing"])
        props = pages.props(self.client, page + "?build=1")
        self.assertEqual(len(props["built"]["parts"]), 1)
        self.assertEqual([f["name"] for f in props["built"]["left_out"]], ["IMG.HEIC"])
        got = self.client.get(props["built"]["parts"][0]["url"])
        self.assertEqual(got["Content-Type"], "application/pdf")
        self.assertNotIn("Ankle", got["Content-Disposition"])
        self.client.force_login(self.bo)
        for name, args in (
            ("claim_packet", [self.claim.code]),
            ("claim_packet_file", [self.claim.code, 1]),
            ("claim_originals", [self.claim.code]),
        ):
            self.assertEqual(self.client.get(reverse(f"travel:{name}", args=args)).status_code, 404)


class MoneyOfferTests(Base):
    """What a claim's progress means for the expenses it is for: offered to
    the owner, never done unasked. Every amount is made up."""

    SCOPES = {"read", "write", "budget"}

    def setUp(self):
        import datetime as dt
        from decimal import Decimal

        from travel.models import Expense

        super().setUp()
        self.ana.profile.claims_connector = True
        self.ana.profile.save()
        self.bill = Expense.objects.create(
            owner=self.ana,
            description="Made-up clinic bill",
            category="health",
            date=dt.date(2026, 12, 3),
            actual=Decimal(200),
            currency="EUR",
        )
        claims.add_payment(
            self.ana,
            self.claim,
            {
                "visit": self.clinic.pk,
                "amount": "200",
                "currency": "EUR",
                "expense": self.bill.code,
            },
        )
        self.client.force_login(self.ana)
        self.url = reverse("travel:claim_detail", args=[self.claim.code])

    def call(self, name, **arguments):
        import json

        out = mcp._tools_call(self.ana, self.SCOPES, {"name": name, "arguments": arguments}, "mcp")
        return json.loads(out["content"][0]["text"])

    def spent(self):
        import datetime as dt

        from travel import money

        rows = money.rows_for(self.ana, dt.date(2026, 12, 1), dt.date(2026, 12, 31))
        totals = money.total(rows, "EUR")
        return totals.actual, totals.owed

    def offers(self):
        return [(o["kind"], o["can_apply"]) for o in claims.money_offers(self.claim)]

    def test_it_is_offered_as_coming_back_and_nothing_changes_until_taken(self):
        self.assertEqual(self.offers(), [("coming_back", True)])
        self.assertEqual(self.spent(), (200, 0))
        (offer,) = pages.props(self.client, self.url)["money_offers"]
        self.assertEqual([e["description"] for e in offer["expenses"]], ["Made-up clinic bill"])
        self.assertEqual(self.spent(), (200, 0))  # looking changed nothing
        self.client.post(self.url, {"do": "money", "kind": "coming_back"})
        self.bill.refresh_from_db()
        self.assertEqual((self.bill.claim, self.bill.back_from), ("reimbursable", "Insurance"))
        self.assertEqual(self.spent(), (0, 200))
        self.assertEqual(self.offers(), [])
        # The expense says nothing of the claim.
        self.assertNotIn("Ankle", self.bill.back_from + self.bill.notes + self.bill.purpose)

    def test_a_claim_already_sent_marks_it_as_asked_for(self):
        claims.set_status(self.ana, self.claim, {"status": "submitted"})
        claims.apply_money_offer(self.ana, self.claim, "coming_back")
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.claim, "claimed")

    def test_refused_offers_to_count_it_as_own_spending(self):
        claims.apply_money_offer(self.ana, self.claim, "coming_back")
        claims.set_status(self.ana, self.claim, {"status": "refused"})
        # Setting the status changed nothing on the expense.
        self.assertEqual(self.spent(), (0, 200))
        self.assertEqual(self.offers(), [("not_coming_back", True)])
        self.client.post(self.url, {"do": "money", "kind": "not_coming_back"})
        self.assertEqual(self.spent(), (200, 0))
        self.assertEqual(self.offers(), [])

    def test_part_paid_offers_to_note_what_came(self):
        claims.apply_money_offer(self.ana, self.claim, "coming_back")
        claims.set_status(
            self.ana, self.claim, {"status": "part_paid", "paid": "150", "currency": "EUR"}
        )
        self.assertEqual(self.spent(), (0, 200))
        self.assertEqual(self.offers(), [("part_paid", True)])
        dry = self.call(
            "apply_claim_to_expenses", claim=self.claim.code, change="part_paid", dry_run=True
        )
        self.assertTrue(dry["dry_run"])
        self.assertEqual(self.spent(), (0, 200))
        done = self.call("apply_claim_to_expenses", claim=self.claim.code, change="part_paid")
        self.assertEqual([e["now"] for e in done["expenses"]], ["Paid back"])
        self.bill.refresh_from_db()
        self.assertEqual((self.bill.claim, self.bill.back_got), ("reimbursed", 150))
        # The 50 that did not come is own spending, in the month of the cost.
        self.assertEqual(self.spent(), (50, 0))

    def test_part_paid_over_several_expenses_is_left_to_the_owner(self):
        import datetime as dt
        from decimal import Decimal

        from travel.models import Expense

        other = Expense.objects.create(
            owner=self.ana,
            description="Made-up pharmacy",
            category="health",
            date=dt.date(2026, 12, 4),
            actual=Decimal(40),
            currency="EUR",
        )
        claims.add_payment(
            self.ana,
            self.claim,
            {"visit": self.b.pk, "amount": "40", "currency": "EUR", "expense": other.code},
        )
        claims.apply_money_offer(self.ana, self.claim, "coming_back")
        claims.set_status(self.ana, self.claim, {"status": "part_paid", "paid": "150"})
        self.assertEqual(self.offers(), [("part_paid", False)])
        with self.assertRaises(claims.ClaimError):
            claims.apply_money_offer(self.ana, self.claim, "part_paid")
        self.assertEqual(self.spent(), (0, 240))

    def test_the_connector_lists_the_offer_and_a_work_expense_is_left_alone(self):
        got = self.call("get_claim", claim=self.claim.code)
        self.assertEqual([o["change"] for o in got["expense_offers"]], ["coming_back"])
        self.bill.is_work = True
        self.bill.claim = "reimbursable"
        self.bill.save()
        self.assertEqual(self.call("get_claim", claim=self.claim.code)["expense_offers"], [])
        with self.assertRaises(mcp.RpcError):
            self.call("apply_claim_to_expenses", claim=self.claim.code, change="coming_back")

    def test_nobody_else_can_take_an_offer(self):
        self.client.force_login(self.bo)
        said = self.client.post(self.url, {"do": "money", "kind": "coming_back"})
        self.assertEqual(said.status_code, 404)
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.claim, "")


class ConnectorTests(Base):
    """Off until Ana switches it on; then hers alone."""

    SCOPES = {"read", "write", "budget"}

    def setUp(self):
        super().setUp()
        for user in (self.ana, self.bo):
            user.profile.claims_connector = True
            user.profile.save()

    def call(self, user, name, **arguments):
        import json

        out = mcp._tools_call(user, self.SCOPES, {"name": name, "arguments": arguments}, "mcp")
        return json.loads(out["content"][0]["text"])

    def test_lists_and_the_checklist_carry_no_file_contents(self):
        import base64

        item = self.item("proof", self.b, self.paid_b)
        added = self.call(
            self.ana,
            "add_claim_document",
            claim=self.claim.code,
            item_id=item.pk,
            filename="bank.jpg",
            content_base64=base64.b64encode(JPEG).decode(),
        )
        self.assertEqual(self.call(self.ana, "list_claims")["claims"][0]["title"], "Ankle, Porto")
        whole = self.call(self.ana, "get_claim", claim=self.claim.code)
        self.assertNotIn("content_base64", pages.text(whole))
        self.assertIn("Pharmacy B: Itemised invoice missing.", whole["missing"])
        read = self.call(self.ana, "get_claim_document", file_id=added["added"]["file_id"])
        self.assertEqual(base64.b64decode(read["content_base64"]), JPEG)
        checked = self.call(
            self.ana,
            "check_claim_document",
            claim=self.claim.code,
            item_id=item.pk,
            answers={"matches": True},
        )
        self.assertEqual(checked["document"]["state"], "complete")
        packet = self.call(self.ana, "build_claim_packet", claim=self.claim.code)
        self.assertEqual(len(packet["parts"]), 1)
        self.assertNotIn("content", pages.text(packet))

    def test_a_dry_run_writes_and_deletes_nothing(self):
        import base64

        stored = claims.add_file(self.ana, self.item("report", self.clinic), "r.pdf", PDF)
        name = stored.blob.name
        self.call(self.ana, "delete_claim_document", file_id=stored.code, dry_run=True)
        self.call(self.ana, "delete_claim", claim=self.claim.code, dry_run=True)
        self.assertTrue(stored.blob.storage.exists(name))
        self.assertEqual(claims.read_file(ClaimFile.objects.get(pk=stored.pk)), PDF)
        self.call(
            self.ana,
            "add_claim_document",
            claim=self.claim.code,
            item_id=self.item("results", self.clinic).pk,
            content_base64=base64.b64encode(PDF).decode(),
            dry_run=True,
        )
        health_consent.settle(self.ana, health_consent.CLAIMS, True)  # as ticked on the site
        self.call(self.ana, "save_claim", title="Preview only", dry_run=True)
        self.assertEqual((ClaimFile.objects.count(), Claim.objects.count()), (1, 1))
        self.call(self.ana, "delete_claim", claim=self.claim.code)
        self.assertFalse(stored.blob.storage.exists(name))

    def test_someone_else_reaches_nothing(self):
        stored = claims.add_file(self.ana, self.item("report", self.clinic), "r.pdf", PDF)
        self.assertEqual(self.call(self.bo, "list_claims")["claims"], [])
        self.assertEqual(self.call(self.bo, "list_policies")["policies"], [])
        for name, arguments in (
            ("get_claim", {"claim": self.claim.code}),
            ("claim_missing", {"claim": self.claim.code}),
            ("build_claim_packet", {"claim": self.claim.code}),
            ("delete_claim", {"claim": self.claim.code}),
            ("get_claim_document", {"file_id": stored.code}),
            ("delete_claim_document", {"file_id": stored.code}),
            ("apply_claim_to_expenses", {"claim": self.claim.code, "change": "coming_back"}),
        ):
            with self.assertRaises(mcp.RpcError, msg=name):
                mcp._tools_call(self.bo, self.SCOPES, {"name": name, "arguments": arguments}, "mcp")
        self.assertTrue(Claim.objects.filter(pk=self.claim.pk).exists())

    def test_the_switch_is_on_the_claims_page_and_off_by_default(self):
        cy = make_user("cy")
        invite_to(cy, "claims")
        self.assertFalse(cy.profile.claims_connector)
        self.client.force_login(cy)
        self.assertFalse(pages.props(self.client, reverse("travel:claims"))["connector"])
        self.client.post(reverse("travel:policy_edit"), {"do": "connector", "on": "1"})
        self.assertTrue(pages.props(self.client, reverse("travel:claims"))["connector"])
        from travel import assistant

        self.assertFalse({t["name"] for t in assistant.tools(self.ana)} & mcp_claims.NAMES)


class TypedAmountTests(Base):
    def test_every_amount_on_a_claim_is_read_as_typed(self):
        paid = claims.add_payment(
            self.ana, self.claim, {"visit": self.clinic.pk, "amount": "1,200", "currency": "EUR"}
        )
        self.assertEqual(paid.amount, D(1200))
        for typed, meant in (
            ("1.200", 1200),
            ("1 200,50", "1200.50"),
            ("12.50", "12.50"),
            ("12,50", "12.50"),
        ):
            data = {"status": self.claim.status, "paid": typed, "refused": typed}
            claim = claims.set_status(self.ana, self.claim, data)
            self.assertEqual((claim.paid, claim.refused), (D(meant), D(meant)), typed)
        with self.assertRaises(claims.ClaimError):
            claims.set_status(self.ana, self.claim, {"status": self.claim.status, "paid": "1.2.3"})

    def test_two_payments_at_one_place_are_told_apart(self):
        claims.add_payment(
            self.ana, self.claim, {"visit": self.clinic.pk, "amount": "35", "currency": "EUR"}
        )
        lines = claims.missing(self.claim)
        self.assertEqual(len(lines), len(set(lines)))
        self.assertTrue(any("the payment of 80.00 EUR" in line for line in lines))
        self.assertTrue(any("the payment of 35.00 EUR" in line for line in lines))
        # Two payments alike in every way: one line, with a count.
        claims.add_payment(
            self.ana, self.claim, {"visit": self.clinic.pk, "amount": "35", "currency": "EUR"}
        )
        lines = claims.missing(self.claim)
        self.assertEqual(len(lines), len(set(lines)))
        self.assertTrue(any("(2 times)" in line for line in lines))

    def test_saving_where_it_stands_says_so(self):
        self.client.force_login(self.ana)
        url = reverse("travel:claim_detail", args=[self.claim.code])
        answer = self.client.post(url, {"do": "status", "status": self.claim.status}, follow=True)
        self.assertIn("Saved where it stands.", [str(m) for m in answer.context["messages"]])


class WebsiteTests(Base):
    """The policy and a claim, start to finish, on the pages themselves."""

    def post(self, name, *args, **data):
        self.client.force_login(self.bo)  # bo has no policy or claim yet
        return self.client.post(reverse(f"travel:{name}", args=args), data)

    def shown(self):
        self.client.force_login(self.bo)
        return pages.props(self.client, reverse("travel:policy_edit"))["policy"]

    def test_saving_the_policy(self):
        self.assertIsNone(self.shown())
        said = {"insurer": "Example Cover", "plan": "Basic", "number": "EX-1", "renews_days": "28"}
        response = self.post("policy_edit", do="save", template="safetywing-essential", **said)
        self.assertRedirects(response, reverse("travel:policy_edit"))
        policy = self.shown()
        self.assertEqual({k: str(policy[k]) for k in said}, said)
        self.post("policy_edit", do="period", start="2027-02-03", count="2")
        self.assertEqual(len(self.shown()["periods"]), 2)
        self.assertEqual(claims.policy(self.ana).insurer, "Sample Travel Cover")

    def test_editing_the_policy(self):
        self.post("policy_edit", do="save", insurer="Example Cover", number="EX-1")
        self.post("policy_edit", do="save", insurer="Example Cover", number="EX-2", notes="By post")
        policy = self.shown()
        self.assertEqual((policy["number"], policy["notes"]), ("EX-2", "By post"))
        self.assertEqual(InsurancePolicy.objects.filter(owner=self.bo).count(), 1)
        # Its wording, as a file: kept with the policy, and opened by bo alone.
        upload = io.BytesIO(PDF)
        upload.name = "wording.pdf"
        self.post("policy_edit", do="wording", file=upload)
        self.assertEqual(self.shown()["wording"]["name"], "wording.pdf")
        opened = reverse("travel:claim_file", args=[claims.policy(self.bo).wording.code])
        self.assertEqual(self.client.get(opened).content, PDF)
        self.client.force_login(self.ana)
        self.assertEqual(self.client.get(opened).status_code, 404)

    def test_starting_a_claim(self):
        response = self.post("claim_create", title="Tooth, Porto", country="PT", agree="on")
        [claim] = claims.mine(self.bo)
        self.assertRedirects(response, reverse("travel:claim_detail", args=[claim.code]))
        self.assertEqual(
            (claim.title, claim.country, claim.status), ("Tooth, Porto", "PT", "collecting")
        )
        self.post("claim_create", title="")
        self.assertEqual(claims.mine(self.bo).count(), 1)

    def test_a_file_uploaded_to_the_new_claim(self):
        self.post("claim_create", title="Tooth, Porto", country="PT", agree="on")
        [claim] = claims.mine(self.bo)
        self.post(
            "claim_detail", claim.code, do="visit", kind="clinic", provider="Clinic D",
            date="2027-03-05",
        )  # fmt: skip
        item = claim.items.first()
        upload = io.BytesIO(PDF)
        upload.name = "report.pdf"
        response = self.post("claim_upload", claim.code, id=item.pk, files=upload)
        self.assertRedirects(response, reverse("travel:claim_detail", args=[claim.code]))
        self.assertEqual(claims.read_file(item.files.get()), PDF)
        # Another person's claim takes nothing.
        upload.seek(0)
        theirs = self.claim.items.first()
        response = self.post("claim_upload", self.claim.code, id=theirs.pk, files=upload)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(ClaimFile.objects.count(), 1)

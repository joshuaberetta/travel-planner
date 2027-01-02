"""One-time links that take a receipt for one expense, and what the connector
says about receipts. Every person, expense and receipt here is made up."""

import io
import logging
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from PIL import Image, ImageChops

from travel import mcp, receipt_links, receipts
from travel.models import Expense, ExpenseReceipt, Profile, ReceiptUpload

from . import pages
from .factories import share
from .test_work import PDF, WorkBase, b64, picture

TO = reverse("travel:receipt_upload")
ABOUT = reverse("travel:receipt_upload_about")


def photo_with_a_place() -> bytes:
    """A JPEG that says where it was taken."""
    image = Image.new("RGB", (40, 30), "white")
    exif = Image.Exif()
    exif[0x010F] = "Made-up camera"
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", (13.0, 45.0, 0.0)
    out = io.BytesIO()
    image.save(out, "JPEG", exif=exif)
    return out.getvalue()


class Base(WorkBase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.lunch = self.expense(self.alex, description="Lunch at the market", actual=12)
        self.web = Client()  # nobody is signed in at the link

    def link(self, user=None, expense=None):
        return self.call(
            user or self.alex, "get_receipt_upload_link", expense_id=expense or self.lunch["id"]
        )

    def send(self, token, data=PDF, name="till.pdf", **more):
        file = SimpleUploadedFile(name, data)
        return self.web.post(TO, {"token": token, "file": file, **more})

    def receipts(self, expense=None):
        return ExpenseReceipt.objects.filter(expense_id=expense or self.lunch["id"])


class LinkTests(Base):
    def test_the_original_file_goes_on_and_the_link_is_used_up(self):
        out = self.link()
        self.assertTrue(out["upload_to"].endswith(TO))
        self.assertIn(f"-F token={out['token']} -F file=@", out["command"])
        self.assertTrue(out["page_for_the_user"].endswith("#" + out["token"]))
        # Only its hash is kept.
        row = ReceiptUpload.objects.get()
        self.assertNotIn(out["token"], str(vars(row)))
        self.assertEqual(len(row.token_hash), 64)
        got = self.send(out["token"], photo_with_a_place(), "IMG_0001.jpg")
        self.assertEqual(got.status_code, 201, got.content)
        self.assertEqual(got.json()["attached"]["name"], "IMG_0001.jpg")
        self.assertEqual(got["X-Robots-Tag"], "noindex, nofollow, noarchive")
        # Where it was taken is gone.
        with self.receipts().get().file.open("rb") as f, Image.open(f) as kept:
            self.assertEqual(dict(kept.getexif()), {})
            self.assertEqual(dict(kept.getexif().get_ifd(0x8825)), {})
        # It shows on the expense.
        item = self.call(self.alex, "get_item", kind="expense", id=self.lunch["id"])
        self.assertEqual([r["name"] for r in item["receipts"]], ["IMG_0001.jpg"])
        # Once only.
        again = self.send(out["token"])
        self.assertEqual(again.status_code, 404)
        self.assertIn("doesn't work any more", again.json()["error"])
        self.assertEqual(self.receipts().count(), 1)

    def test_the_key_can_come_in_a_header(self):
        out = self.link()
        file = SimpleUploadedFile("till.pdf", PDF)
        got = self.web.post(TO, {"file": file}, headers={"Authorization": f"Bearer {out['token']}"})
        self.assertEqual(got.status_code, 201)

    def test_a_link_that_ran_out_or_is_made_up_is_refused(self):
        out = self.link()
        ReceiptUpload.objects.update(expires=timezone.now() - timedelta(seconds=1))
        for token in (out["token"], "made-up", ""):
            got = self.send(token)
            self.assertEqual(got.status_code, 404, token)
            self.assertEqual(self.web.post(ABOUT, {"token": token}).status_code, 404)
        self.assertEqual(self.receipts().count(), 0)

    def test_a_link_is_for_its_own_expense_and_person_only(self):
        other = self.expense(self.alex, description="Taxi", actual=30)
        out = self.link()
        # Naming another expense beside the key changes nothing.
        got = self.send(out["token"], expense_id=other["id"], expense=other["id"])
        self.assertEqual(got.status_code, 201)
        self.assertEqual((self.receipts().count(), self.receipts(other["id"]).count()), (1, 0))
        # Nobody gets a link for someone else's expense, a follower with full access included.
        share(self.alex, self.robin, "full")
        reply = self.call(self.robin, "get_receipt_upload_link", expense_id=self.lunch["id"])
        self.assertTrue(self.failed(reply), reply)
        self.assertEqual(ReceiptUpload.objects.count(), 1)
        seen = self.call(self.robin, "get_item", kind="expense", id=self.lunch["id"])
        self.assertTrue(self.failed(seen), seen)
        # An expense that changed hands since: its link is dead.
        out = self.link(expense=other["id"])
        Expense.objects.filter(pk=other["id"]).update(owner=self.robin)
        self.assertEqual(self.send(out["token"]).status_code, 404)

    def test_the_wrong_kind_too_large_and_broken_are_refused_with_the_reason(self):
        out = self.link()
        for data, said in (
            (b"MZ not a receipt", "A receipt can be a PDF, or a JPEG, PNG, WebP or HEIC picture."),
            (picture()[:40], "A receipt can be a PDF, or a JPEG, PNG, WebP or HEIC picture."),
            (b"", "That file is empty."),
            (b"%PDF-" + b"0" * (10 * 1024 * 1024), "That file is over 10 MB. Try a smaller one."),
        ):
            got = self.send(out["token"], data)
            self.assertEqual((got.status_code, got.json()["error"]), (400, said))
        none = self.web.post(TO, {"token": out["token"]})
        self.assertEqual(none.status_code, 400)
        self.assertIn("“file”", none.json()["error"])
        self.assertEqual(self.receipts().count(), 0)
        # A good file still goes on after those.
        self.assertEqual(self.send(out["token"], picture(), "till.png").status_code, 201)

    def test_refused_too_often_and_the_link_stops(self):
        out = self.link()
        for _ in range(receipt_links.REFUSALS):
            self.assertEqual(self.send(out["token"], b"MZ nothing").status_code, 400)
        self.assertEqual(self.send(out["token"]).status_code, 404)

    def test_limits_on_links_and_on_tries(self):
        with mock.patch.object(receipt_links, "LINKS_AN_HOUR", 2):
            self.link(), self.link()
            self.assertTrue(self.failed(self.link()))
        for _ in range(25):
            self.send("made-up")
        self.assertEqual(self.send("made-up").status_code, 429)

    def test_the_key_is_in_no_log(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger("travel").debug("start")
            out = self.link()
            self.send(out["token"])
            self.send(out["token"])
        self.assertNotIn(out["token"], "\n".join(logs.output))


class PageTests(Base):
    def test_the_page_shows_only_what_names_the_expense(self):
        Expense.objects.filter(pk=self.lunch["id"]).update(notes="Secret note", date="2026-03-06")
        out = self.link()
        page = self.web.get(TO)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page["X-Robots-Tag"], "noindex, nofollow, noarchive")
        self.assertEqual(page["Cache-Control"], "no-store")
        self.assertIn("script-src 'self'", page["Content-Security-Policy"])
        text = page.content.decode()
        self.assertIn('name="robots" content="noindex', text)
        for word in ("Lunch", "alex", out["token"]):
            self.assertNotIn(word, text)  # nothing of anyone until the key is sent
        about = self.web.post(ABOUT, {"token": out["token"]})
        self.assertEqual(
            about.json(),
            {"name": "Lunch at the market", "amount": "12.00 EUR", "date": "6 Mar 2026"},
        )
        # Looking doesn't use the link up.
        self.assertEqual(self.send(out["token"]).status_code, 201)
        self.assertEqual(self.web.post(ABOUT, {"token": out["token"]}).status_code, 404)

    def test_in_the_readers_language(self):
        page = self.web.get(TO, headers={"Accept-Language": "es"}).content.decode()
        self.assertNotIn("Add a receipt", page)
        gone = self.web.post(ABOUT, {"token": "x"}, headers={"Accept-Language": "fr"}).json()
        self.assertNotIn("doesn't work", gone["error"])


class SaidInTheToolsTests(Base):
    def test_every_place_an_assistant_reads_says_to_attach_a_shared_receipt(self):
        tools = mcp.TOOLS
        for name in ("add_expense", "add_expense_receipt"):
            said = tools[name].description
            self.assertIn("without asking first", said, name)
            self.assertIn("main one", said, name)
        self.assertIn("receipt goes on its expense, unasked", mcp.INSTRUCTIONS)
        self.assertIn("a ticket goes on its booking", mcp.INSTRUCTIONS)
        self.assertLessEqual(len(mcp.INSTRUCTIONS), mcp.INSTRUCTIONS_LIMIT)
        for name in ("add_expense_receipt", "get_receipt_upload_link"):
            self.assertIn("card number, expiry date or security code", tools[name].description)
        self.assertIn("small pictures only", tools["add_expense_receipt"].description)

    def test_a_new_expense_without_a_receipt_carries_a_hint_for_the_assistant(self):
        reply = self.call(self.alex, "add_expense", description="Coffee", actual=3)
        self.assertEqual(reply["receipts"], "0; attach one if the user shared a photo or PDF")
        # Not on a change, a budget line or a preview.
        changed = self.call(self.alex, "add_expense", id=reply["id"], actual=4)
        self.assertNotIn("receipts", changed)
        planned = self.call(self.alex, "add_expense", description="Flights", planned=300)
        self.assertNotIn("receipts", planned)
        dry = self.call(self.alex, "add_expense", description="Tea", actual=2, dry_run=True)
        self.assertNotIn("receipts", dry)


def till_photo(faint=False, sideways=False) -> bytes:
    """A made-up phone photo of a receipt on a table: colour, uneven light,
    and print that is dark or (a thermal receipt) faint. `sideways` is how a
    phone stores a photo taken upright: turned, with a note of which way up."""
    from PIL import ImageDraw

    table, paper_colour = (120, 96, 70), (214, 212, 208) if faint else (226, 222, 214)
    photo = Image.new("RGB", (900, 1500), table)
    paper = Image.new("RGB", (600, 1200), paper_colour)
    draw = ImageDraw.Draw(paper)
    ink = (168, 166, 170) if faint else (40, 40, 45)
    for row in range(8):  # lines of print: bars the width of a line of text
        draw.rectangle((60, 80 + row * 90, 540, 92 + row * 90), fill=ink)
    photo.paste(paper, (150, 150))
    shade = Image.linear_gradient("L").resize((900, 1500)).point(lambda v: 150 + v * 105 // 255)
    photo = Image.composite(photo, Image.new("RGB", photo.size, "black"), shade)
    out = io.BytesIO()
    if sideways:
        exif = Image.Exif()
        exif[0x0112] = 6  # "turn me a quarter clockwise to see me upright"
        photo.rotate(90, expand=True).save(out, "JPEG", quality=90, exif=exif)
    else:
        photo.save(out, "JPEG", quality=90)
    return out.getvalue()


class ScanTests(Base):
    """Someone who chose scans gets a small black-and-white copy, on every way in."""

    def scans(self, user=None):
        Profile.objects.filter(user=user or self.alex).update(receipt_images="scan")

    def kept(self, expense=None):
        with self.receipts(expense).last().file.open("rb") as f:
            image = Image.open(f)
            image.load()
        return image

    def ways_in(self):
        """Each way a picture arrives, as (name, function that sends one)."""

        def connector(data):
            out = self.call(
                self.alex,
                "add_expense_receipt",
                expense_id=self.lunch["id"],
                content_base64=b64(data),
            )
            self.assertFalse(self.failed(out), out)
            return out

        def link(data):
            self.assertEqual(self.send(self.link()["token"], data, "till.jpg").status_code, 201)

        def website(data):
            self.client.force_login(self.alex)
            code = Expense.objects.get(pk=self.lunch["id"]).code
            file = SimpleUploadedFile("till.jpg", data)
            self.client.post(reverse("travel:expense_receipts", args=[code]), {"receipts": file})

        return (("connector", connector), ("link", link), ("website", website))

    def test_both_values_on_each_way_in(self):
        for name, send in self.ways_in():
            with self.subTest(name):
                Profile.objects.filter(user=self.alex).update(receipt_images="photo")
                send(till_photo())
                photo = self.kept()
                self.assertEqual((photo.mode, photo.size), ("RGB", (900, 1500)))
                self.scans()
                send(till_photo())
                scan = self.kept()
                self.assertEqual((scan.mode, scan.size), ("L", (600, 1000)))
                self.assertLess(self.receipts().last().size, self.receipts().first().size / 2)

    def test_the_connector_says_how_it_was_kept(self):
        self.scans()
        _name, connector = self.ways_in()[0]
        self.assertIn("black-and-white scan", connector(till_photo())["note"])
        self.assertNotIn("scan", connector(PDF)["note"])

    def test_a_sideways_phone_photo_comes_out_upright(self):
        self.scans()
        self.send(self.link()["token"], till_photo(sideways=True), "IMG_0002.jpg")
        scan = self.kept()
        self.assertEqual(scan.size, (600, 1000))  # taller than wide, as the receipt is
        self.assertEqual(dict(scan.getexif()), {})
        # The lines of print run across: one row of the picture is paper or print, not both.
        line, gap = scan.getpixel((300, 158)), scan.getpixel((300, 190))
        self.assertLess(line, 60)
        self.assertGreater(gap, 230)

    def test_a_faint_thermal_receipt_is_readable_and_the_light_evened_out(self):
        self.scans()
        self.send(self.link()["token"], till_photo(faint=True), "till.jpg")
        scan = self.kept()
        for row in (0, 7):  # the first line and the last, in different light
            y = round((150 + 86 + row * 90) / 1.5)
            self.assertLess(scan.getpixel((300, y)), 70, row)  # print: dark
            self.assertGreater(scan.getpixel((300, y + 25)), 235, row)  # paper: white

    def test_a_pdf_stays_as_it_is(self):
        self.scans()
        self.send(self.link()["token"], PDF, "till.pdf")
        with self.receipts().get().file.open("rb") as f:
            self.assertEqual(f.read(), PDF)

    def test_a_small_scan_is_not_made_worse_by_going_through_again(self):
        self.scans()
        self.send(self.link()["token"], till_photo(faint=True), "till.jpg")
        first = self.kept()
        with self.receipts().get().file.open("rb") as f:
            again = f.read()
        other = self.expense(self.alex, description="Taxi", actual=30)
        self.send(self.link(expense=other["id"])["token"], again, "till.jpg")
        second = self.kept(other["id"])
        self.assertEqual(second.size, first.size)
        worst = max(ImageChops.difference(first, second).getdata())
        self.assertLess(worst, 40)  # saved once more as a JPEG, and nothing else done to it

    def test_one_persons_setting_is_not_anothers(self):
        self.scans(self.robin)
        self.send(self.link()["token"], till_photo(), "till.jpg")
        self.assertEqual(self.kept().mode, "RGB")
        theirs = self.expense(self.robin, description="Snack", actual=4)
        token = self.link(self.robin, theirs["id"])["token"]
        self.send(token, till_photo(), "till.jpg")
        self.assertEqual(self.kept(theirs["id"]).mode, "L")

    def test_receipts_already_there_are_left_alone(self):
        self.send(self.link()["token"], till_photo(), "till.jpg")
        before = receipts.read(self.receipts().get())
        self.scans()
        self.assertEqual(receipts.read(self.receipts().get()), before)

    def test_the_setting_on_the_website_and_in_the_connector(self):
        seen = self.call(self.alex, "get_settings")
        [row] = [s for s in seen["settings"] if s["setting"] == "receipt_images"]
        self.assertEqual((row["value"], list(row["one_of"])), ("photo", ["photo", "scan"]))
        out = self.call(self.alex, "update_settings", settings={"receipt_images": "scan"})
        self.assertFalse(self.failed(out), out)
        self.assertEqual(Profile.objects.get(user=self.alex).receipt_images, "scan")
        bad = self.call(self.alex, "update_settings", settings={"receipt_images": "tiny"})
        self.assertTrue(self.failed(bad), bad)
        self.client.force_login(self.alex)
        form = pages.props(self.client, reverse("travel:profile"))["form"]
        field = form["fields"]["receipt_images"]
        self.assertEqual(field["value"], "scan")
        data = {name: f["value"] for name, f in form["fields"].items()}
        self.client.post(reverse("travel:profile"), {**data, "receipt_images": "photo"})
        self.assertEqual(Profile.objects.get(user=self.alex).receipt_images, "photo")
        # A form sent without it (an older page) changes nothing.
        data.pop("receipt_images")
        Profile.objects.filter(user=self.alex).update(receipt_images="scan")
        self.client.post(reverse("travel:profile"), data)
        self.assertEqual(Profile.objects.get(user=self.alex).receipt_images, "scan")
        for name in ("add_expense_receipt", "get_receipt_upload_link"):
            self.assertIn("receipt_images", mcp.TOOLS[name].description)

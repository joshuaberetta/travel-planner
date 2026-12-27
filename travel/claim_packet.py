"""The packet: one PDF to send the insurer. A cover page, a numbered index,
the payments with totals per currency, then every original.

An original is never cropped, redrawn or altered. A PDF's pages are copied
as they are; a picture is placed whole on a page of its own. The cover says
it is the claimant's own summary and not an invoice. Vagemo never sends the
packet: the user does."""

import io
import logging
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.utils import translation
from django.utils.translation import gettext as _

from . import claim_templates, claims, vault
from .models_claims import Claim, ClaimFile

log = logging.getLogger(__name__)

LIMITS = (10, 20, 25)  # MB an email will usually carry
MB = 1024 * 1024


@dataclass
class Entry:
    number: int
    file: ClaimFile
    what: str  # "Clinic A: Medical report"
    pages: bytes | None = None  # as a PDF, or None when it can't go in
    why: str = ""


def _heic():
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
        return True
    except ImportError:
        return False


def _picture_page(data: bytes, media_type: str) -> bytes:
    """A picture, whole, on one page. A JPEG goes in as the very bytes it
    came as; other kinds are stored without loss."""
    from PIL import Image
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    if media_type == "image/heic" and not _heic():
        raise ValueError("heic")
    if media_type == "image/jpeg":
        source = ImageReader(io.BytesIO(data))
    else:
        with Image.open(io.BytesIO(data)) as opened:
            opened.load()
            source = ImageReader(opened.convert("RGB"))
    width, height = source.getSize()
    page_w, page_h = A4 if height >= width else (A4[1], A4[0])
    margin = 24
    scale = min((page_w - 2 * margin) / width, (page_h - 2 * margin) / height)
    out = io.BytesIO()
    sheet = canvas.Canvas(out, pagesize=(page_w, page_h))
    sheet.drawImage(
        source,
        (page_w - width * scale) / 2,
        (page_h - height * scale) / 2,
        width * scale,
        height * scale,
        preserveAspectRatio=True,
    )
    sheet.save()
    return out.getvalue()


def _as_pages(stored: ClaimFile) -> tuple[bytes | None, str]:
    from pypdf import PdfReader

    try:
        data = claims.read_file(stored)
    except (vault.Unreadable, FileNotFoundError):
        log.error("claim file %s could not be read for the packet", stored.pk)
        return None, _("could not be read")
    if stored.media_type == "application/pdf":
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted or not len(reader.pages):
                return None, _("locked with a password: send it separately")
        except Exception:  # noqa: BLE001 - whatever is wrong with it, it goes separately
            return None, _("could not be opened: send it separately")
        return data, ""
    try:
        return _picture_page(data, stored.media_type), ""
    except Exception:  # noqa: BLE001 - a picture that won't open goes separately
        return None, _("this kind of picture can't go in a PDF here: send it separately")


def entries(claim: Claim, only=None) -> list[Entry]:
    """The claim's documents in order: by visit, then payment, then the rest."""
    template = claim_templates.get(claim.template)
    visits = {v.pk: v for v in claim.visits.all()}
    wanted = None if only is None else {int(pk) for pk in only}
    rank = {document["kind"]: n for n, document in enumerate(template["documents"])}
    items = sorted(
        claim.items.filter(skipped=False).prefetch_related("files"),
        key=lambda i: (
            visits[i.visit_id].date.toordinal() if i.visit_id in visits else 10**7,
            i.visit_id or 0,
            i.payment_id or 0,
            rank.get(i.kind, len(rank)),
            i.pk,
        ),
    )
    out = []
    for item in items:
        if wanted is not None and item.pk not in wanted:
            continue
        document = claim_templates.document(template, item.kind)
        label = str(document["label"]) if document else item.label
        visit = visits.get(item.visit_id)
        what = f"{visit.provider}: {label}" if visit else label
        for stored in item.files.all():
            pages, why = _as_pages(stored)
            out.append(Entry(len(out) + 1, stored, what, pages, why))
    return out


def _cover(user, claim: Claim, listed: list[Entry], part: int, parts: int) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    def en(words):  # the cover is always in English, as insurers read it
        return words

    styles = getSampleStyleSheet()
    normal, small = styles["BodyText"], styles["Italic"]

    def text(value) -> str:
        return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    story = [Paragraph(text(en("Claim summary")), styles["Title"])]
    story.append(
        Paragraph(
            text(
                en(
                    "Prepared by the claimant. This page is a summary and not an invoice: "
                    "the original documents follow, unaltered."
                )
            ),
            small,
        )
    )
    story.append(Spacer(1, 10))
    name = user.get_full_name() or user.username
    facts = [(en("Claimant"), name)]
    policy = claim.policy
    if policy:
        facts.append((en("Insurer"), " ".join(filter(None, [policy.insurer, policy.plan]))))
        if policy.number:
            facts.append((en("Policy number"), policy.number))
    if claim.reference:
        facts.append((en("Claim reference"), claim.reference))
    if claim.country:
        facts.append((en("Country"), claim.country))
    if parts > 1:
        facts.append((en("Part"), en("%(part)s of %(parts)s") % {"part": part, "parts": parts}))
    for label, value in facts:
        story.append(Paragraph(f"<b>{text(label)}:</b> {text(value)}", normal))
    story.append(Spacer(1, 12))

    grid = TableStyle(
        [
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]
    )
    if part == 1:
        rows = [[en("Date"), en("Provider"), en("Paid on"), en("Amount")]]
        totals = defaultdict(Decimal)
        for visit in claim.visits.prefetch_related("payments"):
            for payment in visit.payments.all():
                totals[payment.currency] += payment.amount
                rows.append(
                    [
                        visit.date.isoformat(),
                        Paragraph(text(visit.provider), normal),
                        payment.paid_on.isoformat(),
                        f"{payment.amount:.2f} {payment.currency}",
                    ]
                )
        for currency, amount in sorted(totals.items()):
            rows.append(["", "", en("Total"), f"{amount:.2f} {currency}"])
        if len(rows) > 1:
            story.append(Paragraph(text(en("Payments")), styles["Heading2"]))
            table = Table(rows, colWidths=[70, 250, 70, 100], repeatRows=1)
            table.setStyle(grid)
            story.append(table)
            story.append(Spacer(1, 12))
    story.append(Paragraph(text(en("Documents in this file")), styles["Heading2"]))
    rows = [["#", en("Document"), en("File")]]
    for entry in listed:
        note = f" ({entry.why})" if entry.why else ""
        rows.append(
            [
                str(entry.number),
                Paragraph(text(entry.what), normal),
                Paragraph(text(entry.file.name + note), normal),
            ]
        )
    table = Table(rows, colWidths=[30, 230, 230], repeatRows=1)
    table.setStyle(grid)
    story.append(table)
    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=A4, title="Claim summary", author=name).build(story)
    return out.getvalue()


def _join(cover: bytes, listed: list[Entry]) -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.append(io.BytesIO(cover))
    for entry in listed:
        if entry.pages:
            writer.append(io.BytesIO(entry.pages), import_outline=False)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _groups(found: list[Entry], limit_mb: int | None) -> list[list[Entry]]:
    """Whole documents per part, each part under the limit where it can be."""
    if not limit_mb:
        return [found]
    room = limit_mb * MB - 200_000  # the cover and the joins
    groups, size = [[]], 0
    for entry in found:
        weight = len(entry.pages or b"")
        if groups[-1] and size + weight > room:
            groups.append([])
            size = 0
        groups[-1].append(entry)
        size += weight
    return groups


def build(user, claim: Claim, only=None, limit_mb: int | None = None) -> list[bytes]:
    """The packet, as one PDF or as several that each fit an email. Written
    in English, as insurers read it."""
    with translation.override("en"):
        found = entries(claim, only)
        groups = _groups(found, limit_mb)
        return [
            _join(_cover(user, claim, group, number, len(groups)), group)
            for number, group in enumerate(groups, 1)
        ]


def originals(user, claim: Claim, only=None) -> bytes:
    """The originals alone, as a zip, numbered as in the packet's index."""
    out = io.BytesIO()
    extensions = dict(claims.KINDS)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for entry in entries(claim, only):
            try:
                data = claims.read_file(entry.file)
            except (vault.Unreadable, FileNotFoundError):
                continue
            name = entry.file.name
            base = name.rsplit(".", 1)[0] if "." in name else name
            ext = extensions.get(entry.file.media_type, "")
            archive.writestr(f"{entry.number:02d} {base}{ext}", data)
    return out.getvalue()

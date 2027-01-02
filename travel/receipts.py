"""Receipts on your own expenses: photos and PDFs, for the owner alone.

A photo is decoded and saved again as a JPEG, which drops anything that
isn't the picture (where it was taken, the camera) and anything posing as
one. Someone who chose scans in their settings gets a small black-and-white
copy instead, and the photo is not kept. A PDF is kept as it is and only
ever sent back as a download.
"""

import io

from django.core.files.base import ContentFile
from django.utils.translation import gettext as _

from . import stored
from .models import Expense, ExpenseReceipt
from .services import NotFound, ServiceError

MAX_RECEIPTS = 6
MAX_BYTES = 10 * 1024 * 1024
MAX_SIDE = 2000
MAX_PIXELS = 40_000_000  # a phone photo is 12 to 50 million; beyond this is refused unread
PICTURES = ("JPEG", "PNG", "WEBP", "MPO", "HEIF")
SCAN_WIDTH = 600  # small, with a till receipt's smallest print still readable
SCAN_HEIGHT = 3000  # a long receipt keeps its width
PAPER, INK = 235, 215  # of 255: lighter than this is paper; ink is at least this dark


class ReceiptError(ServiceError):
    pass


def _expense(user, expense) -> Expense:
    if expense.owner_id != user.pk:
        raise NotFound(_("No such expense."))
    return expense


def kept_as(user) -> str:
    """How this person's pictures of receipts are kept: "photo" or "scan"."""
    from .models import Profile

    rows = Profile.objects.filter(user=user).values_list("receipt_images", flat=True)
    return rows.first() or "photo"


def _is_grey(picture) -> bool:
    """No colour to speak of: a scan already, or a photo of one."""
    small = picture.resize((32, 32)).convert("HSV")
    return max(small.getchannel("S").getdata()) < 40


def _percentile(histogram, share: float) -> int:
    most, seen = sum(histogram) * share, 0
    for value, count in enumerate(histogram):
        seen += count
        if seen >= most:
            return value
    return 255


def scan(picture):
    """A small black-and-white copy of a photo of a receipt: the light evened
    out, the paper white and the print dark. One that is a small scan already
    comes back as it is, so that it never gets worse by being sent again."""
    from PIL import Image, ImageFilter, ImageMath

    if picture.width <= SCAN_WIDTH and _is_grey(picture):
        return picture.convert("L")
    grey = picture.convert("L")
    grey.thumbnail((SCAN_WIDTH * 2, SCAN_HEIGHT * 2))  # room to work in, then halved
    # The paper's own brightness at each spot: print is thin, so the brightest
    # of a neighbourhood, taken back to its edges, is the page without it.
    span = min(max(grey.width // 60, 3) | 1, 15)
    paper = grey.filter(ImageFilter.MaxFilter(span)).filter(ImageFilter.MinFilter(span))
    paper = paper.filter(ImageFilter.GaussianBlur(1))
    flat = ImageMath.lambda_eval(
        lambda a: a["convert"](
            a["min"](a["float"](a["im"]) * 255 / a["max"](a["float"](a["paper"]), 1), 255), "L"
        ),
        im=grey,
        paper=paper,
    )
    if flat.width > SCAN_WIDTH or flat.height > SCAN_HEIGHT:
        flat.thumbnail((SCAN_WIDTH, SCAN_HEIGHT), Image.Resampling.LANCZOS)
    # Faint print (a thermal receipt) is stretched to dark, going by the lit
    # part of the picture: the page, not the table around it. A blank page is
    # left alone.
    lit = _percentile(paper.histogram(), 0.9) // 2
    page = paper.resize(flat.size).point(lambda v: 255 if v >= lit else 0)
    darkest = _percentile(flat.histogram(page), 0.003)
    if darkest < INK:
        flat = flat.point(
            [max(0, min(255, round((v - darkest) * 255 / (PAPER - darkest)))) for v in range(256)]
        )
    return flat


def add(user, expense, name: str, data: bytes, as_it_is: bool = False) -> ExpenseReceipt:
    """Attach a photo or a PDF to one of the user's own expenses. A picture
    is kept the way the user's settings say, unless it is one they already
    had (`as_it_is`): a receipt that moves from a pot."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    _expense(user, expense)
    if expense.receipts.count() >= MAX_RECEIPTS:
        raise ReceiptError(
            _("An expense can have %(max)s receipts at most.") % {"max": MAX_RECEIPTS}
        )
    if not data:
        raise ReceiptError(_("That file is empty."))
    if len(data) > MAX_BYTES:
        raise ReceiptError(_("That file is over 10 MB. Try a smaller one."))
    name = (str(name or "").strip() or "receipt")[-200:]
    if data.startswith(b"%PDF-"):
        ext, body = ".pdf", data
        if not name.lower().endswith(".pdf"):
            name = f"{name}.pdf"[-200:]
    else:
        stored.heic()
        try:
            with Image.open(io.BytesIO(data)) as opened:
                if opened.format not in PICTURES:
                    raise ReceiptError(
                        _("A receipt can be a PDF, or a JPEG, PNG, WebP or HEIC picture.")
                    )
                if opened.width * opened.height > MAX_PIXELS:
                    # A small file can unpack to gigabytes: refused before it is decoded.
                    raise ReceiptError(_("That picture is too large. Try a smaller one."))
                picture = ImageOps.exif_transpose(opened).convert("RGB")
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
            raise ReceiptError(
                _("A receipt can be a PDF, or a JPEG, PNG, WebP or HEIC picture.")
            ) from None
        out = io.BytesIO()
        if not as_it_is and kept_as(user) == "scan":
            scan(picture).save(out, "JPEG", quality=70, optimize=True)
        else:
            picture.thumbnail((MAX_SIDE, MAX_SIDE))
            picture.save(out, "JPEG", quality=82, optimize=True)
        ext, body = ".jpg", out.getvalue()
        name = (name.rsplit(".", 1)[0] if "." in name else name) + ".jpg"
    receipt = ExpenseReceipt(expense=expense, name=name, size=len(body))
    receipt.file.save(f"receipt{ext}", ContentFile(body), save=True)
    return receipt


def get(user, pk) -> ExpenseReceipt:
    try:
        return ExpenseReceipt.objects.select_related("expense").get(pk=int(pk), expense__owner=user)
    except (ExpenseReceipt.DoesNotExist, TypeError, ValueError):
        raise NotFound(_("No such receipt.")) from None


def remove(user, pk) -> str:
    receipt = get(user, pk)
    name = receipt.name
    receipt.delete()  # the file goes with it (see signals)
    return name


def media_type(receipt) -> str:
    return "application/pdf" if receipt.file.name.lower().endswith(".pdf") else "image/jpeg"


def shown(receipt, address: str) -> dict:
    """A receipt as a page shows it. A picture's size is read from the start of
    its file, to keep its room on the page; 0 when the file isn't there."""
    from PIL import Image

    row = {"url": address, "name": receipt.name, "pdf": True}
    if media_type(receipt) != "image/jpeg":
        return row
    try:
        with receipt.file.open("rb") as f, Image.open(f) as picture:
            width, height = picture.size
    except (OSError, ValueError):
        width = height = 0
    return row | {"pdf": False, "width": width, "height": height}


def read(receipt) -> bytes:
    with receipt.file.open("rb") as f:
        return f.read()

"""Files people give the app: what one really is, taken clean of where and
with what a picture was taken, and sent back to its owner.

`as_sent` keeps the picture itself as it came. A ticket's code must still
scan, so nothing is drawn again where that can be helped: a JPEG or a WebP
loses only the parts around its picture, a PNG is saved without loss. A
photo in a format browsers can't show (HEIC) becomes a JPEG in full size.
"""

import io

from django.http import FileResponse, Http404
from django.utils.translation import gettext as _

from .services import ServiceError

MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 40_000_000  # a phone photo is 12 to 50 million; beyond this is refused unread
PICTURES = ("JPEG", "PNG", "WEBP", "MPO", "HEIF")
TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


class FileError(ServiceError):
    pass


def refused() -> str:
    return _("A file can be a PDF, or a JPEG, PNG, WebP or HEIC picture.")


def heic() -> bool:
    """Teach Pillow to open an iPhone's own pictures."""
    try:
        import pillow_heif
    except ImportError:
        return False
    pillow_heif.register_heif_opener()
    return True


def sized(data: bytes) -> None:
    if not data:
        raise FileError(_("That file is empty."))
    if len(data) > MAX_BYTES:
        raise FileError(_("That file is over 10 MB. Try a smaller one."))


def _jpeg(data: bytes, turned: int) -> bytes:
    """A JPEG without what was written beside the picture (place, camera,
    thumbnail, comments) and without anything after its end. Which way up it
    goes is kept. Empty when its parts can't be told apart."""
    from PIL import Image

    out, at = bytearray(b"\xff\xd8"), 2
    if turned != 1:
        exif = Image.Exif()
        exif[0x0112] = turned
        body = exif.tobytes()
        out += b"\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            return b""
        mark = data[at + 1]
        if mark == 0xFF:  # filling
            at += 1
            continue
        if mark == 0xD9:
            break
        size = int.from_bytes(data[at + 2 : at + 4], "big")
        if size < 2 or at + 2 + size > len(data):
            return b""
        part = data[at : at + 2 + size]
        at += 2 + size
        # Kept: the JFIF head, colour profiles and Adobe's colour mark.
        told = 0xE0 <= mark <= 0xEF or mark == 0xFE
        keep = (
            mark in (0xE0, 0xEE) or mark == 0xE2 and part[4:].startswith(b"ICC_PROFILE") or not told
        )
        if keep:
            out += part
        if mark == 0xDA:  # the picture itself, to the next marker
            start = at
            while True:
                at = data.find(b"\xff", at)
                if at < 0 or at + 1 >= len(data):
                    at = len(data)
                    break
                if data[at + 1] == 0 or 0xD0 <= data[at + 1] <= 0xD7:
                    at += 2
                    continue
                break
            out += data[start:at]
    return bytes(out + b"\xff\xd9")


def _webp(data: bytes) -> bytes:
    """A WebP without its EXIF and XMP parts."""
    parts, at = bytearray(), 12
    while at + 8 <= len(data):
        name, size = data[at : at + 4], int.from_bytes(data[at + 4 : at + 8], "little")
        end = at + 8 + size + (size & 1)
        part = data[at:end]
        at = end
        if name in (b"EXIF", b"XMP "):
            continue
        if name == b"VP8X" and len(part) >= 9:
            part = part[:8] + bytes([part[8] & ~0b1100]) + part[9:]
        parts += part
    return b"RIFF" + (len(parts) + 4).to_bytes(4, "little") + b"WEBP" + bytes(parts)


def as_sent(name: str, data: bytes) -> tuple[str, str, bytes]:
    """(ending, name, bytes) to keep of a file, whatever its name says it is.
    Raises FileError with what to tell the person when it can't be kept."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    sized(data)
    name = " ".join(str(name or "").split()).replace("/", "-").replace("\\", "-") or "file"
    stem = name.rsplit(".", 1)[0] if "." in name[1:] else name
    if data.startswith(b"%PDF-"):
        return ".pdf", f"{stem[-190:]}.pdf", data
    heic()
    try:
        with Image.open(io.BytesIO(data)) as picture:
            kind = picture.format
            if kind not in PICTURES:
                raise FileError(refused())
            if picture.width * picture.height > MAX_PIXELS:
                # A small file can unpack to gigabytes: refused before it is decoded.
                raise FileError(_("That picture is too large. Try a smaller one."))
            turned = picture.getexif().get(0x0112, 1)
            picture.load()
            body = b""
            if kind == "JPEG":
                body, ending = _jpeg(data, turned if turned in range(2, 9) else 1), ".jpg"
            elif kind == "WEBP" and turned == 1:
                body, ending = _webp(data), ".webp"
            if not body:
                out = io.BytesIO()
                picture = ImageOps.exif_transpose(picture)
                picture.info = {}
                if kind == "PNG":
                    ending = ".png"
                    picture.save(out, "PNG", exif=b"")
                else:
                    ending = ".jpg"
                    picture.convert("RGB").save(out, "JPEG", quality=95, exif=b"")
                body = out.getvalue()
        if kind in ("JPEG", "WEBP"):
            with Image.open(io.BytesIO(body)) as again:
                again.load()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise FileError(refused()) from None
    return ending, f"{stem[-190:]}{ending}", body


def media_type(file) -> str:
    return TYPES.get("." + file.name.rsplit(".", 1)[-1].lower(), "application/octet-stream")


def size_of(file) -> dict:
    """A picture's size in pixels as it is shown, read from the start of its
    file to keep its room on the page; 0 when the file isn't there."""
    from PIL import Image

    try:
        with file.open("rb") as f, Image.open(f) as picture:
            width, height = picture.size
            if picture.getexif().get(0x0112, 1) in (5, 6, 7, 8):
                width, height = height, width
    except (OSError, ValueError):
        width = height = 0
    return {"width": width, "height": height}


def shown(file, name: str, address: str) -> dict:
    """A file as a page shows it."""
    row = {"url": address, "name": name, "pdf": media_type(file) == "application/pdf"}
    return row if row["pdf"] else row | size_of(file)


def response(file, name: str, download: bool = False) -> FileResponse:
    """The file itself. Whoever calls this has checked that it is its owner."""
    kind = media_type(file)
    try:
        out = FileResponse(
            file.open("rb"), content_type=kind, as_attachment=download, filename=name
        )
    except FileNotFoundError as exc:
        raise Http404 from exc
    out["Cache-Control"] = "private, no-store"
    out["X-Content-Type-Options"] = "nosniff"
    # A browser's own PDF reader opens nothing in a sandbox.
    out["Content-Security-Policy"] = "default-src 'none'" + (
        "; style-src 'unsafe-inline'" if kind == "application/pdf" else "; sandbox"
    )
    return out

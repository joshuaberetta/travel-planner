"""Claim files at rest: encrypted before they are written, so the disk and
its backups hold nothing readable. The key is CLAIMS_FILE_KEY when set (a
Fernet key), otherwise one derived from the site's secret key."""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


class Unreadable(Exception):
    """The file was written with another key, or is damaged."""


def _fernet() -> Fernet:
    given = getattr(settings, "CLAIMS_FILE_KEY", "") or ""
    if given:
        return Fernet(given.encode())
    digest = hashlib.sha256(b"vagemo-claim-files:" + settings.SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def seal(data: bytes) -> bytes:
    return _fernet().encrypt(data)


def unseal(sealed: bytes) -> bytes:
    try:
        return _fernet().decrypt(sealed)
    except (InvalidToken, ValueError) as exc:
        raise Unreadable from exc

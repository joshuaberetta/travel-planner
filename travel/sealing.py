"""Text that is sealed before it reaches the database, so a copy of it (a
backup, a dump) holds nothing readable. The key is PRIVATE_MONEY_KEY and nothing
else: with none, or one that is no key, whatever needs it is off. There is no
falling back to another secret, and nothing is ever stored unsealed instead.

Whatever uses this keeps a mark, sealed with the key of the time, from the
first thing it saves. With a different key the mark can't be read, and then
nothing is shown and nothing is saved: never two keys in one table.

It protects what is stored. Whoever controls the running server has the key.
"""

import json
from decimal import Decimal

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import models

from .services import ServiceError

MARK = "sealed with this key"


class CannotOpen(ServiceError):
    """Sealed with another key, or damaged."""

    def __init__(self, message="This can't be read with the server's present key."):
        super().__init__(message)


def _fernet() -> Fernet | None:
    given = getattr(settings, "PRIVATE_MONEY_KEY", "") or ""
    try:
        return Fernet(given.encode()) if given else None
    except ValueError:
        return None


def is_on() -> bool:
    return _fernet() is not None


def seal(text: str) -> str:
    fernet = _fernet()
    if fernet is None:
        raise CannotOpen("There is no key to seal this with.")
    return fernet.encrypt(text.encode()).decode()


def unseal(token: str) -> str:
    fernet = _fernet()
    if fernet is None:
        raise CannotOpen
    try:
        return fernet.decrypt(token.encode()).decode()
    except InvalidToken:
        raise CannotOpen from None


def fits(mark) -> bool:
    """Whether what is stored was sealed with the key the server has now.
    `mark` is the model that holds the mark, in its one row."""
    held = mark.objects.filter(pk=1).values_list("sealed", flat=True).first()
    if held is None:
        return is_on()
    try:
        return unseal(held) == MARK
    except CannotOpen:
        return False


def leave_mark(mark) -> None:
    """Call before anything is sealed: leaves the mark, or refuses."""
    if not is_on():
        raise CannotOpen("There is no key to seal this with.")
    mark.objects.get_or_create(pk=1, defaults={"sealed": seal(MARK)})
    if not fits(mark):
        raise CannotOpen


class SealedText(models.TextField):
    """Text that is only ever sealed in the database. It can't be searched or
    sorted there: that is done in Python, on a few dozen rows."""

    def _open(self, text: str):
        return text

    def from_db_value(self, value, expression, connection):
        return None if value is None else self._open(unseal(value))

    def get_prep_value(self, value):
        return None if value is None else seal(str(value))

    def value_from_object(self, obj):
        # What `manage.py dumpdata` writes: sealed there too.
        return self.get_prep_value(super().value_from_object(obj))

    def to_python(self, value):
        if isinstance(value, str) and value.startswith("gAAAA"):
            try:
                return self._open(unseal(value))  # `loaddata`
            except CannotOpen:
                pass
        return value


class SealedAmount(SealedText):
    def _open(self, text: str) -> Decimal:
        return Decimal(text)


class SealedData(SealedText):
    """A small record, sealed whole: not even which fields it has shows."""

    def _open(self, text: str) -> dict:
        return json.loads(text)

    def get_prep_value(self, value):
        return None if value is None else seal(json.dumps(value))

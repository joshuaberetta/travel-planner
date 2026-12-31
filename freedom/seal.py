"""Names, notes and amounts are sealed (travel/sealing.py). Without a key that
opens what is stored the feature is off, or shows and saves nothing: no zeros
in place of figures."""

from travel import sealing
from travel.sealing import (  # noqa: F401
    CannotOpen,
    SealedAmount,
    SealedText,
    is_on,
    seal,
    unseal,
)


def key_fits() -> bool:
    from .models import KeyMark

    return sealing.fits(KeyMark)


def before_saving() -> None:
    from .models import KeyMark

    sealing.leave_mark(KeyMark)

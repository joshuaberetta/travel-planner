"""Short random codes for links: /stays/k3x9qa/ rather than /stays/10/.

Numbers in links give away how many stays there are and invite trying the
next one. Access is still checked on every page; the code only makes links
unguessable and says nothing about the count. Six characters from an alphabet
without look-alikes (no 0/o, 1/l/i) give about 887 million codes.
"""

import secrets

ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"
LENGTH = 6
PATTERN = f"[{ALPHABET}]{{{LENGTH}}}"


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))


def is_code(value) -> bool:
    return isinstance(value, str) and len(value) == LENGTH and all(c in ALPHABET for c in value)


def unused_code(model) -> str:
    while True:
        code = new_code()
        if not model._default_manager.filter(code=code).exists():
            return code


class CodeConverter:
    regex = PATTERN

    def to_python(self, value: str) -> str:
        return value

    def to_url(self, value) -> str:
        return value


class CodeMixin:
    """For models with a `code` field: fill it on first save."""

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = unused_code(type(self))
        super().save(*args, **kwargs)

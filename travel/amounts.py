"""Reading an amount as people type it: the one place that does.

Every form, the connector and the checks that compare amounts read them
here, so "1,200" is twelve hundred wherever it is written. This file imports
nothing from travel, so anything in travel can import it.
"""

import re
from decimal import Decimal

# What people put between thousands, besides , and . (the last is the Arabic sign).
GROUPING = " \u00a0\u202f\u2009'\u2019\u066c"
ARABIC_DIGITS = {0x0660 + i: str(i) for i in range(10)} | {0x06F0 + i: str(i) for i in range(10)}


def read_ratio(value) -> Decimal | None:
    """A rate or a number of hours as typed: "0,85" and "0.85" are the same,
    and three digits after the sign are still decimals. With both signs, or
    one more than once, it is read as an amount is."""
    text = str(value or "").strip().translate(ARABIC_DIGITS).replace("\u066b", ".")
    for sign in GROUPING:
        text = text.replace(sign, "")
    if re.fullmatch(r"\d+([.,]\d+)?", text):
        return Decimal(text.replace(",", "."))
    return read_amount(text)


def read_amount(value) -> Decimal | None:
    """An amount as people type it, in any of the app's languages: "1,500",
    "1.500", "1 500", "1500.50", "1.500,50" and "1,500.50" are all fifteen
    hundred and something. None when it can't be told what was meant.

    With both signs, the last one is the decimal sign. With one sign, three
    digits after it make it a thousands sign and one or two a decimal sign.
    """
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        text = str(value)
        return Decimal(text) if re.fullmatch(r"\d+(\.\d+)?", text) else None
    text = str(value or "").strip().translate(ARABIC_DIGITS)
    for sign in GROUPING:
        text = text.replace(sign, "")
    if "\u066b" in text:
        # The Arabic decimal sign says which part is which.
        whole, _sep, cents = text.partition("\u066b")
        whole = whole.replace(",", "").replace(".", "")
        ok = whole.isdigit() and cents.isdigit() and whole.isascii() and cents.isascii()
        return Decimal(f"{whole}.{cents}") if ok else None
    if not re.fullmatch(r"\d[\d.,]*", text) or text[-1] in ".,":
        return None
    signs = [c for c in text if c in ".,"]
    if not signs:
        return Decimal(text)
    last = signs[-1]
    other = "," if last == "." else "."
    whole, _sep, cents = text.rpartition(last)
    if other in cents:
        return None
    if other in whole or len(signs) > 1:
        # Two kinds of sign, or one kind more than once: thousands, in threes.
        if other in whole:
            groups = whole.split(other)
            if last in whole or len(cents) > 2:
                return None
        else:
            groups, cents = text.split(last), ""
        if not 1 <= len(groups[0]) <= 3 or any(len(g) != 3 for g in groups[1:]):
            return None
        return Decimal("".join(groups) + ("." + cents if cents else ""))
    if len(cents) == 3 and 1 <= len(whole) <= 3 and whole != "0":
        return Decimal(whole + cents)
    if len(cents) <= 2 or whole == "0":
        return Decimal(f"{whole}.{cents}")
    return None

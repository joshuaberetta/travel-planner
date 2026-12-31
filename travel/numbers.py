"""One check for what is shaped like a document number, so that none is stored
by accident: a passport, visa, application, certificate or ID number. Used for
the notes on visas, vaccinations and the last legal day, and a vaccine's name.

Five digits in one word, or six in groups however they are split: by any kind
of space, a dash, a dot, an underscore, a colon, a slash, or a comma with no
space after it. Dates, years, a time of day and a schedule such as "0 7 21 28
days" are not numbers of that kind."""

import re

_SEP = r"(?:,(?!\s)|[\s_:./\-\u2010-\u2015\u2212]){1,3}"
_RUN = re.compile(rf"\d+(?:{_SEP}\d+)+")
_BETWEEN = re.compile(r"\D+")
_WORD = re.compile(r"[^\W_]+")
_BREAK = " , "  # where a date stood: what is on its two sides doesn't join up
# 2026-11-08 and 08/11/2026 or 08.11.26, where the day and the month can be ones.
_DAY = re.compile(
    r"(?<![\d\-./])(?:(?P<y>\d{4})([-./])(?P<m>\d\d?)\2(?P<d>\d\d?)"
    r"|(?P<a>\d\d?)([-./])(?P<b>\d\d?)\6(?:\d{4}|\d\d))(?![\d\-./])"
)
_COMPACT = re.compile(r"(?<!\d)(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?!\d)")
# 2026-11, 2026-27 and 2026-2027.
_YEARS = re.compile(r"(?<![\d\-])(?:19|20)\d\d[-/\u2013](?:(?:19|20)\d\d|\d\d?)(?![\d\-./])")
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
_TIME = re.compile(r"(?<![\d:.])[0-2]?\d:[0-5]\d(?![\d:.])")


def _is_day(found) -> bool:
    if found["y"]:
        return 1 <= int(found["m"]) <= 12 and 1 <= int(found["d"]) <= 31
    a, b = int(found["a"]), int(found["b"])
    return (1 <= a <= 31 and 1 <= b <= 12) or (1 <= a <= 12 and 1 <= b <= 31)


def _schedule(run: str, groups: list[str]) -> bool:
    """Days or doses counted up, like 0 7 21 28: rising, none above a year,
    one kind of separator throughout, and not all of one width as the groups
    of a number read out are."""
    values = [int(g) for g in groups]
    return (
        max(values) <= 365
        and len(set(_BETWEEN.findall(run))) == 1
        and len({len(g) for g in groups}) > 1
        and all(a < b for a, b in zip(values, values[1:], strict=False))
    )


def has_number(text: str) -> bool:
    text = _DAY.sub(lambda m: _BREAK if _is_day(m) else m[0], text or "")
    for dated in (_COMPACT, _YEARS, _TIME, _YEAR):
        text = dated.sub(_BREAK, text)
    if any(sum(c.isdigit() for c in word) >= 5 for word in _WORD.findall(text)):
        return True
    for run in _RUN.findall(text):
        groups = re.findall(r"\d+", run)
        if sum(map(len, groups)) >= 6 and not _schedule(run, groups):
            return True
    return False

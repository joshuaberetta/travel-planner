"""Date helpers shared by templates, JSON, emails and the MCP server."""

from datetime import timedelta

from django.utils import dateformat
from django.utils import dates as names
from django.utils.translation import gettext as _

from .language import ENGLISH, current

# Short month names as the browser writes them (Intl), so the two agree.
MONTHS = {
    "en-gb": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
    "fr": "janv. févr. mars avr. mai juin juil. août sept. oct. nov. déc.".split(),
    "es": "ene feb mar abr may jun jul ago sept oct nov dic".split(),
    "ar": ("يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر").split(),
}


def whole_months(start, end) -> bool:
    """From the first of a month to the last day of one, or to the first of
    the next as the day of leaving."""
    first_after = (end + timedelta(1)).day == 1 or (end.day == 1 and end > start)
    return start.day == 1 and first_after


def precision_after(precision: str, start, end) -> str:
    """How firm dates are once they moved: what was kept by the month and got
    other days has exact ones now."""
    dated = precision == "month" and start and end and not whole_months(start, end)
    return "exact" if dated else precision


def one_piece(text: str) -> str:
    """A date that stays in order next to names in Latin letters, and in the
    timeline, which runs left to right: Arabic needs invisible marks for it."""
    return f"\u2067{text}\u2069" if current() == "ar" else text


def month(number: int) -> str:
    """The month's full name: "January"."""
    return str(names.MONTHS[number])


def short_month(day) -> str:
    return MONTHS[current()][day.month - 1]


def month_year(day) -> str:
    return f"{short_month(day)} {day.year}"


def day_month(day) -> str:
    """'15 Jan'"""
    return one_piece(f"{day.day} {short_month(day)}")


def short_date(day) -> str:
    """'15 Jan 2027'"""
    return one_piece(f"{day.day} {month_year(day)}")


def format_dates(start, end, precision="exact") -> str:
    """Human dates for a span, honest about how firm they are.

    exact: '15–22 Jan 2027', '29 Jan – 20 Feb 2027'
    about: '~22–26 Feb 2027'
    month: 'Jun 2027 (TBC)', 'Oct–Dec 2027 (TBC)'
    """
    if precision == "month":
        return one_piece(_("%(month)s (TBC)") % {"month": _months(start, end)})
    exact = _exact_dates(start, end)
    return one_piece(f"~{exact}" if precision == "about" else exact)


def months(start, end) -> str:
    """'Jun 2027' or 'Oct–Dec 2027', with no "(TBC)"."""
    return one_piece(_months(start, end))


def _months(start, end) -> str:
    if (start.year, start.month) == (end.year, end.month):
        return month_year(start)
    if start.year == end.year:
        return f"{short_month(start)}–{month_year(end)}"
    return f"{month_year(start)} – {month_year(end)}"


def _exact_dates(start, end) -> str:
    if start == end:
        return short_date(start)
    if start.year != end.year:
        return f"{short_date(start)} – {short_date(end)}"
    if start.month != end.month:
        return f"{day_month(start)} – {short_date(end)}"
    return f"{start.day}–{short_date(end)}"


def write(day, fmt: str) -> str:
    """Django's date formats, with our short month names for "M"."""
    if "M" in fmt and current() != ENGLISH:
        fmt = fmt.replace("M", "".join(f"\\{c}" for c in short_month(day)))
    return one_piece(dateformat.format(day, fmt))

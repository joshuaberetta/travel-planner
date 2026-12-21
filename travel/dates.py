"""Date helpers shared by templates, JSON and (later) emails and the MCP server."""


def format_dates(start, end, precision="exact") -> str:
    """Human dates for a span, honest about how firm they are.

    exact: '15–22 Jan 2027', '29 Jan – 20 Feb 2027'
    about: '~22–26 Feb 2027'
    month: 'Jun 2027 (TBC)', 'Oct–Dec 2027 (TBC)'
    """
    if precision == "month":
        if (start.year, start.month) == (end.year, end.month):
            return f"{start:%b %Y} (TBC)"
        if start.year == end.year:
            return f"{start:%b}–{end:%b %Y} (TBC)"
        return f"{start:%b %Y} – {end:%b %Y} (TBC)"
    exact = _exact_dates(start, end)
    return f"~{exact}" if precision == "about" else exact


def _exact_dates(start, end) -> str:
    if start == end:
        return f"{start.day} {start:%b %Y}"
    if start.year != end.year:
        return f"{start.day} {start:%b %Y} – {end.day} {end:%b %Y}"
    if start.month != end.month:
        return f"{start.day} {start:%b} – {end.day} {end:%b %Y}"
    return f"{start.day}–{end.day} {end:%b %Y}"

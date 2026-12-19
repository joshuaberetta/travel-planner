from django import template

from travel import access

register = template.Library()


@register.filter
def date_range(obj) -> str:
    """'15–22 Jan 2027', '29 Jan – 20 Feb 2027', '20 Dec 2027 – 3 Jan 2028'."""
    start, end = obj.start_date, obj.end_date
    if start == end:
        return f"{start.day} {start:%b %Y}"
    if start.year != end.year:
        return f"{start.day} {start:%b %Y} – {end.day} {end:%b %Y}"
    if start.month != end.month:
        return f"{start.day} {start:%b} – {end.day} {end:%b %Y}"
    return f"{start.day}–{end.day} {end:%b %Y}"


@register.filter
def editable_by(obj, user) -> bool:
    return access.can_edit(user, obj)

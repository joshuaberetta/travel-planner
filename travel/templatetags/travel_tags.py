from django import template

from travel import access
from travel.dates import format_dates

register = template.Library()


@register.filter
def date_range(obj) -> str:
    return format_dates(obj.start_date, obj.end_date, getattr(obj, "date_precision", "exact"))


@register.filter
def editable_by(obj, user) -> bool:
    return access.can_edit(user, obj)


BOOKING_ICONS = {
    "flight": "✈︎",
    "train": "🚆",
    "bus": "🚌",
    "car": "🚗",
    "lodging": "🛏",
    "ticket": "🎟",
}


@register.filter
def booking_icon(kind: str) -> str:
    return BOOKING_ICONS.get(kind, "•")

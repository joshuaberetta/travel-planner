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


@register.simple_tag
def consent_scopes(requested: str) -> dict:
    """For the consent page: the scopes asked for without `budget` (which the
    user opts into with a checkbox, off by default) and their descriptions."""
    from django.conf import settings

    names = settings.OAUTH2_PROVIDER["SCOPES"]
    base = [s for s in (requested or "").split() if s in names and s != "budget"] or ["read"]
    return {
        "base": " ".join(base),
        "with_budget": " ".join([*base, "budget"]),
        "descriptions": [names[s] for s in base],
        "budget": names["budget"],
    }

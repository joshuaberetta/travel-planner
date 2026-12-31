from django import template
from django.utils.translation import gettext as _

from travel import countries, dates, plug
from travel.plain import plain
from travel.scopes import runs_the_site

register = template.Library()


@register.filter
def date_range(obj) -> str:
    return dates.format_dates(obj.start_date, obj.end_date, getattr(obj, "date_precision", "exact"))


register.filter("plain", plain)
register.filter("short_date", dates.short_date)
register.filter("month_year", dates.month_year)
register.filter("country_name", countries.name)


@register.simple_tag
def consent_scopes(requested: str, user=None) -> dict:
    """For the consent page: the scopes asked for without `budget` (which the
    user opts into with a checkbox, off by default) and their descriptions."""
    from django.conf import settings

    names = settings.OAUTH2_PROVIDER["SCOPES"]
    base = [s for s in (requested or "").split() if s in names and s != "budget"] or ["read"]
    return {
        "base": " ".join(base),
        "descriptions": [_(names[s]) for s in base],
        "budget": _(names["budget"]),
        "office": runs_the_site(user),
        "more": [(scope, str(what)) for scope, what in plug.scopes(user).items()],
    }

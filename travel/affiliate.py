"""Partner links: somewhere to book what a stay still needs.

A link is offered only where a partner is configured (AFFILIATE_* settings)
and only to the stay's owner. It goes through /go/, which counts the click
and then sends the person on to the partner's search for their city and
dates. Nothing is sent to a partner until the person clicks, and then only
what is in the address: city, country and dates.
"""

from dataclasses import dataclass
from urllib.parse import quote

from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from . import dashboard, whatson
from .models import AffiliateClick

Kind = AffiliateClick.Kind


@dataclass
class Offer:
    kind: str
    text: str
    partner: str
    url: str  # our own /go/ address


def partner(kind: str) -> tuple[str, str] | None:
    """(name, address template) for a kind, or None when not configured."""
    name, template = settings.AFFILIATE_LINKS.get(kind, ("", ""))
    if not name or not template.startswith("https://"):
        return None
    return name, template


def target(kind: str, stay) -> str | None:
    """The partner's address for this stay."""
    found = partner(kind)
    if found is None:
        return None
    place = stay.place
    values = {
        "city": quote(whatson.city_of(place)),
        "country": quote(place.country or ""),
        "checkin": stay.start_date.isoformat(),
        "checkout": stay.end_date.isoformat(),
    }
    try:
        return found[1].format(**values)
    except (KeyError, IndexError, ValueError):
        return None


def _text(kind: str, name: str, city: str) -> str:
    words = {
        Kind.LODGING: _("Find a place to stay in %(city)s on %(partner)s"),
        Kind.ACTIVITIES: _("Things to do in %(city)s on %(partner)s"),
        Kind.INSURANCE: _("Travel insurance for this trip from %(partner)s"),
    }
    return words[kind] % {"city": city, "partner": name}


def wanted(user, stay, today=None) -> list[str]:
    """Which kinds make sense for this stay: lodging while none is booked,
    the rest for any stay still ahead and away from home."""
    today = today or timezone.localdate()
    if stay.end_date < today or not dashboard._away_from_home(user, stay):
        return []
    kinds = [Kind.ACTIVITIES, Kind.INSURANCE]
    if stay.nights and not stay.no_lodging_needed and not dashboard._has_lodging(user, stay):
        kinds.insert(0, Kind.LODGING)
    return kinds


def offers(user, stay, today=None) -> list[Offer]:
    if stay.person.user_id != user.pk:
        return []
    out = []
    for kind in wanted(user, stay, today):
        found = partner(kind)
        if found and target(kind, stay):
            city = whatson.city_of(stay.place)
            out.append(
                Offer(
                    kind,
                    _text(kind, found[0], city),
                    found[0],
                    reverse("travel:go", args=[kind, stay.code]),
                )
            )
    return out


def click(user, kind: str, stay) -> str | None:
    """Count the click and give the address to send the person to."""
    url = target(kind, stay)
    if url is None:
        return None
    AffiliateClick.objects.create(
        user=user,
        kind=kind,
        partner=partner(kind)[0][:60],
        country=stay.place.country or "",
        days_ahead=max((stay.start_date - timezone.localdate()).days, 0),
    )
    return url

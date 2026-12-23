"""Provider accounts: a business that runs events, on someone's own account.

A provider lists its own events (each labelled "From the organiser"), asks
for events the research found that are really theirs (a person decides, in
the back office), sees how often each was shown and its link opened, and can
pay to have one featured. Paddle takes the payment and sends the invoice;
the webhook puts the event first in its list, labelled Featured.

Counts are kept per event and day (HappeningDay), never per person.
"""

import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from . import billing, office, whatson
from .models import FeaturePurchase, Happening, HappeningDay, Proposal, Provider
from .services import NotFound, ServiceError

log = logging.getLogger(__name__)
SALT = "travel.providers.feature"


def of(user) -> Provider | None:
    if not user.is_authenticated:
        return None
    return Provider.objects.filter(user=user).first()


def _site(raw) -> str:
    site = str(raw or "").strip()[:300]
    if site and not site.startswith(("http://", "https://")):
        site = "https://" + site
    return site


@transaction.atomic
def register(user, name, website="") -> Provider:
    """Make, or rename, the business on this account. Events the person has
    already added with an organiser's name become the provider's."""
    name = " ".join(str(name or "").split())[:120]
    if len(name) < 2:
        raise ServiceError(_("Give the name of your business."))
    provider, _made = Provider.objects.update_or_create(
        user=user, defaults={"name": name, "website": _site(website)}
    )
    own = Happening.objects.filter(added_by=user).exclude(kind=Happening.Kind.MEETUP)
    own.exclude(organiser="").update(provider=provider, organiser=name)
    return provider


# --- Counting -----------------------------------------------------------------


def _count(ids, field: str) -> None:
    ids = list(ids)
    if not ids:
        return
    day = timezone.localdate()
    HappeningDay.objects.bulk_create(
        [HappeningDay(happening_id=pk, day=day) for pk in ids], ignore_conflicts=True
    )
    HappeningDay.objects.filter(happening_id__in=ids, day=day).update(**{field: F(field) + 1})


def shown(user, events) -> None:
    """These events were on `user`'s What's on page. Their own aren't counted."""
    _count((h.pk for h in events if not h.is_meetup and h.added_by_id != user.pk), "shown")


def open_link(user, pk) -> str:
    """The event's own page, counting that someone went to it."""
    h = whatson.visible(user).filter(pk=pk).exclude(url="").first()
    if h is None:
        raise NotFound("No such event.")
    if h.added_by_id != user.pk and not h.is_meetup:
        _count([h.pk], "opened")
    return h.url


# --- Claims ---------------------------------------------------------------------


def claimable(provider: Provider | None, h: Happening) -> bool:
    return bool(
        provider and not h.is_meetup and h.provider_id is None and h.by == Happening.By.AGENT
    )


def claim(user, pk) -> Proposal:
    """Ask for an event the research found: it goes to the back office, and
    someone checks the business really runs it."""
    provider = of(user)
    h = whatson.visible(user).filter(pk=pk).first()
    if provider is None or h is None:
        raise NotFound("No such event.")
    if not claimable(provider, h):
        raise ServiceError(_("That one can't be claimed."))
    waiting = Proposal.objects.filter(
        kind=Proposal.Kind.CLAIM_EVENT, status=Proposal.Status.WAITING, proposed_by=user
    )
    if any(p.payload.get("id") == h.pk for p in waiting):
        raise ServiceError(_("You've already asked for that one. We'll look at it soon."))
    return office.propose(
        user,
        Proposal.Kind.CLAIM_EVENT,
        f"{provider.name} says “{h.title}” is theirs",
        f"{provider.name} ({provider.website or 'no website given'}), account "
        f"{user.get_username()}, asks to be shown as the organiser of “{h.title}” in "
        f"{h.city} on {h.starts}. The event's page: {h.url or 'none'}. Check that the "
        "business runs it before approving.",
        {"id": h.pk, "provider": provider.pk},
        agent="a provider",
    )


def give(h: Happening, provider_pk) -> str:
    """An approved claim (called by travel.office)."""
    provider = Provider.objects.filter(pk=provider_pk).first()
    if provider is None:
        raise ServiceError("That provider's account is gone.")
    Happening.objects.filter(pk=h.pk).update(provider=provider, organiser=provider.name)
    return f"Now shown as organised by {provider.name}."


# --- Featuring ------------------------------------------------------------------


def offer() -> dict | None:
    """Featuring on sale through Paddle, or None while it isn't set up."""
    if not (billing.enabled() and settings.PADDLE_PRICE_FEATURE and settings.PADDLE_CLIENT_TOKEN):
        return None
    return {"price": settings.PADDLE_PRICE_FEATURE}


def price_text() -> str:
    return billing._money(settings.PRICE_FEATURE)


def feature_ref(provider: Provider, h: Happening) -> str:
    """Sent to Paddle with the checkout and returned on the webhook, signed,
    so a payment can only feature the event it was opened for."""
    return signing.dumps({"p": provider.pk, "h": h.pk}, salt=SALT)


def _extend(h: Happening, days: int):
    today = timezone.localdate()
    start = h.featured_until if h.featured_until and h.featured_until >= today else today
    h.featured_until = start + timedelta(days=days)
    h.save(update_fields=["featured_until"])
    return h.featured_until


def _total(data: dict) -> tuple[Decimal | None, str]:
    totals = (data.get("details") or {}).get("totals") or {}
    currency = str(totals.get("currency_code") or data.get("currency_code") or "")[:3]
    try:
        # Paddle gives amounts in the currency's smallest unit, as a string.
        minor = Decimal(str(totals.get("total")))
    except (InvalidOperation, TypeError):
        return None, currency
    return minor / (1 if currency in {"JPY", "KRW"} else 100), currency


def paid(data: dict) -> str | None:
    """A completed Paddle transaction: if it bought featuring, feature the
    event and keep a record. None when it bought something else."""
    price = settings.PADDLE_PRICE_FEATURE
    packs = sum(
        int(item.get("quantity") or 0)
        for item in data.get("items") or []
        if price and ((item or {}).get("price") or {}).get("id") == price
    )
    if packs <= 0:
        return None
    try:
        ref = signing.loads((data.get("custom_data") or {}).get("feature") or "", salt=SALT)
        provider = Provider.objects.get(pk=ref["p"])
        h = Happening.objects.get(pk=ref["h"], provider=provider)
    except (
        signing.BadSignature,
        KeyError,
        TypeError,
        Provider.DoesNotExist,
        Happening.DoesNotExist,
    ):
        log.warning("Paddle transaction %s paid for featuring nothing we know", data.get("id"))
        return "unknown event"
    days = settings.FEATURE_DAYS * packs
    until = _extend(h, days)
    amount, currency = _total(data)
    FeaturePurchase.objects.create(
        provider=provider,
        happening=h,
        title=h.title,
        transaction_id=str(data.get("id") or "")[:80],
        days=days,
        featured_until=until,
        amount=amount,
        currency=currency,
    )
    from . import notify

    notify.signup_alert(
        f"Featured event paid: {h.title}",
        [f"{provider.name} paid to feature “{h.title}” ({h.city}) until {until}."],
    )
    return f"featured until {until}"


def ask_to_feature(user, pk) -> Proposal:
    """While featuring isn't on sale: ask, and the owner decides."""
    provider = of(user)
    h = Happening.objects.filter(pk=pk, provider=provider).first() if provider else None
    if h is None:
        raise NotFound("No such event.")
    until = timezone.localdate() + timedelta(days=settings.FEATURE_DAYS)
    return office.propose(
        user,
        Proposal.Kind.FEATURE_EVENT,
        f"{provider.name} asks to feature “{h.title}”",
        f"{provider.name} asks for “{h.title}” in {h.city} ({h.starts}) to be featured for "
        f"{settings.FEATURE_DAYS} days. Featuring isn't on sale through Paddle yet, so "
        "approving features it without payment.",
        {"id": h.pk, "until": until.isoformat()},
        agent="a provider",
    )


# --- The provider's page ----------------------------------------------------------


def page(provider: Provider) -> dict:
    today = timezone.localdate()
    month = today - timedelta(days=30)
    events = list(Happening.objects.filter(provider=provider).order_by("-starts", "title"))
    counts = {
        row["happening"]: row
        for row in HappeningDay.objects.filter(happening__in=events)
        .values("happening")
        .annotate(shown=Sum("shown"), opened=Sum("opened"))
    }
    recent = {
        row["happening"]: row
        for row in HappeningDay.objects.filter(happening__in=events, day__gte=month)
        .values("happening")
        .annotate(shown=Sum("shown"), opened=Sum("opened"))
    }
    asked = {
        p.payload.get("id")
        for p in Proposal.objects.filter(
            kind=Proposal.Kind.FEATURE_EVENT,
            status=Proposal.Status.WAITING,
            proposed_by=provider.user,
        )
    }
    claims = Proposal.objects.filter(
        kind=Proposal.Kind.CLAIM_EVENT, status=Proposal.Status.WAITING, proposed_by=provider.user
    ).count()
    return {
        "name": provider.name,
        "website": provider.website,
        "claims_waiting": claims,
        "events": [
            {
                "id": h.pk,
                "title": h.title,
                "city": h.city,
                "starts": h.starts.isoformat(),
                "ends": h.ends.isoformat(),
                "past": h.ends < today,
                "hidden": h.hidden,
                "shown": (counts.get(h.pk) or {}).get("shown", 0),
                "opened": (counts.get(h.pk) or {}).get("opened", 0),
                "shown_month": (recent.get(h.pk) or {}).get("shown", 0),
                "opened_month": (recent.get(h.pk) or {}).get("opened", 0),
                "featured_until": h.featured_until.isoformat()
                if whatson.featured(h, today)
                else "",
                "asked": h.pk in asked,
                "ref": feature_ref(provider, h),
            }
            for h in events
        ],
        "purchases": [
            {
                "title": p.title,
                "days": p.days,
                "until": p.featured_until.isoformat(),
                "amount": f"{p.amount:.2f} {p.currency}".strip() if p.amount is not None else "",
                "on": p.created.date().isoformat(),
            }
            for p in provider.purchases.all()[:20]
        ],
    }

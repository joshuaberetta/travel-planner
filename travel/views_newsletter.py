"""The waiting-list form on the public homepage (site/), which is a static
page on another address: it posts here and is sent back."""

import logging
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import Http404, HttpResponseRedirect
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import notify
from .models import NewsletterSubscriber, ProviderLead
from .pages import render_page

log = logging.getLogger(__name__)

HOURLY_LIMIT = 10  # per address, per server process


def _too_many(request, what: str = "newsletter") -> bool:
    # Caddy sets the last entry; anything before it could be made up.
    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
    key = f"{what}-{forwarded or request.META.get('REMOTE_ADDR', '')}"
    cache.add(key, 0, 3600)
    try:
        return cache.incr(key) > HOURLY_LIMIT
    except ValueError:  # expired in between
        return False


# No CSRF token: the form is on a static page, and nobody's login is used.
@csrf_exempt
@require_POST
def subscribe(request):
    if not settings.HOME_URL:
        raise Http404
    joined = HttpResponseRedirect(f"{settings.HOME_URL}/#joined")
    failed = HttpResponseRedirect(f"{settings.HOME_URL}/#try-again")
    if request.POST.get("website"):  # honeypot: let bots think it worked
        return joined
    email = request.POST.get("email", "").strip().lower()
    try:
        validate_email(email)
    except ValidationError:
        return failed
    if len(email) > 254 or _too_many(request):
        return failed
    # The same answer for a known address, so the form can't be used to look people up.
    subscriber, created = NewsletterSubscriber.objects.get_or_create(email=email)
    log.info("waiting list join id=%s new=%s", subscriber.pk, created)
    if created:
        total = NewsletterSubscriber.objects.count()
        notify.signup_alert(
            f"Waiting list: {email}", [f"{email} joined the waiting list ({total} in all)."]
        )
    if subscriber.unsubscribed_at:  # they asked again: back on the list
        subscriber.unsubscribed_at = None
        subscriber.save(update_fields=["unsubscribed_at"])
    if should_ask_to_confirm(subscriber):
        send_confirmation(subscriber)
    return joined


RESEND_AFTER_DAYS = 1


def should_ask_to_confirm(subscriber) -> bool:
    """Unconfirmed, and not asked in the last day (so the form can't be used
    to flood someone's inbox)."""
    if subscriber.confirmed_at:
        return False
    sent = subscriber.confirmation_sent_at
    return sent is None or timezone.now() - sent > timedelta(days=RESEND_AFTER_DAYS)


def send_confirmation(subscriber) -> bool:
    if not notify.newsletter_confirm(subscriber):
        return False
    subscriber.confirmation_sent_at = timezone.now()
    subscriber.save(update_fields=["confirmation_sent_at"])
    return True


def confirm(request, token):
    if not settings.HOME_URL:
        raise Http404
    pk = notify.newsletter_subscriber_pk(token)
    subscriber = NewsletterSubscriber.objects.filter(pk=pk).first() if pk else None
    if subscriber is None:
        log.info("waiting list confirm link invalid or expired")
        return HttpResponseRedirect(f"{settings.HOME_URL}/#link-expired")
    log.info("waiting list confirmed id=%s", subscriber.pk)
    if not subscriber.confirmed_at:
        subscriber.confirmed_at = timezone.now()
        subscriber.save(update_fields=["confirmed_at"])
    return HttpResponseRedirect(f"{settings.HOME_URL}/#confirmed")


@csrf_exempt  # one-click unsubscribe (RFC 8058) posts from the mail client
def unsubscribe(request, token):
    """Stop the newsletter from a link in one. The signed token is the
    authorisation; it can only switch it off."""
    pk = notify.newsletter_unsubscribe_pk(token)
    subscriber = NewsletterSubscriber.objects.filter(pk=pk).first() if pk else None
    if subscriber is None:
        raise Http404
    done = False
    if request.method == "POST":
        if not subscriber.unsubscribed_at:
            subscriber.unsubscribed_at = timezone.now()
            subscriber.save(update_fields=["unsubscribed_at"])
        log.info("newsletter unsubscribe id=%s", subscriber.pk)
        done = True
    return render_page(
        request,
        "account/Unsubscribe",
        {"done": done, "what": "the newsletter"},
        title="Unsubscribe",
    )


# No CSRF token, for the same reason as subscribe.
@csrf_exempt
@require_POST
def provider_interest(request):
    """A travel business asks to hear when providers can join. Stored for an
    operator to answer; nothing is sent to the address given."""
    if not settings.HOME_URL:
        raise Http404
    thanks = HttpResponseRedirect(f"{settings.HOME_URL}/#provider-thanks")
    failed = HttpResponseRedirect(f"{settings.HOME_URL}/#provider-try-again")
    if request.POST.get("website2"):  # honeypot
        return thanks
    post = request.POST
    email = post.get("email", "").strip().lower()
    business = " ".join(post.get("business", "").split())[:120]
    try:
        validate_email(email)
    except ValidationError:
        return failed
    if not business or len(email) > 254 or _too_many(request, "provider"):
        return failed
    kind = post.get("kind", "")
    site = post.get("site", "").strip()[:200]
    lead = ProviderLead.objects.create(
        business=business,
        kind=kind if kind in ProviderLead.Kind.values else ProviderLead.Kind.OTHER,
        email=email,
        website=site if site.startswith(("http://", "https://")) else "",
        where=" ".join(post.get("where", "").split())[:160],
        note=post.get("note", "").strip()[:2000],
    )
    log.info("provider interest id=%s", lead.pk)
    notify.signup_alert(
        f"Provider interest: {business}",
        [f"{business} ({lead.get_kind_display()}), {email}", lead.where, lead.note],
    )
    return thanks

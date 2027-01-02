"""The waiting-list form on the public homepage (site/), which is a static
page on another address: it posts here and is sent back."""

import logging
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import Http404, HttpResponseRedirect
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from . import leads, notify
from .language import ENGLISH, current, known
from .models import NewsletterSubscriber, ProviderLead, TeamLead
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


def _language(request) -> str:
    """The language of the homepage the form was on."""
    return known(request.POST.get("language")) or ENGLISH


def _home(then: str, language: str) -> HttpResponseRedirect:
    return HttpResponseRedirect(notify.home_url(language, then))


# No CSRF token: the form is on a static page, and nobody's login is used.
@csrf_exempt
@require_POST
def subscribe(request):
    if not settings.HOME_URL:
        raise Http404
    language = _language(request)
    joined = _home("#joined", language)
    failed = _home("#try-again", language)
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
    from . import campaign

    tag = campaign.read(request.POST) or {}
    subscriber, created = NewsletterSubscriber.objects.get_or_create(
        email=email, defaults={"language": language, **tag}
    )
    log.info("waiting list join id=%s new=%s", subscriber.pk, created)
    if created:
        total = NewsletterSubscriber.objects.filter(typed_in=False).count()
        notify.signup_alert(
            f"Waiting list: {email}", [f"{email} joined the waiting list ({total} in all)."]
        )
        leads.joined_list(subscriber)
    if subscriber.typed_in and not subscriber.confirmation_sent_at:
        # Invited before, and now here by themselves: the emails are in this language.
        subscriber.language = language
        subscriber.save(update_fields=["language"])
    if subscriber.unsubscribed_at:  # they asked again: back on the list
        subscriber.unsubscribed_at = None
        subscriber.save(update_fields=["unsubscribed_at"])
    if should_ask_to_confirm(subscriber):
        send_confirmation(subscriber)
    return joined


# How often the email to confirm goes to one address, whoever asks: the page
# one comes back to says the same (frontend/src/site/Joined.tsx).
RESEND_AFTER = timedelta(minutes=5)
SENDS_A_DAY = 3
DAY = 24 * 3600


def _sends(subscriber) -> str:
    return f"waiting-list-sends-{subscriber.pk}"


def should_ask_to_confirm(subscriber) -> bool:
    """Unconfirmed, and not asked a moment ago or too often today (so the form
    can't be used to flood someone's inbox)."""
    if subscriber.confirmed_at:
        return False
    sent = subscriber.confirmation_sent_at
    if sent is None or timezone.now() - sent > timedelta(days=1):
        return True
    return timezone.now() - sent >= RESEND_AFTER and cache.get(_sends(subscriber), 1) < SENDS_A_DAY


def send_confirmation(subscriber) -> bool:
    if not notify.newsletter_confirm(subscriber):
        return False
    # Set, not added to: adding would shorten how long it is kept.
    cache.set(_sends(subscriber), cache.get(_sends(subscriber), 0) + 1, DAY)
    subscriber.confirmation_sent_at = timezone.now()
    subscriber.save(update_fields=["confirmation_sent_at"])
    return True


@csrf_exempt  # the signed token is the authorisation, as for unsubscribing
@require_http_methods(["GET", "HEAD", "POST"])
def confirm(request, token):
    """From the link in the email: one button to confirm. Opening the page
    alone does nothing, because mail scanners open links too."""
    if not settings.HOME_URL:
        raise Http404
    pk = notify.newsletter_subscriber_pk(token)
    subscriber = NewsletterSubscriber.objects.filter(pk=pk).first() if pk else None
    if subscriber is None:
        log.info("waiting list confirm link invalid or expired")
        return _home("#link-expired", current())
    if request.method == "POST" and not subscriber.confirmed_at:
        log.info("waiting list confirmed id=%s", subscriber.pk)
        subscriber.confirmed_at = timezone.now()
        subscriber.save(update_fields=["confirmed_at"])
    language = notify.language_of(subscriber.language)
    with translation.override(language):  # the homepage's they joined on
        return render_page(
            request,
            "account/ConfirmPlace",
            {
                "done": bool(subscriber.confirmed_at),
                "email": subscriber.email,
                "home": notify.home_url(language),
            },
            title=_("Waiting list"),
        )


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
        {"done": done, "what": _("the newsletter")},
        title=_("Unsubscribe"),
    )


# No CSRF token, for the same reason as subscribe.
@csrf_exempt
@require_POST
def provider_interest(request):
    """A travel business asks to hear when providers can join. Stored for an
    operator to answer; nothing is sent to the address given."""
    if not settings.HOME_URL:
        raise Http404
    language = _language(request)
    thanks = _home("#provider-thanks", language)
    failed = _home("#provider-try-again", language)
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
        [f"{business} ({ProviderLead.Kind(lead.kind).label}), {email}", lead.where, lead.note],
    )
    leads.partner_wrote(lead)
    return thanks


# No CSRF token, for the same reason as subscribe.
@csrf_exempt
@require_POST
def team_interest(request):
    """A company asks to hear when the Team plan opens. Stored for an
    operator to answer; nothing is sent to the address given and nothing is
    sold here."""
    if not settings.HOME_URL:
        raise Http404
    from . import campaign

    language = _language(request)
    thanks = _home("#team-thanks", language)
    failed = _home("#team-try-again", language)
    post = request.POST
    if post.get("website3"):  # honeypot
        return thanks
    email = post.get("email", "").strip().lower()
    company = " ".join(post.get("company", "").split())[:120]
    try:
        validate_email(email)
    except ValidationError:
        return failed
    if not company or len(email) > 254 or _too_many(request, "team"):
        return failed
    size, kind = post.get("size", ""), post.get("kind", "")
    tag = campaign.read(post) or {}
    lead = TeamLead.objects.create(
        company=company,
        email=email,
        size=size if size in TeamLead.Size.values else TeamLead.Size.SMALL,
        kind=kind if kind in TeamLead.Kind.values else TeamLead.Kind.OTHER,
        uses_now=" ".join(post.get("uses_now", "").split())[:200],
        language=language,
        source=tag.get("source", "")[:40],
        campaign=tag.get("campaign", "")[:60],
    )
    log.info("team interest id=%s", lead.pk)
    notify.signup_alert(
        f"Team interest: {company}",
        [
            f"{company}, {email}",
            f"{TeamLead.Size(lead.size).label} people; {TeamLead.Kind(lead.kind).label}",
            lead.uses_now,
        ],
    )
    return thanks

"""The waiting-list form on the public homepage (site/), which is a static
page on another address: it posts here and is sent back."""

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import Http404, HttpResponseRedirect
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import NewsletterSubscriber

HOURLY_LIMIT = 10  # per address, per server process


def _too_many(request) -> bool:
    # Caddy sets the last entry; anything before it could be made up.
    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
    key = f"newsletter-{forwarded or request.META.get('REMOTE_ADDR', '')}"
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
    NewsletterSubscriber.objects.get_or_create(email=email)
    return joined
